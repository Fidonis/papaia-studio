"""Validation of gateway STS tokens (spec section 4, ADR-0002).

The gateway mints a short-lived ES256 JWT for every downstream call. A
connector that trusts the gateway's JWKS must check, in this order:

1. Signature with a key from the gateway JWKS (``kid``), algorithm ES256
   only; ``alg`` from the token header is never trusted beyond that. The
   header ``typ`` must be ``JWT``: the gateway signs its app context
   assertions (``typ: papaia-studio-context+jwt``, header
   ``X-Papaia-Studio-Context``) with the same key and issuer, and an
   assertion must never pass as a bearer token (RT-05, third review round).
2. ``iss`` equals the configured gateway issuer.
3. ``aud`` equals *this* connector's audience, as a single value. A token
   minted for connector A therefore cannot be replayed at connector B, and a
   multi-audience token cannot be used as a master key.
4. ``exp``/``iat`` present, not expired, and ``exp - iat`` at most 300 s.
5. For tool calls: ``ty_app``, ``ty_ver``, ``act.sub == "app:<ty_app>@<ty_ver>"``
   and the canonical tool scope in ``ty_scope``.

Steps 1 to 4 run in :class:`StsTokenVerifier` for every HTTP request (the MCP
SDK's bearer middleware answers 401 otherwise). Step 5 runs per tool in
:func:`authorize`, because discovery requests (``initialize``,
``tools/list``) are made by the gateway when pinning schemas and are not
bound to an app.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import anyio
import httpx
import jwt
from jwt.algorithms import ECAlgorithm
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

__all__ = [
    "MAX_TOKEN_LIFETIME",
    "AuthorizedCall",
    "JwksCache",
    "StsTokenVerifier",
    "authorize",
]

logger = logging.getLogger(__name__)

MAX_TOKEN_LIFETIME: Final = 300
MAX_TOKEN_BYTES: Final = 8 * 1024
MAX_JWKS_BYTES: Final = 64 * 1024
_ALGORITHM: Final = "ES256"
#: ``typ`` of gateway STS tokens; context assertions carry another one.
DOWNSTREAM_TYP: Final = "JWT"


@dataclass
class JwksCache:
    """Fetches and caches the gateway's public keys.

    Keys are refreshed after ``ttl`` seconds and, for an unknown ``kid``, at
    most once per ``min_refresh_interval`` so that a stream of forged tokens
    with random key ids cannot turn the connector into a JWKS request
    amplifier. During key rotation the gateway publishes both keys, so a
    refresh on an unknown ``kid`` picks up the new key.
    """

    client: httpx.AsyncClient
    url: str
    ttl: float = 300.0
    min_refresh_interval: float = 10.0
    clock: Callable[[], float] = time.monotonic
    _keys: dict[str, Any] = field(default_factory=dict, init=False)
    _fetched_at: float | None = field(default=None, init=False)
    _lock: anyio.Lock = field(default_factory=anyio.Lock, init=False)

    async def key(self, kid: str) -> Any | None:
        """Public key for ``kid`` or ``None``."""
        now = self.clock()
        stale = self._fetched_at is None or now - self._fetched_at > self.ttl
        unknown = kid not in self._keys and (
            self._fetched_at is None or now - self._fetched_at > self.min_refresh_interval
        )
        if stale or unknown:
            await self._refresh()
        return self._keys.get(kid)

    async def _refresh(self) -> None:
        async with self._lock:
            try:
                response = await self.client.get(self.url)
                if response.status_code != httpx.codes.OK:
                    raise ValueError(f"JWKS endpoint answered {response.status_code}")
                if len(response.content) > MAX_JWKS_BYTES:
                    raise ValueError("JWKS document too large")
                self._keys = _parse_jwks(json.loads(response.content))
            except (httpx.HTTPError, ValueError) as exc:
                # Keep the previous keys: a transient JWKS outage must not
                # reject tokens signed with keys we already trust.
                logger.warning("JWKS refresh failed: %s", type(exc).__name__)
            finally:
                self._fetched_at = self.clock()


def _parse_jwks(document: object) -> dict[str, Any]:
    if not isinstance(document, Mapping) or not isinstance(document.get("keys"), list):
        raise ValueError("JWKS must be an object with a keys list")
    keys: dict[str, Any] = {}
    for entry in document["keys"]:
        if not isinstance(entry, Mapping):
            continue
        kid = entry.get("kid")
        # Only P-256 signing keys are acceptable for ES256; anything else in
        # the set (encryption keys, RSA keys) is ignored, not trusted.
        if (
            not isinstance(kid, str)
            or entry.get("kty") != "EC"
            or entry.get("crv") != "P-256"
            or entry.get("use", "sig") != "sig"
            or "d" in entry
        ):
            continue
        keys[kid] = ECAlgorithm.from_jwk(json.dumps(dict(entry)))
    return keys


@dataclass
class StsTokenVerifier:
    """MCP ``TokenVerifier`` for gateway STS tokens (steps 1 to 4)."""

    jwks: JwksCache
    issuer: str
    audience: str
    leeway: float = 10.0

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return the access token, or ``None`` (the SDK answers 401)."""
        try:
            return await self._verify(token)
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            logger.info("rejected token: %s", type(exc).__name__)
            return None

    async def _verify(self, token: str) -> AccessToken | None:  # noqa: PLR0911 - one guard per check
        if len(token) > MAX_TOKEN_BYTES:
            return None
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != _ALGORITHM or not isinstance(kid, str):
            return None
        if header.get("typ") != DOWNSTREAM_TYP:
            # A context assertion (or any other token type) is not a bearer token.
            return None
        key = await self.jwks.key(kid)
        if key is None:
            return None
        claims: dict[str, Any] = jwt.decode(
            token,
            key=key,
            algorithms=[_ALGORITHM],
            issuer=self.issuer,
            options={"require": ["iss", "aud", "sub", "exp", "iat"], "verify_aud": False},
            leeway=self.leeway,
        )
        audience = claims["aud"]
        if isinstance(audience, list) and len(audience) == 1:
            audience = audience[0]
        if audience != self.audience:
            return None
        exp, iat = claims["exp"], claims["iat"]
        if not isinstance(exp, int) or not isinstance(iat, int) or isinstance(exp, bool):
            return None
        if exp - iat > MAX_TOKEN_LIFETIME or iat > time.time() + self.leeway:
            return None
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            return None
        if "ty_tok" in claims:
            # Only context assertions bind to another token; refuse them even
            # if a future gateway changed the header type.
            return None
        raw_scope = claims.get("ty_scope", "")
        if not isinstance(raw_scope, str):
            return None
        app = claims.get("ty_app")
        return AccessToken(
            token=token,
            client_id=f"app:{app}" if isinstance(app, str) and app else "gateway",
            scopes=raw_scope.split(),
            expires_at=exp,
            resource=self.audience,
            subject=claims["sub"],
            claims=claims,
        )


@dataclass(frozen=True, slots=True)
class AuthorizedCall:
    """Who is calling a tool, after step 5 succeeded.

    ``subject`` is the end user's ``sub``. The demo connector never stores it
    in clear text; see :mod:`papaia_studio_demo_connector.store`.
    """

    subject: str
    app: str | None
    version: str | None
    open_mode: bool = False


#: Principal used when the server runs in the development-only open mode.
OPEN_MODE_CALL: Final = AuthorizedCall(subject="dev-user", app=None, version=None, open_mode=True)


def _access_token(ctx: Context) -> AccessToken | None:
    request = ctx.request_context.request
    user = getattr(request, "scope", {}).get("user") if request is not None else None
    return user.access_token if isinstance(user, AuthenticatedUser) else None


def authorize(ctx: Context, scope: str, *, open_mode: bool) -> AuthorizedCall:
    """Step 5: bind the call to an app release and require the tool scope.

    Raises :class:`ToolError` with a stable code; the message never echoes
    token contents.
    """
    if open_mode:
        return OPEN_MODE_CALL
    token = _access_token(ctx)
    if token is None or token.claims is None or token.subject is None:
        raise ToolError("denied: unauthenticated")
    claims = token.claims
    app, version, actor = claims.get("ty_app"), claims.get("ty_ver"), claims.get("act")
    if not isinstance(app, str) or not app or not isinstance(version, str) or not version:
        raise ToolError("denied: token is not bound to an app release")
    if not isinstance(actor, Mapping) or actor.get("sub") != f"app:{app}@{version}":
        raise ToolError("denied: actor does not match the app release")
    if scope not in token.scopes:
        raise ToolError("denied: scope not granted")
    return AuthorizedCall(subject=token.subject, app=app, version=version)
