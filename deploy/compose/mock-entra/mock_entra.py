"""Mock of Microsoft Entra ID and Microsoft Graph for tests (S7). Never for production.

Two of five pilot organisations sign in with Entra ID directly, and no test
ever exercised that path. This service imitates the parts of Entra the
platform depends on, closely enough that the gateway's real code runs
against it:

* OIDC discovery and JWKS under ``/<tenant>/v2.0`` (RS256 keys generated at
  start-up, never stored);
* authorisation code flow with PKCE (S256 only) and a plain login form for
  fixed synthetic users;
* tokens with ``oid``, ``tid`` and a *pairwise* ``sub`` (Entra's ``sub``
  differs per application, which is why deployments map the subject to
  ``oid``), ``groups`` as object ids, or for the overage user the
  ``_claim_names``/``_claim_sources`` pair instead of groups;
* the on-behalf-of grant (``urn:ietf:params:oauth:grant-type:jwt-bearer`` with
  ``requested_token_use=on_behalf_of``) for ``entra_obo`` connectors;
* Graph ``POST /v1.0/me/getMemberObjects`` and
  ``/v1.0/users/{oid}/getMemberObjects`` with ``@odata.nextLink`` paging.

Standard library only (RSA keys and PKCS#1 v1.5 signatures are implemented
here), so the test image needs nothing but Python. State lives in memory.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TENANT = os.environ.get("MOCK_ENTRA_TENANT", "11111111-2222-4333-8444-555555555555")
PUBLIC = os.environ.get("MOCK_ENTRA_PUBLIC_URL", "http://entra.localhost:8099").rstrip("/")
CLIENT_ID = os.environ.get("MOCK_ENTRA_CLIENT_ID", "papaia-studio-gateway")
CLIENT_SECRET = os.environ.get("MOCK_ENTRA_CLIENT_SECRET", "")
PASSWORD = os.environ.get("MOCK_ENTRA_USER_PASSWORD", "")
PORT = int(os.environ.get("MOCK_ENTRA_PORT", "8099"))
PAGE_SIZE = int(os.environ.get("MOCK_ENTRA_GRAPH_PAGE_SIZE", "100"))
TOKEN_TTL = int(os.environ.get("MOCK_ENTRA_TOKEN_TTL", "300"))
ISSUER = f"{PUBLIC}/{TENANT}/v2.0"
GRAPH = f"{PUBLIC}/v1.0"
GRAPH_AUDIENCE = "00000003-0000-0000-c000-000000000000"
CODE_TTL = 120


def _gid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"papaia-studio-mock-entra/group/{name}"))


#: Group object ids the suite can name: purchasing and finance, plus 230
#: generated groups that push the overage user past Entra's limit of 200.
GROUPS = {name: _gid(name) for name in ("purchasing", "finance", "papaia-studio-q2")}
OVERAGE_GROUPS = [GROUPS["finance"], GROUPS["papaia-studio-q2"]] + [
    _gid(f"bulk-{i:03d}") for i in range(230)
]
USERS: dict[str, dict[str, Any]] = {
    "entra-user": {
        "oid": str(uuid.uuid5(uuid.NAMESPACE_URL, "papaia-studio-mock-entra/user/entra-user")),
        "name": "Erin Entra",
        "groups": [GROUPS["purchasing"], GROUPS["papaia-studio-q2"]],
        "ty_qual": "2",
    },
    "entra-admin": {
        "oid": str(uuid.uuid5(uuid.NAMESPACE_URL, "papaia-studio-mock-entra/user/entra-admin")),
        "name": "Ada Admin",
        "groups": [GROUPS["purchasing"]],
        "ty_qual": "4",
        # Entra app roles arrive in the `roles` claim.
        "roles": ["platform_admin", "connector_admin"],
    },
    "entra-owner": {
        "oid": str(uuid.uuid5(uuid.NAMESPACE_URL, "papaia-studio-mock-entra/user/entra-owner")),
        "name": "Olga Owner",
        "groups": [GROUPS["purchasing"]],
        "ty_qual": "2",
        # Confirms the protection of newly pinned tools (four eyes, RT-04).
        "roles": ["data_owner"],
    },
    "entra-overage": {
        "oid": str(uuid.uuid5(uuid.NAMESPACE_URL, "papaia-studio-mock-entra/user/entra-overage")),
        "name": "Owen Overage",
        "groups": OVERAGE_GROUPS,
        "ty_qual": "2",
    },
}


# ---------------------------------------------------------------- RSA ----


def _probably_prime(n: int, rounds: int = 40) -> bool:
    if n < 2:  # noqa: PLR2004
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        x = pow(secrets.randbelow(n - 3) + 2, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if _probably_prime(candidate):
            return candidate


class RsaKey:
    """A 2048-bit RSA key with RS256 (PKCS#1 v1.5, SHA-256) signing."""

    _DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")

    def __init__(self) -> None:
        e = 65537
        while True:
            p, q = _prime(1024), _prime(1024)
            phi = (p - 1) * (q - 1)
            if p != q and phi % e:
                break
        self.n, self.e, self.d = p * q, e, pow(e, -1, phi)
        self.kid = hashlib.sha256(str(self.n).encode()).hexdigest()[:16]

    def sign(self, data: bytes) -> bytes:
        k = (self.n.bit_length() + 7) // 8
        t = self._DIGEST_INFO + hashlib.sha256(data).digest()
        em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        return pow(int.from_bytes(em, "big"), self.d, self.n).to_bytes(k, "big")

    def verify(self, data: bytes, signature: bytes) -> bool:
        k = (self.n.bit_length() + 7) // 8
        em = pow(int.from_bytes(signature, "big"), self.e, self.n).to_bytes(k, "big")
        t = self._DIGEST_INFO + hashlib.sha256(data).digest()
        return hmac.compare_digest(em, b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t)

    def jwk(self) -> dict[str, str]:
        def b64(value: int) -> str:
            return _b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))

        return {
            "kty": "RSA",
            "use": "sig",
            "alg": "RS256",
            "kid": self.kid,
            "n": b64(self.n),
            "e": b64(self.e),
        }


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


KEY = RsaKey()


def sign_jwt(claims: dict[str, Any]) -> str:
    """A compact RS256 JWT."""
    header = {"alg": "RS256", "typ": "JWT", "kid": KEY.kid}
    signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    return f"{signing_input}.{_b64(KEY.sign(signing_input.encode()))}"


def verify_jwt(token: str) -> dict[str, Any] | None:
    """Claims of a token this mock issued and that has not expired."""
    try:
        head, body, signature = token.split(".")
        if not KEY.verify(f"{head}.{body}".encode(), _unb64(signature)):
            return None
        claims: dict[str, Any] = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    return claims if claims.get("exp", 0) > time.time() and claims.get("iss") == ISSUER else None


# ------------------------------------------------------------- tokens ----


def pairwise_sub(oid: str, client_id: str) -> str:
    """Entra's ``sub``: stable per user *and* application, unlike ``oid``."""
    return _b64(hashlib.sha256(f"{oid}|{client_id}|{TENANT}".encode()).digest())


def user_claims(username: str, audience: str, client_id: str) -> dict[str, Any]:
    """Claims Entra puts into ID and access tokens (v2.0)."""
    user = USERS[username]
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": audience,
        "iat": now,
        "nbf": now,
        "exp": now + TOKEN_TTL,
        "tid": TENANT,
        "oid": user["oid"],
        "sub": pairwise_sub(user["oid"], client_id),
        "azp": client_id,
        "ver": "2.0",
        "name": user["name"],
        "preferred_username": f"{username}@mock-entra.example",
        "email": f"{username}@mock-entra.example",
        "ty_qual": user["ty_qual"],
    }
    if user.get("roles"):
        claims["roles"] = list(user["roles"])
    if len(user["groups"]) > 200:  # noqa: PLR2004 - Entra's JWT group limit
        claims["_claim_names"] = {"groups": "src1"}
        claims["_claim_sources"] = {
            "src1": {"endpoint": f"{GRAPH}/users/{user['oid']}/getMemberObjects"}
        }
    else:
        claims["groups"] = list(user["groups"])
    return claims


CODES: dict[str, dict[str, Any]] = {}
REFRESH: dict[str, dict[str, Any]] = {}


def _resource(scope: str) -> str:
    """Audience of an access token for a scope list (``api://x/.default`` -> ``api://x``)."""
    for item in scope.split():
        if item.startswith(("api://", "https://")):
            return item.rsplit("/", 1)[0] if item.endswith("/.default") else item
    return GRAPH_AUDIENCE


def token_response(username: str, client_id: str, scope: str, nonce: str | None) -> dict[str, Any]:
    """Access, ID and refresh token for a signed-in user."""
    access = user_claims(username, _resource(scope), client_id)
    answer: dict[str, Any] = {
        "token_type": "Bearer",
        "expires_in": TOKEN_TTL,
        "scope": scope,
        "access_token": sign_jwt(access),
    }
    if "openid" in scope.split():
        id_claims = user_claims(username, client_id, client_id)
        if nonce:
            id_claims["nonce"] = nonce
        answer["id_token"] = sign_jwt(id_claims)
    if "offline_access" in scope.split() or "openid" in scope.split():
        refresh = secrets.token_urlsafe(32)
        REFRESH[refresh] = {"username": username, "client_id": client_id, "scope": scope}
        answer["refresh_token"] = refresh
    return answer


def _user_by_oid(oid: str) -> str | None:
    return next((name for name, user in USERS.items() if user["oid"] == oid), None)


# --------------------------------------------------------------- HTTP ----

LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Mock Entra ID sign-in</title></head><body><main>
<h1>Sign in (mock Entra ID, test only)</h1>
<form method="post" action="{action}">
{hidden}
<label for="username">User name</label>
<input id="username" name="username" autocomplete="username">
<label for="password">Password</label>
<input id="password" name="password" type="password" autocomplete="current-password">
<button id="kc-login" type="submit">Sign in</button>
</form></main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    """Routes of the mock; every answer is JSON except the login form."""

    server_version = "mock-entra"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: ANN401 - stdlib signature
        """Log path only: query strings carry codes."""
        print(f"{self.command} {self.path.split('?', 1)[0]} {args[1] if len(args) > 1 else ''}")

    def _send(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        content_type = "text/html; charset=utf-8" if isinstance(body, str) else "application/json"
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def _form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode() if length else ""
        if self.headers.get("Content-Type", "").startswith("application/json"):
            data = json.loads(raw or "{}")
            return {k: str(v) for k, v in data.items()} if isinstance(data, dict) else {}
        return {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}

    def _client(self, form: dict[str, str]) -> str | None:
        """Client authentication by secret (post or basic)."""
        client_id, secret = form.get("client_id", ""), form.get("client_secret", "")
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Basic "):
            decoded = base64.b64decode(auth[6:]).decode()
            client_id, _, secret = (urllib.parse.unquote(p) for p in decoded.partition(":"))
        if client_id == CLIENT_ID and CLIENT_SECRET and hmac.compare_digest(secret, CLIENT_SECRET):
            return client_id
        return None

    # GET ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - stdlib name
        """Discovery, keys, the login form, logout, Graph next pages and health."""
        url = urllib.parse.urlsplit(self.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        base = f"/{TENANT}"
        if url.path == "/health":
            self._send(200, {"status": "ok"})
        elif url.path.startswith("/v1.0/") and url.path.endswith("/getMemberObjects"):
            # Graph's next links are followed with GET.
            self._member_objects(url.path)
        elif url.path == f"{base}/v2.0/.well-known/openid-configuration":
            self._send(200, discovery())
        elif url.path == f"{base}/discovery/v2.0/keys":
            self._send(200, {"keys": [KEY.jwk()]})
        elif url.path == f"{base}/oauth2/v2.0/authorize":
            self._authorize_form(query)
        elif url.path == f"{base}/oauth2/v2.0/logout":
            target = query.get("post_logout_redirect_uri", "")
            self._send(302, {}, {"Location": target} if target else None)
        else:
            self._send(404, {"error": "not_found"})

    def _authorize_form(self, query: dict[str, str]) -> None:
        problem = _check_authorize(query)
        if problem:
            self._send(400, {"error": "invalid_request", "error_description": problem})
            return
        hidden = "\n".join(
            f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">'
            for k, v in query.items()
        )
        action = f"/{TENANT}/oauth2/v2.0/authorize"
        self._send(200, LOGIN_PAGE.format(action=action, hidden=hidden))

    # POST -----------------------------------------------------------------
    def do_POST(self) -> None:  # noqa: N802 - stdlib name
        """Login form, token endpoint and Graph."""
        path = urllib.parse.urlsplit(self.path).path
        if path == f"/{TENANT}/oauth2/v2.0/authorize":
            self._login(self._form())
        elif path == f"/{TENANT}/oauth2/v2.0/token":
            self._token(self._form())
        elif path == "/v1.0/me/getMemberObjects" or (
            path.startswith("/v1.0/users/") and path.endswith("/getMemberObjects")
        ):
            self._member_objects(path)
        else:
            self._send(404, {"error": "not_found"})

    def _login(self, form: dict[str, str]) -> None:
        problem = _check_authorize(form)
        username = form.get("username", "")
        if problem or username not in USERS or not PASSWORD:
            self._send(
                400, {"error": "invalid_request", "error_description": problem or "unknown user"}
            )
            return
        if not hmac.compare_digest(form.get("password", ""), PASSWORD):
            self._authorize_form(form)
            return
        code = secrets.token_urlsafe(32)
        CODES[code] = {**form, "username": username, "expires": time.time() + CODE_TTL}
        params = {"code": code, "state": form.get("state", "")}
        self._send(
            302, {}, {"Location": f"{form['redirect_uri']}?{urllib.parse.urlencode(params)}"}
        )

    def _token(self, form: dict[str, str]) -> None:
        client_id = self._client(form)
        if client_id is None:
            self._send(401, {"error": "invalid_client"})
            return
        grant = form.get("grant_type", "")
        if grant == "authorization_code":
            entry = CODES.pop(form.get("code", ""), None)
            verifier = form.get("code_verifier", "")
            challenge = _b64(hashlib.sha256(verifier.encode()).digest())
            if (
                entry is None
                or entry["expires"] < time.time()
                or entry["client_id"] != client_id
                or entry["redirect_uri"] != form.get("redirect_uri")
                or not hmac.compare_digest(challenge, entry["code_challenge"])
            ):
                self._send(400, {"error": "invalid_grant"})
                return
            self._send(
                200,
                token_response(entry["username"], client_id, entry["scope"], entry.get("nonce")),
            )
        elif grant == "refresh_token":
            entry = REFRESH.pop(form.get("refresh_token", ""), None)
            if entry is None or entry["client_id"] != client_id:
                self._send(400, {"error": "invalid_grant"})
                return
            self._send(200, token_response(entry["username"], client_id, entry["scope"], None))
        elif grant == "urn:ietf:params:oauth:grant-type:jwt-bearer":
            self._obo(client_id, form)
        else:
            self._send(400, {"error": "unsupported_grant_type"})

    def _obo(self, client_id: str, form: dict[str, str]) -> None:
        """On-behalf-of: the user's token for this client becomes one for the downstream API."""
        claims = verify_jwt(form.get("assertion", ""))
        scope = form.get("scope", "")
        if form.get("requested_token_use") != "on_behalf_of" or not scope:
            self._send(400, {"error": "invalid_request"})
            return
        if claims is None or client_id not in {claims.get("aud"), claims.get("azp")}:
            self._send(400, {"error": "invalid_grant"})
            return
        username = _user_by_oid(str(claims.get("oid")))
        if username is None:
            self._send(400, {"error": "invalid_grant"})
            return
        audience = _resource(scope)
        access = user_claims(username, audience, audience)
        access["azp"] = client_id
        self._send(
            200,
            {
                "token_type": "Bearer",
                "expires_in": TOKEN_TTL,
                "scope": scope,
                "access_token": sign_jwt(access),
            },
        )

    def _member_objects(self, path: str) -> None:
        """Graph getMemberObjects with paging (``$skiptoken`` is the offset)."""
        claims = verify_jwt(self.headers.get("Authorization", "").removeprefix("Bearer "))
        if claims is None:
            self._send(401, {"error": {"code": "InvalidAuthenticationToken"}})
            return
        oid = str(claims.get("oid")) if path.startswith("/v1.0/me/") else path.split("/")[3]
        username = _user_by_oid(oid)
        if username is None:
            self._send(404, {"error": {"code": "Request_ResourceNotFound"}})
            return
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        start = int(query.get("$skiptoken", ["0"])[0])
        groups = USERS[username]["groups"]
        body: dict[str, Any] = {"value": groups[start : start + PAGE_SIZE]}
        if start + PAGE_SIZE < len(groups):
            body["@odata.nextLink"] = (
                f"{GRAPH}{path.removeprefix('/v1.0')}?$skiptoken={start + PAGE_SIZE}"
            )
        self._send(200, body)


def _check_authorize(params: dict[str, str]) -> str:
    """Authorisation request rules: known client, code flow, PKCE S256, http(s) redirect."""
    if params.get("client_id") != CLIENT_ID:
        return "unknown client_id"
    if params.get("response_type") != "code":
        return "response_type must be code"
    if params.get("code_challenge_method") != "S256" or not params.get("code_challenge"):
        return "PKCE with S256 is required"
    if not params.get("redirect_uri", "").startswith(("https://", "http://")):
        return "redirect_uri is required"
    return ""


def discovery() -> dict[str, Any]:
    """The OIDC discovery document of the tenant (v2.0 endpoints)."""
    base = f"{PUBLIC}/{TENANT}"
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{base}/oauth2/v2.0/authorize",
        "token_endpoint": f"{base}/oauth2/v2.0/token",
        "jwks_uri": f"{base}/discovery/v2.0/keys",
        "end_session_endpoint": f"{base}/oauth2/v2.0/logout",
        "response_types_supported": ["code"],
        "subject_types_supported": ["pairwise"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
        "scopes_supported": ["openid", "profile", "email", "offline_access"],
        "claims_supported": ["sub", "oid", "tid", "name", "preferred_username", "email", "groups"],
        "tenant_region_scope": "EU",
    }


def main() -> None:
    """Serve until stopped."""
    if not CLIENT_SECRET or not PASSWORD:
        raise SystemExit("MOCK_ENTRA_CLIENT_SECRET and MOCK_ENTRA_USER_PASSWORD are required")
    print(f"mock Entra ID for tenant {TENANT} on :{PORT} (test only)")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104 - container port


if __name__ == "__main__":
    main()
