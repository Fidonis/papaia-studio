"""Workflow webhook stub of the mail test overlay (S12, docker-compose.mail-test.yml).

Stands in for an n8n webhook: it accepts ``POST /hook/<target>`` over HTTPS
(certificate of the throw-away test CA, ``mailpit/make-test-cert.sh``) and does
what docs/guides/outbound-mail-and-workflows.md asks of every workflow: it
verifies the gateway's bearer token (ES256 against the gateway JWKS, issuer =
public URL, audience ``egress:workflow/<target>``, expiry) before it accepts
the envelope. A request without a valid token is answered with 401 and not
recorded.

``GET /deliveries/<target>`` lists what was accepted for a target (envelope
plus the verified claims ``aud``, ``ty_app`` and ``ty_ver``), so the
end-to-end suite can check the delivery through the published port. Test use
only: it keeps deliveries in memory and never forwards anything.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
import jwt
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

ISSUER = os.environ["SINK_GATEWAY_ISSUER"]
JWKS_URL = os.environ["SINK_GATEWAY_JWKS_URL"]
PORT = int(os.environ.get("SINK_PORT", "8443"))
CERT = os.environ.get("SINK_TLS_CERT", "/tls/server.pem")
KEY = os.environ.get("SINK_TLS_KEY", "/tls/server.key")
MAX_BODY = 256 * 1024
MAX_PER_TARGET = 50
#: Seconds before an unknown key id triggers another JWKS fetch.
JWKS_REFRESH = 5.0

_keys: dict[str, Any] = {}
_fetched = 0.0
_deliveries: dict[str, list[dict[str, Any]]] = {}


async def _key(kid: str) -> Any | None:
    global _fetched  # noqa: PLW0603 - tiny stub
    if kid not in _keys and time.monotonic() - _fetched > JWKS_REFRESH:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            document = (await client.get(JWKS_URL)).json()
        _keys.clear()
        _keys.update(
            {
                str(k["kid"]): jwt.PyJWK.from_dict(k).key
                for k in document.get("keys", [])
                if "kid" in k and k.get("use", "sig") == "sig"
            }
        )
        _fetched = time.monotonic()
    return _keys.get(kid)


async def _verified(request: Request, target: str) -> dict[str, Any] | None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        key = await _key(kid) if isinstance(kid, str) else None
        if key is None:
            return None
        claims: dict[str, Any] = jwt.decode(
            token,
            key,
            algorithms=["ES256"],
            issuer=ISSUER,
            audience=f"egress:workflow/{target}",
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except (jwt.PyJWTError, httpx.HTTPError, ValueError):
        return None
    return claims


async def hook(request: Request) -> Response:
    target = request.path_params["target"]
    claims = await _verified(request, target)
    if claims is None:
        return PlainTextResponse("token refused", status_code=401)
    body = await request.body()
    if len(body) > MAX_BODY:
        return PlainTextResponse("too large", status_code=413)
    envelope = await request.json()
    received = _deliveries.setdefault(target, [])
    received.append(
        {
            "envelope": envelope,
            "claims": {k: claims.get(k) for k in ("aud", "ty_app", "ty_ver")},
            "request_id": request.headers.get("x-request-id"),
        }
    )
    del received[:-MAX_PER_TARGET]
    return Response(status_code=204)


async def deliveries(request: Request) -> Response:
    return JSONResponse({"items": _deliveries.get(request.path_params["target"], [])})


async def healthz(_: Request) -> Response:
    return PlainTextResponse("ok")


app = Starlette(
    routes=[
        Route("/hook/{target:str}", hook, methods=["POST"]),
        Route("/deliveries/{target:str}", deliveries, methods=["GET"]),
        Route("/healthz", healthz, methods=["GET"]),
    ]
)

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104 - container port
        port=PORT,
        ssl_certfile=CERT,
        ssl_keyfile=KEY,
        log_level="warning",
    )
