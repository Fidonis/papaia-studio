"""Gateway security token service (spec section 4, ADR-0002).

Two kinds of tokens are minted, both ES256 JWTs signed with the key ring:

**Downstream tokens** for one connector call::

    iss       = gateway public URL
    aud       = connector audience (exactly one)
    sub       = user subject
    act       = {"sub": "app:<app_id>@<release_id>"}   (RFC 8693 actor claim)
    ty_app    = app id, ty_ver = release id, ty_tenant = tenant
    ty_scope  = space-separated scopes granted for *this* call
    ty_roles  = the user's roles minus the configured deny-list
    iat, nbf, exp (<= 300 s), jti

The scope claim carries only the scopes evaluated for the call, never the
app's full grant, so a token replayed for another tool fails the connector's
``ty_scope`` check.

**Principal assertions** for the control plane (``X-Papaia-Studio-Principal``,
``aud=control-plane``). They carry what the control plane needs to authorize
author and admin actions: groups, roles (unfiltered, because the control plane
*is* where administrative roles are exercised, see ADR-0016), qualification
evidence from IdP claims, attributes and the display name for the principal
cache. Lifetime is 60 seconds; the gateway mints one per proxied request.

**App context assertions** (S1, ADR-0034) accompany tool calls on connectors
that receive the person's own IdP token (``token_exchange`` and
``legacy_passthrough``) in ``X-Papaia-Studio-Context``. That token says *who*
calls but not *which app*; the assertion adds the app, release, tenant and the
single scope of the call, bound to the exact bearer token by ``ty_tok`` (its
SHA-256) and to the same ``sub``. It grants nothing: rights still come from the
bearer token, so a server that ignores the header loses nothing, and a server
that enforces it gets per-app attribution and a replay guard (``jti``, at most
60 seconds).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from papaia_studio_core.principal import Principal
from papaia_studio_core.scopes import Scope, format_scopes
from papaia_studio_gateway.crypto import b64url_encode
from papaia_studio_gateway.keys import KeyRing

__all__ = [
    "ASSERTION_TTL_SECONDS",
    "CONTEXT_ASSERTION_TYP",
    "CONTEXT_HEADER",
    "PRINCIPAL_ASSERTION_TYP",
    "TokenService",
    "app_actor",
    "bearer_binding",
]

ASSERTION_TTL_SECONDS = 60
#: JOSE ``typ`` of principal assertions. The control plane requires it, so a
#: downstream token (``typ=JWT``) can never be presented as an assertion even
#: if a connector were registered with the control plane's audience.
PRINCIPAL_ASSERTION_TYP = "ty-principal+jwt"
_ALGORITHM = "ES256"
#: JOSE ``typ`` and HTTP header of app context assertions (contract S1).
CONTEXT_ASSERTION_TYP = "papaia-studio-context+jwt"
CONTEXT_HEADER = "X-Papaia-Studio-Context"
#: Upper bound of the context assertion lifetime (verifiers refuse longer ones).
MAX_CONTEXT_TTL = 60


def bearer_binding(bearer_token: str) -> str:
    """``ty_tok``: base64url (no padding) of SHA-256 over the exact bearer string."""
    return b64url_encode(hashlib.sha256(bearer_token.encode("utf-8")).digest())


def app_actor(app_id: str, release_id: str) -> str:
    """The ``act.sub`` value identifying an app release."""
    return f"app:{app_id}@{release_id}"


@dataclass(frozen=True, slots=True)
class _Release:
    app_id: str
    release_id: str


class TokenService:
    """Mints downstream tokens and control-plane principal assertions."""

    def __init__(
        self,
        keys: KeyRing,
        *,
        issuer: str,
        token_ttl: int,
        role_denylist: frozenset[str],
        control_plane_audience: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        context_ttl: int = MAX_CONTEXT_TTL,
    ) -> None:
        if not 0 < token_ttl <= 300:  # noqa: PLR2004 - spec section 4 limit
            raise ValueError("downstream token lifetime must be within 1..300 seconds")
        if not 10 <= context_ttl <= MAX_CONTEXT_TTL:  # noqa: PLR2004 - contract S1 range
            raise ValueError("context assertion lifetime must be within 10..60 seconds")
        self._context_ttl = context_ttl
        self._keys = keys
        self._issuer = issuer
        self._ttl = token_ttl
        self._denylist = role_denylist
        self._cp_audience = control_plane_audience
        self._clock = clock

    @property
    def issuer(self) -> str:
        """The ``iss`` claim of every minted token."""
        return self._issuer

    def allowed_roles(self, roles: Iterable[str]) -> list[str]:
        """Roles that may be passed downstream (deny-list removed), sorted."""
        return sorted(r for r in roles if r not in self._denylist)

    def _sign(self, claims: dict[str, Any], *, typ: str = "JWT") -> str:
        key = self._keys.signing_key()
        return jwt.encode(
            claims, key.private_key, algorithm=_ALGORITHM, headers={"kid": key.kid, "typ": typ}
        )

    def _base(self, sub: str, audience: str, ttl: int) -> dict[str, Any]:
        now = self._clock()
        issued = int(now.timestamp())
        return {
            "iss": self._issuer,
            "aud": audience,
            "sub": sub,
            "iat": issued,
            "nbf": issued,
            "exp": int((now + timedelta(seconds=ttl)).timestamp()),
            "jti": uuid.uuid4().hex,
        }

    def mint_downstream(
        self,
        principal: Principal,
        *,
        audience: str,
        app_id: str,
        release_id: str,
        scopes: Iterable[Scope],
    ) -> str:
        """Token for one connector call; ``scopes`` must be non-empty."""
        scope_list = list(scopes)
        if not scope_list:
            raise ValueError("a downstream token needs at least one scope")
        if not audience:
            raise ValueError("a downstream token needs an audience")
        if audience in {self._cp_audience, self._issuer}:
            # Defence in depth; the control plane refuses such connector audiences.
            raise ValueError("a downstream token cannot target a platform audience")
        claims = self._base(principal.sub, audience, self._ttl)
        claims.update(
            {
                "act": {"sub": app_actor(app_id, release_id)},
                "ty_app": app_id,
                "ty_ver": release_id,
                "ty_tenant": principal.tenant,
                "ty_scope": format_scopes(scope_list),
                "ty_roles": self.allowed_roles(principal.roles),
            }
        )
        return self._sign(claims)

    def mint_context_assertion(
        self,
        *,
        subject: str,
        audience: str,
        tenant: str,
        app_id: str,
        release_id: str,
        scope: Scope,
        bearer_token: str,
    ) -> str:
        """App context assertion for one tool call (S1).

        ``subject`` must be the ``sub`` of ``bearer_token`` (the person as the
        downstream sees them) and ``audience`` its audience; the verifier
        compares both, and ``ty_tok`` ties the assertion to that exact token
        so it cannot be paired with another person's token.
        """
        if not audience:
            raise ValueError("a context assertion needs an audience")
        if audience in {self._cp_audience, self._issuer}:
            raise ValueError("a context assertion cannot target a platform audience")
        claims = self._base(subject, audience, self._context_ttl)
        claims["jti"] = str(uuid.uuid4())
        claims.update(
            {
                "act": {"sub": app_actor(app_id, release_id)},
                "ty_app": app_id,
                "ty_ver": release_id,
                "ty_tenant": tenant,
                "ty_scope": format_scopes([scope]),
                "ty_tok": bearer_binding(bearer_token),
            }
        )
        return self._sign(claims, typ=CONTEXT_ASSERTION_TYP)

    def mint_principal_assertion(
        self,
        principal: Principal,
        *,
        display_name: str,
        qualification_claims: list[dict[str, Any]],
        channel: str = "shell",
        class_ceiling: str | None = None,
        auth_time: int | None = None,
        contact: tuple[str | None, str] | None = None,
        caller: str | None = None,
    ) -> str:
        """Short-lived assertion for the control plane (``aud=control-plane``).

        ``contact`` (verified mail address, locale) is added as ``ty_email``
        and ``ty_locale`` only when the caller passes it, which the API proxy
        does for the works-council routes alone (mail digest, ADR-0056).

        ``ty_channel`` tells the control plane how the request arrived (shell
        session, CLI or builder token, ADR-0021); ``ty_class_ceiling`` caps the
        data class a CLI or builder request may read; ``auth_time`` is the
        time of the last interactive sign-in (step-up evidence). ``caller``
        (``ty_caller``) names the module that reads the person's data in the
        channel ``tasks``; the control plane checks its routes again.
        """
        claims = self._base(principal.sub, self._cp_audience, ASSERTION_TTL_SECONDS)
        claims["ty_channel"] = channel
        if class_ceiling is not None:
            claims["ty_class_ceiling"] = class_ceiling
        if auth_time is not None:
            claims["auth_time"] = auth_time
        if caller is not None:
            claims["ty_caller"] = caller
        if contact is not None:
            email, locale = contact
            if email:
                claims["ty_email"] = email
            if locale:
                claims["ty_locale"] = locale
        claims.update(
            {
                "ty_tenant": principal.tenant,
                "ty_groups": sorted(principal.groups),
                "ty_roles": sorted(principal.roles),
                "ty_qual": qualification_claims,
                "ty_attrs": dict(sorted(principal.attributes.items())),
                "ty_person": principal.person_id,
                "ty_account": principal.account_type.value,
                "name": display_name,
            }
        )
        return self._sign(claims, typ=PRINCIPAL_ASSERTION_TYP)

    def verify(self, token: str, *, audience: str) -> dict[str, Any]:
        """Verify a token minted by this service (tests and internal checks)."""
        header = jwt.get_unverified_header(token)
        key = self._keys.find(str(header.get("kid", "")))
        if key is None:
            raise jwt.InvalidTokenError("unknown kid")
        claims: dict[str, Any] = jwt.decode(
            token,
            key.private_key.public_key(),
            algorithms=[_ALGORITHM],
            audience=audience,
            issuer=self._issuer,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
        return claims
