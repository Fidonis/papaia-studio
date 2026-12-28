"""Identity probe: a downstream system that reports which identity reached it.

Development profile only (``dev``); the end-to-end suite uses it to prove that
the gateway calls downstream systems with the signed-in person's identity and
never with its own (``tests/e2e/full-stack/identity.spec.ts``).

It serves the same three MCP tools (``tools.json``) on two endpoints, one per
connector auth mode, and two REST paths for data views:

``/sts/mcp``
    accepts only gateway STS tokens (``auth_mode: gateway_sts``): ES256,
    issuer = the gateway, audience = ``PROBE_STS_AUDIENCE`` as the only value,
    ``act.sub`` naming the app.
``/tx/mcp``
    accepts only identity-provider tokens (``auth_mode: token_exchange``):
    signature from the IdP JWKS, issuer = the IdP, audience containing
    ``PROBE_TX_AUDIENCE``.
``/views/*``
    data views (``service_view``): only the configured service credential.

On ``/tx/mcp`` the probe also checks the app context assertion
(``X-Papaia-Studio-Context``, S1, ADR-0046) the way a real MCP server would:
ES256 signature from the gateway JWKS, issuer = the gateway, bound to the
exact bearer token (``ty_tok``) and to its subject, at most 60 seconds, scope
naming the called tool. The answer reports the verified app attribution, or
why it was refused, under ``seen.context``; the assertion never grants
anything, so a refused one changes nothing else.

The probe keeps its *own* access rules, like a real downstream system: a
person sees the records of the departments they belong to. With an IdP token
the departments come from the token's ``groups`` claim; a gateway STS token
carries no groups, so the probe looks the subject up in its directory (the
development realm file). Every answer contains the claims the probe saw, and
every request is logged as one JSON line (claims only, never the token).

Only the Python standard library and packages of the demo-connector image are
used (Starlette, Uvicorn, PyJWT, HTTPX).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import jwt
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
log = logging.getLogger("identity-probe")

HERE = Path(__file__).resolve().parent
TOOLS: list[dict[str, Any]] = json.loads((HERE / "tools.json").read_text(encoding="utf-8"))

GATEWAY_ISSUER = os.environ["PROBE_GATEWAY_ISSUER"]
GATEWAY_JWKS_URL = os.environ["PROBE_GATEWAY_JWKS_URL"]
IDP_ISSUER = os.environ["PROBE_IDP_ISSUER"]
IDP_JWKS_URL = os.environ.get("PROBE_IDP_JWKS_URL", IDP_ISSUER + "/protocol/openid-connect/certs")
STS_AUDIENCE = os.environ.get("PROBE_STS_AUDIENCE", "identity-probe-sts")
TX_AUDIENCE = os.environ.get("PROBE_TX_AUDIENCE", "mcp-identity-probe")
#: The gateway never issues longer-lived context assertions (ADR-0046).
CONTEXT_MAX_LIFETIME = 60
SERVICE_CREDENTIAL = os.environ.get("PROBE_SERVICE_CREDENTIAL", "")
if not SERVICE_CREDENTIAL:
    sys.exit("identity-probe: PROBE_SERVICE_CREDENTIAL is empty (PAPAIA_STUDIO_DEV_PROBE_SECRET)")
SERVICE_NAME = os.environ.get("PROBE_SERVICE_NAME", "papaia-studio-views")
JWKS_REFRESH_SECONDS = 10
REALM_FILE = Path(os.environ.get("PROBE_REALM_FILE", "/probe/realm.json"))

#: The probe's own data: one department per record.
RECORDS: list[dict[str, Any]] = [
    {"id": "PUR-1001", "department": "purchasing", "title": "Framework contract office supplies"},
    {"id": "PUR-1002", "department": "purchasing", "title": "Laptop refresh, batch 3"},
    {"id": "FIN-2001", "department": "finance", "title": "Quarterly accrual review"},
    {"id": "FIN-2002", "department": "finance", "title": "Payment run 44"},
    {"id": "HR-3001", "department": "hr", "title": "Onboarding plan, training rooms"},
    {"id": "SAL-4001", "department": "sales", "title": "Trade fair booth"},
]
LEDGER: list[dict[str, Any]] = [
    {"id": "LED-1", "department": "finance", "title": "Accrual 2026-Q3"},
    {"id": "LED-2", "department": "finance", "title": "Write-off 2026-10"},
]


def _directory() -> dict[str, frozenset[str]]:
    """Subject -> departments, from the development realm (group paths without slash)."""
    try:
        realm = json.loads(REALM_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {
        str(user["id"]): frozenset(g.strip("/") for g in user.get("groups", []))
        for user in realm.get("users", [])
        if "id" in user
    }


DIRECTORY = _directory()


class Jwks:
    """Cached JWKS of one issuer (refreshed at most every 10 s on unknown kids)."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.keys: dict[str, Any] = {}
        self.fetched = 0.0

    async def key(self, kid: str) -> Any | None:
        if kid not in self.keys and time.monotonic() - self.fetched > JWKS_REFRESH_SECONDS:
            async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
                document = (await client.get(self.url)).json()
            self.keys = {
                str(k["kid"]): jwt.PyJWK.from_dict(k).key
                for k in document.get("keys", [])
                if "kid" in k and k.get("use", "sig") == "sig"
            }
            self.fetched = time.monotonic()
        return self.keys.get(kid)


GATEWAY_KEYS = Jwks(GATEWAY_JWKS_URL)
IDP_KEYS = Jwks(IDP_JWKS_URL)
CALLS: Counter[tuple[str, str, str]] = Counter()


class RejectedError(Exception):
    """The token does not fit the endpoint."""


async def _verify(token: str, mode: str) -> dict[str, Any]:
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if not isinstance(kid, str):
        raise RejectedError("no kid")
    if mode == "gateway_sts":
        if header.get("typ") != "JWT":
            # A context assertion shares key and issuer but is no bearer token.
            raise RejectedError("token type")
        key, algorithms, issuer = await GATEWAY_KEYS.key(kid), ["ES256"], GATEWAY_ISSUER
    else:
        key, algorithms, issuer = await IDP_KEYS.key(kid), ["RS256", "ES256", "PS256"], IDP_ISSUER
    if key is None:
        raise RejectedError("unknown signing key")
    claims: dict[str, Any] = jwt.decode(
        token,
        key=key,
        algorithms=algorithms,
        issuer=issuer,
        options={"require": ["iss", "exp", "iat"], "verify_aud": False},
        leeway=10,
    )
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if mode == "gateway_sts":
        if audiences != [STS_AUDIENCE]:
            raise RejectedError("audience")
        actor = claims.get("act")
        if not isinstance(actor, dict) or not str(actor.get("sub", "")).startswith("app:"):
            raise RejectedError("no app actor")
    elif TX_AUDIENCE not in audiences:
        raise RejectedError("audience")
    return claims


def _seen(
    mode: str, claims: dict[str, Any] | None, *, service: str | None = None
) -> dict[str, Any]:
    if claims is None:
        return {"mode": mode, "sub": None, "service": service}
    return {
        "mode": mode,
        "iss": claims.get("iss"),
        "sub": claims.get("sub"),
        "aud": claims.get("aud"),
        "azp": claims.get("azp"),
        "act": claims.get("act"),
        "username": claims.get("preferred_username"),
        "groups": claims.get("groups"),
        "scope": claims.get("ty_scope") or claims.get("scope"),
        "service": service,
    }


def _b64url_sha256(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def _context(  # noqa: PLR0911 - one answer per refusal reason, like a real verifier
    header: str | None, bearer: str, claims: dict[str, Any], tool: str
) -> Any:
    """Verified app attribution of one call, ``{"error": code}``, or ``None`` when absent."""
    if not header:
        return None
    try:
        unverified = jwt.get_unverified_header(header)
        kid = unverified.get("kid")
        if unverified.get("typ") != "papaia-studio-context+jwt":
            return {"error": "malformed"}
        key = await GATEWAY_KEYS.key(str(kid)) if isinstance(kid, str) else None
        if key is None:
            return {"error": "signature"}
        context: dict[str, Any] = jwt.decode(
            header,
            key=key,
            algorithms=["ES256"],
            issuer=GATEWAY_ISSUER,
            options={"require": ["iss", "exp", "iat", "jti"], "verify_aud": False},
            leeway=10,
        )
    except jwt.PyJWTError as exc:
        return {"error": type(exc).__name__}
    if int(context["exp"]) - int(context["iat"]) > CONTEXT_MAX_LIFETIME:
        return {"error": "lifetime"}
    if not hmac.compare_digest(str(context.get("ty_tok", "")), _b64url_sha256(bearer)):
        return {"error": "token_binding"}
    if context.get("sub") != claims.get("sub"):
        return {"error": "subject"}
    # Exactly one canonical scope `tool:<connector>/<tool>:<access>` naming this tool.
    scope = re.fullmatch(r"tool:[^/\s]+/([^:\s]+):[a-z]+", str(context.get("ty_scope", "")))
    if scope is None or scope.group(1) != tool:
        return {"error": "scope"}
    return {
        "app_id": context.get("ty_app"),
        "release_id": context.get("ty_ver"),
        "tenant": context.get("ty_tenant"),
        "scope": context.get("ty_scope"),
        "aud": context.get("aud"),
        "lifetime": int(context["exp"]) - int(context["iat"]),
    }


def _departments(claims: dict[str, Any]) -> frozenset[str]:
    groups = claims.get("groups")
    if isinstance(groups, list):
        return frozenset(str(g).strip("/") for g in groups)
    return DIRECTORY.get(str(claims.get("sub")), frozenset())


def _tool_result(mode: str, name: str, claims: dict[str, Any]) -> dict[str, Any]:
    seen = _seen(mode, claims)
    sub = str(claims.get("sub"))
    if name == "observed_calls":
        calls = {tool: n for (m, s, tool), n in CALLS.items() if m == mode and s == sub}
        return {"seen": seen, "calls": calls}
    CALLS[(mode, sub, name)] += 1
    departments = _departments(claims)
    rows = RECORDS if name == "team_records" else LEDGER
    return {"seen": seen, "records": [r for r in rows if r["department"] in departments]}


def _rpc_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _mcp(mode: str) -> Any:
    async def endpoint(request: Request) -> Response:  # noqa: PLR0911 - one answer per case
        if request.method != "POST":
            return PlainTextResponse("stateless server: POST only\n", status_code=405)
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            log.info(json.dumps({"mode": mode, "event": "no_token"}))
            return PlainTextResponse("missing bearer token\n", status_code=401)
        try:
            claims = await _verify(auth[7:].strip(), mode)
        except (RejectedError, jwt.PyJWTError, ValueError, httpx.HTTPError) as exc:
            log.info(json.dumps({"mode": mode, "event": "rejected", "reason": str(exc)[:80]}))
            return PlainTextResponse("invalid token\n", status_code=401)
        message = await request.json()
        method = message.get("method")
        request_id = message.get("id")
        if request_id is None:
            return Response(status_code=202)
        params = message.get("params") or {}
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "identity-probe", "version": "0.1.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            if name not in {t["name"] for t in TOOLS}:
                return JSONResponse(_rpc_error(request_id, -32602, "unknown tool"))
            structured = _tool_result(mode, str(name), claims)
            if mode == "token_exchange":
                structured["seen"]["context"] = await _context(
                    request.headers.get("x-papaia-studio-context"),
                    auth[7:].strip(),
                    claims,
                    str(name),
                )
            log.info(json.dumps({"event": "tool_call", "tool": name, **structured["seen"]}))
            result = {
                "content": [{"type": "text", "text": json.dumps(structured)}],
                "structuredContent": structured,
                "isError": False,
            }
        else:
            return JSONResponse(_rpc_error(request_id, -32601, "method not found"))
        return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})

    return endpoint


def _view_rows(path: str) -> list[dict[str, Any]] | None:
    if path == "team-summary":
        departments = Counter(r["department"] for r in RECORDS)
        return [
            {"department": d, "records": n, "seen_service": SERVICE_NAME, "seen_user": None}
            for d, n in sorted(departments.items())
        ]
    if path == "invoice-kpis":
        empty = {k: None for k in ("kpi", "current", "previous", "month", "revenue", "invoices")}
        common = {"currency": "EUR", "as_of": "2026-10-31"}
        kpis = [
            ("revenue", 1284500, 1192300, 1047),
            ("open_invoices", 37, 42, 37),
            ("overdue_amount", 48200, 39750, 12),
            ("days_to_pay", 23.4, 25.1, 1047),
        ]
        months = [("2026-08", 89900, 54), ("2026-09", 128700, 74), ("2026-10", 132800, 77)]
        return [
            {**empty, **common, "kpi": k, "current": c, "previous": p, "n": n}
            for k, c, p, n in kpis
        ] + [
            {**empty, **common, "month": m, "revenue": r, "invoices": i, "n": i}
            for m, r, i in months
        ]
    return None


async def view(request: Request) -> Response:
    """REST source of data views: only the platform's service credential."""
    auth = request.headers.get("authorization", "")
    if auth != f"Bearer {SERVICE_CREDENTIAL}":
        log.info(json.dumps({"mode": "service_view", "event": "rejected"}))
        return PlainTextResponse("service credential required\n", status_code=401)
    rows = _view_rows(request.path_params["name"])
    if rows is None:
        return PlainTextResponse("unknown view\n", status_code=404)
    log.info(json.dumps({"event": "view", **_seen("service_view", None, service=SERVICE_NAME)}))
    return JSONResponse({"rows": rows})


async def healthz(request: Request) -> Response:
    del request
    return PlainTextResponse("ok\n")


app = Starlette(
    routes=[
        Route("/healthz", healthz, methods=["GET"]),
        Route("/sts/mcp", _mcp("gateway_sts"), methods=["GET", "POST", "DELETE"]),
        Route("/tx/mcp", _mcp("token_exchange"), methods=["GET", "POST", "DELETE"]),
        Route("/views/{name}", view, methods=["GET"]),
    ]
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8090, access_log=False, server_header=False)  # noqa: S104
