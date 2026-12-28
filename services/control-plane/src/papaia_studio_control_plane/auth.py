"""Authentication: principal assertions, internal callers and SCIM clients.

The control plane never trusts identity headers by themselves (spec section
8). Every ``/api/v1`` request must carry ``X-Papaia-Studio-Principal``: a JWT
minted by the gateway STS with ``aud=control-plane``. Verification is strict:

* only asymmetric algorithms from the configured allow-list, and the
  algorithm must match the JWK (no ``alg`` confusion, no ``none``);
* ``kid`` is required and resolved through the gateway JWKS (URL with cache
  and rate-limited refresh on unknown ``kid``, or a static file);
* ``iss``, ``aud``, ``exp``, ``iat`` are required, and the token lifetime
  ``exp - iat`` may not exceed the configured maximum (300 s by default),
  so a leaked assertion is useful only briefly;
* the tenant claim must be a valid tenant identifier.

``/internal/v1`` (gateway only) is authenticated by a shared secret or by a
client-certificate fingerprint header set by the mTLS-terminating proxy.
SCIM uses per-tenant bearer tokens. All secret comparisons are constant time.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import re
import ssl
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
import jwt
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.settings import InternalAuthMode, Settings
from papaia_studio_core.internaltls import CLIENT_IDENTITY_HEADER
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel

__all__ = [
    "PRINCIPAL_HEADER",
    "Actor",
    "JwksProvider",
    "PrincipalClaims",
    "PrincipalVerifier",
    "check_internal_caller",
    "check_scim_token",
]

PRINCIPAL_HEADER = "X-Papaia-Studio-Principal"
TENANT_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"
_TENANT_RE = re.compile(TENANT_PATTERN)
_MAX_TOKEN_BYTES = 16 * 1024


def _unauthenticated(detail: str) -> ProblemError:
    return ProblemError(
        401,
        "unauthenticated",
        detail,
        headers={"WWW-Authenticate": 'Bearer realm="papaia-studio-control-plane"'},
    )


class PrincipalClaims(BaseModel):
    """Claims of the principal assertion that the control plane understands.

    Unknown claims are ignored (the gateway may add more for other audiences).
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    sub: str = Field(min_length=1, max_length=255)
    tenant: str = Field(alias="ty_tenant", pattern=TENANT_PATTERN)
    groups: tuple[str, ...] = Field(default=(), alias="ty_groups", max_length=2000)
    roles: tuple[str, ...] = Field(default=(), alias="ty_roles", max_length=200)
    person_id: str | None = Field(default=None, alias="ty_person", max_length=255)
    account_type: AccountType = Field(
        default=AccountType.PERSONAL, validation_alias=AliasChoices("ty_account", "ty_acct")
    )
    attributes: dict[str, str] = Field(default_factory=dict, alias="ty_attrs", max_length=64)
    #: ``[{"level": int, "source": "idp_claim" | "idp_group"}]`` as the gateway sends
    #: it, or a level name such as ``"Q3"`` from simpler IdP mappings.
    qualification: str | list[dict[str, Any]] | None = Field(
        default=None, alias="ty_qual", max_length=8
    )
    #: Legacy claim; the gateway sends the department in ``ty_attrs`` (B-DEPT).
    legacy_department: str | None = Field(default=None, alias="ty_dept", max_length=255)
    display_name: str | None = Field(default=None, alias="name", max_length=255)
    issued_at: int = Field(alias="iat")
    #: How the request reached the gateway (ADR-0021): ``shell`` for the
    #: browser session, ``cli``/``builder`` for device-grant tokens, ``tasks``
    #: for another module reading the person's tasks (security 1.4). The control
    #: plane enforces the same channel table as the gateway (SR-06). ``me`` is
    #: the personal area's module API (S-23), which only that channel reaches.
    channel: Literal["shell", "cli", "builder", "tasks", "me"] = Field(
        default="shell", alias="ty_channel"
    )
    #: The module that calls for the person (``azp`` of its token, ADR-0091). In
    #: the channel ``tasks`` it opens that module's routes; absent, only the task
    #: routes answer.
    caller: str | None = Field(default=None, alias="ty_caller", max_length=128)
    #: Highest data class a CLI or builder request may read.
    class_ceiling: str | None = Field(default=None, alias="ty_class_ceiling", max_length=32)
    #: Time of the last interactive sign-in (step-up routes).
    auth_time: int | None = Field(default=None, alias="auth_time")
    #: IdP-verified mail address and locale. The gateway sends them only with
    #: shell requests to the works-council routes, where the mail digest
    #: needs them (M8, ADR-0056); every other route ignores them.
    email: str | None = Field(default=None, alias="ty_email", max_length=254)
    locale: str | None = Field(default=None, alias="ty_locale", max_length=16)

    @property
    def department(self) -> str | None:
        """Department of the person: ``ty_attrs.department``, else the legacy ``ty_dept``.

        The gateway's STS puts every mapped IdP attribute into ``ty_attrs``;
        release 0.1 read a separate ``ty_dept`` claim the gateway never sent,
        so the administration's user list showed no department (B-DEPT). The
        legacy claim stays accepted for gateways that still send it.
        """
        value = self.attributes.get("department")
        if isinstance(value, str) and value.strip():
            return value.strip()[:255]
        return self.legacy_department


@dataclass(frozen=True, slots=True)
class Actor:
    """The authenticated caller of an ``/api/v1`` request.

    ``principal`` is the core principal including all *valid, signed*
    qualification evidence from the database plus evidence asserted by the
    IdP claim, so every author-action check uses the same facts.
    """

    principal: Principal
    claims: PrincipalClaims

    @property
    def sub(self) -> str:
        """Subject."""
        return self.principal.sub

    @property
    def tenant(self) -> str:
        """Tenant."""
        return self.principal.tenant

    def has_role(self, *roles: Role) -> bool:
        """True when the caller holds any of ``roles``."""
        return any(role.value in self.principal.roles for role in roles)

    def require_role(self, *roles: Role) -> None:
        """Raise 403 unless the caller holds any of ``roles``."""
        if not self.has_role(*roles):
            raise ProblemError(403, "role_required", "Your roles do not allow this action.")


#: Evidence sources an assertion may carry. LMS imports and quiz results live in
#: the signed attribute store; an assertion claiming them is ignored.
_CLAIM_SOURCES = frozenset({EvidenceSource.IDP_CLAIM, EvidenceSource.IDP_GROUP})


def claim_evidence(claims: PrincipalClaims) -> tuple[Evidence, ...]:
    """Evidence asserted by the IdP (``ty_qual``), valid while the assertion is."""
    raw = claims.qualification
    if raw is None:
        return ()
    achieved = datetime.fromtimestamp(claims.issued_at, UTC)
    items: list[tuple[Any, Any]] = (
        [(raw, EvidenceSource.IDP_CLAIM.value)]
        if isinstance(raw, str)
        else [(item.get("level"), item.get("source")) for item in raw]
    )
    result: list[Evidence] = []
    for level_value, source_value in items:
        try:
            level = (
                QualificationLevel.parse(level_value)
                if isinstance(level_value, str)
                else QualificationLevel(int(level_value))
            )
            source = EvidenceSource(str(source_value))
        except (TypeError, ValueError):
            continue
        if source in _CLAIM_SOURCES:
            result.append(Evidence(level=level, source=source, achieved_at=achieved))
    return tuple(result)


class JwksProvider:
    """Resolves signing keys by ``kid`` from a JWKS URL or file.

    Refreshes on cache expiry and on an unknown ``kid`` (key rotation), but at
    most every ``jwks_min_refresh_seconds`` so that a flood of tokens with
    random ``kid`` values cannot turn the control plane into a request
    amplifier against the gateway.
    """

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._client = client
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()

    @staticmethod
    def _parse(document: Mapping[str, Any]) -> dict[str, jwt.PyJWK]:
        keys: dict[str, jwt.PyJWK] = {}
        for item in document.get("keys", []):
            if not isinstance(item, Mapping) or not item.get("kid"):
                continue
            if item.get("use", "sig") != "sig":
                continue
            try:
                keys[str(item["kid"])] = jwt.PyJWK.from_dict(dict(item))
            except (jwt.PyJWKError, jwt.InvalidKeyError, ValueError, KeyError):
                continue
        return keys

    async def _load(self) -> dict[str, jwt.PyJWK]:
        settings = self._settings
        if settings.principal_jwks_file is not None:
            text = await asyncio.to_thread(settings.principal_jwks_file.read_text, encoding="utf-8")
            return self._parse(json.loads(text))
        if settings.principal_jwks_url is None:  # pragma: no cover - settings validate this
            return {}
        verify: ssl.SSLContext | bool = True
        if settings.tls_ca_file is not None:
            verify = ssl.create_default_context(cafile=str(settings.tls_ca_file))
        client = self._client or httpx.AsyncClient(timeout=5.0, verify=verify)
        try:
            response = await client.get(settings.principal_jwks_url)
            response.raise_for_status()
            return self._parse(response.json())
        finally:
            if self._client is None:
                await client.aclose()

    async def key_for(self, kid: str) -> jwt.PyJWK | None:
        """Key for ``kid`` or ``None`` when unknown after a (rate-limited) refresh."""
        now = time.monotonic()
        stale = now - self._fetched_at > self._settings.jwks_cache_seconds
        if kid in self._keys and not stale:
            return self._keys[kid]
        async with self._lock:
            now = time.monotonic()
            may_refresh = now - self._fetched_at >= self._settings.jwks_min_refresh_seconds
            if (stale or kid not in self._keys) and may_refresh:
                # Keep the previous keys on failure: an unreachable JWKS must not
                # log everybody out, and must not make unknown keys valid.
                with contextlib.suppress(httpx.HTTPError, OSError, ValueError):
                    self._keys = await self._load()
                self._fetched_at = now
            return self._keys.get(kid)


#: JOSE ``typ`` the gateway sets on principal assertions (``papaia_studio_gateway.sts``).
PRINCIPAL_ASSERTION_TYP = "ty-principal+jwt"
#: Claims only downstream connector tokens carry; an assertion never has them.
_DOWNSTREAM_ONLY_CLAIMS = frozenset({"act", "ty_scope", "ty_app", "ty_ver"})


class PrincipalVerifier:
    """Verifies ``X-Papaia-Studio-Principal`` assertions."""

    def __init__(self, settings: Settings, jwks: JwksProvider) -> None:
        self._settings = settings
        self._jwks = jwks

    async def verify(self, token: str | None) -> PrincipalClaims:
        """Return the verified claims or raise 401."""
        settings = self._settings
        if not token:
            raise _unauthenticated("A signed principal assertion is required.")
        if len(token) > _MAX_TOKEN_BYTES:
            raise _unauthenticated("The principal assertion is too large.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise _unauthenticated("The principal assertion is malformed.") from exc
        if str(header.get("typ", "")).lower() != PRINCIPAL_ASSERTION_TYP:
            # Downstream connector tokens share issuer and keys; only the
            # dedicated type marks a principal assertion.
            raise _unauthenticated("The token is not a principal assertion.")
        alg = header.get("alg")
        kid = header.get("kid")
        if alg not in settings.principal_algorithms or not isinstance(kid, str) or not kid:
            raise _unauthenticated("The principal assertion uses an unsupported key or algorithm.")
        key = await self._jwks.key_for(kid)
        if key is None or (key.algorithm_name and key.algorithm_name != alg):
            raise _unauthenticated("The principal assertion is signed by an unknown key.")
        try:
            payload = jwt.decode(
                token,
                key=key,
                algorithms=[alg],
                audience=settings.principal_audience,
                issuer=settings.principal_issuer,
                leeway=settings.principal_leeway_seconds,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise _unauthenticated("The principal assertion is invalid or expired.") from exc
        if _DOWNSTREAM_ONLY_CLAIMS & payload.keys():
            raise _unauthenticated("The token is not a principal assertion.")
        exp, iat = payload.get("exp"), payload.get("iat")
        if not isinstance(exp, int) or not isinstance(iat, int):
            raise _unauthenticated("The principal assertion has invalid timestamps.")
        if exp - iat > settings.principal_max_ttl_seconds:
            raise _unauthenticated("The principal assertion lives too long.")
        if iat > int(time.time()) + settings.principal_leeway_seconds:
            raise _unauthenticated("The principal assertion is not yet valid.")
        try:
            return PrincipalClaims.model_validate(payload)
        except ValidationError as exc:
            raise _unauthenticated("The principal assertion lacks required claims.") from exc


def build_principal(claims: PrincipalClaims, evidence: tuple[Evidence, ...]) -> Principal:
    """Core principal from verified claims and stored evidence."""
    return Principal(
        sub=claims.sub,
        tenant=claims.tenant,
        groups=frozenset(claims.groups),
        roles=frozenset(claims.roles),
        qualifications=evidence + claim_evidence(claims),
        attributes=dict(claims.attributes),
        person_id=claims.person_id,
        account_type=claims.account_type,
    )


#: The only internal routes the app-host's own credential opens: the kill
#: list and its version counter. The app-host polls the counter every second
#: and refetches the list only when it moved (ADR-0012); the counter carries
#: no app, tenant or policy content, so opening it adds nothing to read.
APP_HOST_ROUTES = frozenset({"/internal/v1/killswitch/releases", "/internal/v1/killswitch/version"})


def check_internal_caller(
    settings: Settings, headers: Mapping[str, str], *, path: str | None = None
) -> None:
    """Authenticate a call to ``/internal/v1`` or raise 401.

    The gateway's credential opens every internal route. The app-host's
    separate credential opens only :data:`APP_HOST_ROUTES` (``path``), so
    that the internet-facing static server cannot read policy bundles,
    resolve releases or write drift and usage reports.
    """
    app_host_route = path in APP_HOST_ROUTES
    if settings.internal_auth_mode is InternalAuthMode.SECRET:
        # ``Authorization: Bearer <secret>``, as for every internal caller (ADR-0016).
        scheme, _, given = headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and given:
            accepted = [settings.internal_secret]
            if app_host_route:
                accepted.append(settings.internal_app_host_secret)
            for expected in accepted:
                if expected is not None and hmac.compare_digest(
                    given.encode("utf-8"), expected.get_secret_value().encode("utf-8")
                ):
                    return
    elif settings.internal_auth_mode is InternalAuthMode.MTLS:
        # Set by the control plane's own TLS listener from the verified client
        # certificate; a header of that name from the client is always removed.
        given = headers.get(CLIENT_IDENTITY_HEADER, "").strip()
        allowed = list(settings.internal_mtls_identities)
        if app_host_route:
            allowed += settings.internal_app_host_mtls_identities
        if given and any(hmac.compare_digest(given.encode(), name.encode()) for name in allowed):
            return
    else:
        given = headers.get(settings.internal_mtls_header, "").replace(":", "").strip().lower()
        allowed = list(settings.internal_mtls_fingerprints)
        if app_host_route:
            allowed += settings.internal_app_host_mtls_fingerprints
        if given and any(hmac.compare_digest(given, fp) for fp in allowed):
            return
    raise _unauthenticated("Internal endpoints are reserved for platform components.")


def check_scim_token(settings: Settings, authorization: str | None) -> str:
    """Return the tenant of a valid SCIM bearer token or raise 401."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauthenticated("A SCIM bearer token is required.")
    tenant: str | None = None
    for candidate, expected in settings.scim_token_map().items():
        # Compare against every token to keep timing independent of position.
        if hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
            tenant = candidate
    if tenant is None or not _TENANT_RE.match(tenant):
        raise _unauthenticated("The SCIM bearer token is not valid.")
    return tenant
