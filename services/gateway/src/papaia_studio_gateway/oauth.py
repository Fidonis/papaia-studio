"""OAuth 2.0 authorization server for the CLI and the builder MCP server (ADR-0013, ADR-0021).

The browser never sees an OAuth token: it keeps its cookie session (BFF).
Command-line and builder clients cannot hold a cookie session, so the
gateway issues them *opaque* bearer tokens:

* **Device authorization grant** (RFC 8628) for ``papaia-studio login`` and for
  registered builder chat clients. The person confirms the sign-in on a page
  of the shell, where they are already signed in with their company account.
* **Refresh tokens** that rotate on every use; presenting a used refresh
  token again revokes the whole grant (token theft detection).
* **Introspection** (RFC 7662) for the builder MCP server, the only
  confidential client (``papaia-studio-builder-mcp``).
* **Token exchange** (RFC 8693): the builder MCP server swaps a builder
  token (audience: its resource URL) for one whose audience is the
  control-plane API. Both belong to the same grant; revoking it kills both.
* **Revocation** (RFC 7009), and a list of a person's own grants in the shell.
* **The platform's person token** (ADR-0094): in the papaia stack the builder
  MCP server may also present the token the workplace exchanged for a person.
  Only introspection and exchange by that server accept it; it opens an
  internal grant that ends with the token, never yields a refresh token and is
  no device sign-in of the person. :meth:`OAuthServer.introspect`, which the
  API proxy uses, never accepts it.

Every grant carries a **channel** (``ty_channel``): ``cli`` or ``builder``.
Tokens of these channels can only reach an allowlist of control-plane routes
(:mod:`papaia_studio_gateway.channels`): they create drafts and commits but can
never publish, promote, roll back or approve. The data **ceiling**
(``ty_class_ceiling``, ADR-0008) is ``internal`` at most.

The grant stores a snapshot of the person's identity taken from their shell
session at confirmation time. Grants expire absolutely
(``PAPAIA_STUDIO_OAUTH_GRANT_MAX_AGE``, default 12 hours). Since release 0.2
the snapshot is also refreshed from the control plane's directory state
(M6, ADR-0036) before a token is accepted when it is older than
``PAPAIA_STUDIO_GRANT_REFRESH_SECONDS`` or was marked by a ``groups_changed``
revocation (``identity_refreshed_at`` is then ``NULL``); a deactivated person's
grant is revoked on the spot. If the control plane cannot be reached the
existing snapshot is kept (fail open for at most the refresh interval plus
the outage, never past the grant's absolute lifetime), because a
control-plane restart must not sign out every command-line user.

**The switches for builder clients** are asked for the person's tenant wherever a
grant of the channel ``builder`` is used (:meth:`OAuthServer.client_access`): first
the tenant's switch (preset ``builder_clients_enabled``), then the registration of
the one program (ADR-0099). Confirmation, device code, refresh and exchange refuse
here, the API proxy asks for every request, and introspection tells the builder
server (``ty_builder_clients``). Grants are not revoked: they work again when the
switch is turned on within their lifetime. A policy or registry that cannot be read
counts as off. The workplace has no registration and keeps its reading tools
(:func:`papaia_studio_core.channels.builder_reads`), so its exchange stays open.

**Registered chat clients** (ADR-0099) use the same device sign-in under their own
id and name. The start knows no person yet and looks the id up for the default
tenant; every later step asks the person's tenant. The ceiling in force is the
lowest of grant, registration and ``internal``, worked out at each use and never
written back: a lowered ceiling binds running tokens, a raised one goes no further
than what the person confirmed.

Tokens are random 256-bit values stored as SHA-256 digests.
"""

from __future__ import annotations

import secrets
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.channels import (
    BUILTIN_BUILDER_CLIENT,
    RESERVED_BUILDER_CLIENTS,
    BuilderClients,
)
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.messages import message
from papaia_studio_gateway.claims import Identity
from papaia_studio_gateway.controlplane import BuilderRegistration
from papaia_studio_gateway.crypto import constant_time_equals, token_digest
from papaia_studio_gateway.platform_builder import (
    BUILDER_AUDIENCE,
    WORKPLACE_CLIENT_ID,
    PlatformBuilderTokens,
    PlatformTokenError,
    looks_like_jwt,
)

__all__ = [
    "ACCESS_TOKEN_TYPE",
    "DEVICE_GRANT",
    "TOKEN_EXCHANGE_GRANT",
    "Channel",
    "DeviceRequest",
    "Grant",
    "MemoryOAuthStore",
    "OAuthClient",
    "OAuthError",
    "OAuthServer",
    "OAuthSettings",
    "OAuthStore",
    "PostgresOAuthStore",
    "PrincipalLookup",
    "TokenRecord",
    "normalize_user_code",
]

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
TOKEN_EXCHANGE_GRANT = "urn:ietf:params:oauth:grant-type:token-exchange"  # noqa: S105 - URN
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"  # noqa: S105 - URN
#: Unambiguous consonants only: no vowels (no words), no 0/O, 1/I/L confusion.
USER_CODE_ALPHABET = "BCDFGHJKMNPQRSTVWXZ"
USER_CODE_LENGTH = 8
MAX_BUILDER_CEILING = DataClass.INTERNAL
#: API tokens of platform grants a process hands out again (memory bound).
_ISSUED_MAX = 2048


class Channel(StrEnum):
    """How a request reaches the platform (``ty_channel``)."""

    SHELL = "shell"
    CLI = "cli"
    BUILDER = "builder"


class OAuthError(Exception):
    """An RFC 6749 error response (``error`` code, HTTP status)."""

    def __init__(
        self,
        error: str,
        description: str = "",
        status: int = 400,
        *,
        event: str | None = None,
        grant: Grant | None = None,
    ) -> None:
        super().__init__(error)
        self.error = error
        self.description = description
        self.status = status
        #: Security event to record for this failure (for example token reuse).
        self.event = event
        #: Tenant and program the event is about, where the request names neither.
        self.tenant = grant.tenant if grant else None
        self.client_id = grant.client_id if grant else None

    def body(self) -> dict[str, str]:
        """JSON body; descriptions are fixed texts, never input echoes."""
        data = {"error": self.error}
        if self.description:
            data["error_description"] = self.description
        return data


@dataclass(frozen=True, slots=True)
class OAuthClient:
    """A registered client."""

    client_id: str
    name: str
    channel: Channel
    confidential: bool = False
    secret_digest: bytes | None = None
    ceiling: DataClass = DataClass.INTERNAL
    #: Default token audience (resource) when the request names none.
    audience: str = ""
    #: Resources this client may request (RFC 8707 ``resource``).
    resources: frozenset[str] = frozenset()

    def authenticate(self, secret: str | None) -> bool:
        """Constant-time secret check (confidential clients only)."""
        if not self.confidential or self.secret_digest is None or not secret:
            return False
        return constant_time_equals(token_digest(secret).hex(), self.secret_digest.hex())


@dataclass(frozen=True, slots=True)
class OAuthSettings:
    """Lifetimes and limits."""

    issuer: str
    api_audience: str
    builder_resource: str
    device_code_ttl: int = 600
    poll_interval: int = 5
    access_token_ttl: int = 900
    refresh_token_ttl: int = 12 * 3600
    grant_max_age: int = 12 * 3600
    verification_path: str = "/gw/v1/oauth/device"
    #: Maximum age of a grant's identity snapshot (M6, 60..3600).
    grant_refresh_seconds: int = 900
    #: Whose registrations the start of a device sign-in reads: no person is known yet.
    default_tenant: str = "default"


@dataclass(frozen=True, slots=True)
class DeviceRequest:
    """A pending device authorization."""

    device_hash: bytes
    user_code: str
    client_id: str
    audience: str
    scope: str
    status: str  # pending | approved | denied | consumed
    created_at: datetime
    expires_at: datetime
    interval: int
    last_poll: datetime | None = None
    identity: Identity | None = None
    approved_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Grant:
    """A confirmed authorization of one person for one client."""

    id: str
    tenant: str
    sub: str
    client_id: str
    channel: Channel
    ceiling: DataClass
    identity: Identity
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    #: When the identity snapshot was last refreshed (``None``: refresh due).
    identity_refreshed_at: datetime | None = None

    def active(self, now: datetime) -> bool:
        """Not revoked and within its absolute lifetime."""
        return self.revoked_at is None and now < self.expires_at


@dataclass(frozen=True, slots=True)
class TokenRecord:
    """An issued access or refresh token (stored as digest)."""

    digest: bytes
    grant_id: str
    kind: str  # access | refresh
    audience: str
    client_id: str
    issued_at: datetime
    expires_at: datetime
    used_at: datetime | None = None


class OAuthStore(Protocol):
    """Persistence of device requests, grants and tokens."""

    async def put_device(self, request: DeviceRequest) -> None:
        """Insert or replace a device request."""
        ...

    async def device_by_hash(self, device_hash: bytes) -> DeviceRequest | None:
        """Look up by device code digest."""
        ...

    async def device_by_user_code(self, user_code: str) -> DeviceRequest | None:
        """Look up by normalised user code."""
        ...

    async def transition_device(self, request: DeviceRequest, *, expected: str) -> bool:
        """Store ``request`` only while the stored status is ``expected`` (atomic).

        Two polls racing for one approval, or an approval racing with a
        denial, must not both win: exactly one transition succeeds (SR-08).
        """
        ...

    async def put_grant(self, grant: Grant) -> None:
        """Insert or replace a grant."""
        ...

    async def mark_grants_for_refresh(self, tenant: str, sub: str) -> int:
        """Make the next use of each active grant of a person refresh its identity."""
        ...

    async def revoke_grants_of(self, tenant: str, sub: str, now: datetime) -> int:
        """Revoke every active grant of a person; returns the number revoked."""
        ...

    async def grant(self, grant_id: str) -> Grant | None:
        """Load a grant."""
        ...

    async def grants_of(self, tenant: str, sub: str) -> list[Grant]:
        """Device sign-ins of one person (newest first), without internal platform grants."""
        ...

    async def put_token(self, token: TokenRecord) -> None:
        """Insert a token."""
        ...

    async def token(self, digest: bytes) -> TokenRecord | None:
        """Load a token."""
        ...

    async def use_token(self, digest: bytes, now: datetime) -> bool:
        """Mark a refresh token used; ``False`` if it was used before (atomic)."""
        ...

    async def purge(self, now: datetime) -> int:
        """Drop expired device requests, tokens and grants."""
        ...


class MemoryOAuthStore:
    """Process-local store (tests, development)."""

    def __init__(self) -> None:
        self.devices: dict[bytes, DeviceRequest] = {}
        self.grants: dict[str, Grant] = {}
        self.tokens: dict[bytes, TokenRecord] = {}

    async def put_device(self, request: DeviceRequest) -> None:
        """Insert or replace."""
        self.devices[request.device_hash] = request

    async def device_by_hash(self, device_hash: bytes) -> DeviceRequest | None:
        """By digest."""
        return self.devices.get(device_hash)

    async def device_by_user_code(self, user_code: str) -> DeviceRequest | None:
        """By user code."""
        return next((d for d in self.devices.values() if d.user_code == user_code), None)

    async def transition_device(self, request: DeviceRequest, *, expected: str) -> bool:
        """Compare-and-set on the status (single event loop: no await in between)."""
        current = self.devices.get(request.device_hash)
        if current is None or current.status != expected:
            return False
        self.devices[request.device_hash] = request
        return True

    async def put_grant(self, grant: Grant) -> None:
        """Insert or replace."""
        self.grants[grant.id] = grant

    async def mark_grants_for_refresh(self, tenant: str, sub: str) -> int:
        """Clear ``identity_refreshed_at`` of the person's active grants."""
        count = 0
        for key, grant in list(self.grants.items()):
            if grant.tenant == tenant and grant.sub == sub and grant.revoked_at is None:
                self.grants[key] = replace(grant, identity_refreshed_at=None)
                count += 1
        return count

    async def revoke_grants_of(self, tenant: str, sub: str, now: datetime) -> int:
        """Revoke the person's active grants."""
        count = 0
        for key, grant in list(self.grants.items()):
            if grant.tenant == tenant and grant.sub == sub and grant.revoked_at is None:
                self.grants[key] = replace(grant, revoked_at=now)
                count += 1
        return count

    async def grant(self, grant_id: str) -> Grant | None:
        """By id."""
        return self.grants.get(grant_id)

    async def grants_of(self, tenant: str, sub: str) -> list[Grant]:
        """Of one person."""
        return sorted(
            (
                g
                for g in self.grants.values()
                if g.tenant == tenant and g.sub == sub and g.client_id != WORKPLACE_CLIENT_ID
            ),
            key=lambda g: g.created_at,
            reverse=True,
        )

    async def put_token(self, token: TokenRecord) -> None:
        """Insert."""
        self.tokens[token.digest] = token

    async def token(self, digest: bytes) -> TokenRecord | None:
        """By digest."""
        return self.tokens.get(digest)

    async def use_token(self, digest: bytes, now: datetime) -> bool:
        """Mark used once."""
        record = self.tokens.get(digest)
        if record is None or record.used_at is not None:
            return False
        self.tokens[digest] = replace(record, used_at=now)
        return True

    async def purge(self, now: datetime) -> int:
        """Drop expired entries."""
        removed = 0
        for key in [k for k, v in self.devices.items() if v.expires_at <= now]:
            del self.devices[key]
            removed += 1
        for digest in [k for k, v in self.tokens.items() if v.expires_at <= now]:
            del self.tokens[digest]
            removed += 1
        for grant_id in [k for k, v in self.grants.items() if v.expires_at <= now]:
            del self.grants[grant_id]
            removed += 1
        return removed


def _grant_from_row(row: Any) -> Grant:
    gid, tenant, sub, client_id, channel, ceiling, identity, created, expires, revoked, fresh = row
    return Grant(
        id=gid,
        tenant=tenant,
        sub=sub,
        client_id=client_id,
        channel=Channel(channel),
        ceiling=parse_data_class(ceiling),
        identity=Identity.from_json(identity),
        created_at=created,
        expires_at=expires,
        revoked_at=revoked,
        identity_refreshed_at=fresh,
    )


def _device_from_row(row: Any) -> DeviceRequest:
    (
        device_hash,
        user_code,
        client_id,
        audience,
        scope,
        status,
        created,
        expires,
        interval,
        last_poll,
        identity,
        approved_at,
    ) = row
    return DeviceRequest(
        device_hash=bytes(device_hash),
        user_code=user_code,
        client_id=client_id,
        audience=audience,
        scope=scope,
        status=status,
        created_at=created,
        expires_at=expires,
        interval=int(interval),
        last_poll=last_poll,
        identity=None if identity is None else Identity.from_json(identity),
        approved_at=approved_at,
    )


_DEVICE_COLUMNS = (
    "device_hash, user_code, client_id, audience, scope, status, created_at, expires_at, "
    "interval_s, last_poll, identity, approved_at"
)
_GRANT_COLUMNS = (
    "id, tenant_id, sub, client_id, channel, ceiling, identity, created_at, expires_at, "
    "revoked_at, identity_refreshed_at"
)


class PostgresOAuthStore:
    """Tables ``gateway.oauth_device_codes``, ``oauth_grants`` and ``oauth_tokens``."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def put_device(self, request: DeviceRequest) -> None:
        """Upsert."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.oauth_device_codes
                    (device_hash, user_code, client_id, audience, scope, status, created_at,
                     expires_at, interval_s, last_poll, identity, approved_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (device_hash) DO UPDATE SET
                    status = EXCLUDED.status, interval_s = EXCLUDED.interval_s,
                    last_poll = EXCLUDED.last_poll, identity = EXCLUDED.identity,
                    approved_at = EXCLUDED.approved_at
                """,
                (
                    request.device_hash,
                    request.user_code,
                    request.client_id,
                    request.audience,
                    request.scope,
                    request.status,
                    request.created_at,
                    request.expires_at,
                    request.interval,
                    request.last_poll,
                    None if request.identity is None else Jsonb(request.identity.to_json()),
                    request.approved_at,
                ),
            )

    async def transition_device(self, request: DeviceRequest, *, expected: str) -> bool:
        """Conditional update: only one of several racing transitions finds ``expected``."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                UPDATE gateway.oauth_device_codes SET
                    status = %s, interval_s = %s, last_poll = %s, identity = %s, approved_at = %s
                WHERE device_hash = %s AND status = %s
                """,
                (
                    request.status,
                    request.interval,
                    request.last_poll,
                    None if request.identity is None else Jsonb(request.identity.to_json()),
                    request.approved_at,
                    request.device_hash,
                    expected,
                ),
            )
            return bool(result.rowcount)

    async def _device(self, column: str, value: Any) -> DeviceRequest | None:
        async with self._pool.connection() as conn:
            result = await conn.execute(
                (
                    f"SELECT {_DEVICE_COLUMNS} FROM gateway.oauth_device_codes "  # noqa: S608
                    f"WHERE {column} = %s"
                ).encode(),
                (value,),
            )
            row = await result.fetchone()
        return None if row is None else _device_from_row(row)

    async def device_by_hash(self, device_hash: bytes) -> DeviceRequest | None:
        """By digest."""
        return await self._device("device_hash", device_hash)

    async def device_by_user_code(self, user_code: str) -> DeviceRequest | None:
        """By user code."""
        return await self._device("user_code", user_code)

    async def put_grant(self, grant: Grant) -> None:
        """Upsert (revocation and the refreshed identity snapshot).

        A revocation is never undone by an upsert of an older copy: once set,
        ``revoked_at`` stays.
        """
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.oauth_grants
                    (id, tenant_id, sub, client_id, channel, ceiling, identity, created_at,
                     expires_at, revoked_at, identity_refreshed_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    revoked_at = COALESCE(gateway.oauth_grants.revoked_at, EXCLUDED.revoked_at),
                    identity = EXCLUDED.identity,
                    identity_refreshed_at = EXCLUDED.identity_refreshed_at
                """,
                (
                    grant.id,
                    grant.tenant,
                    grant.sub,
                    grant.client_id,
                    grant.channel.value,
                    grant.ceiling.value,
                    Jsonb(grant.identity.to_json()),
                    grant.created_at,
                    grant.expires_at,
                    grant.revoked_at,
                    grant.identity_refreshed_at,
                ),
            )

    async def mark_grants_for_refresh(self, tenant: str, sub: str) -> int:
        """Clear ``identity_refreshed_at`` of the person's active grants."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                UPDATE gateway.oauth_grants SET identity_refreshed_at = NULL
                WHERE tenant_id = %s AND sub = %s AND revoked_at IS NULL
                """,
                (tenant, sub),
            )
            return int(result.rowcount)

    async def revoke_grants_of(self, tenant: str, sub: str, now: datetime) -> int:
        """Revoke the person's active grants."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                UPDATE gateway.oauth_grants SET revoked_at = %s
                WHERE tenant_id = %s AND sub = %s AND revoked_at IS NULL
                """,
                (now, tenant, sub),
            )
            return int(result.rowcount)

    async def grant(self, grant_id: str) -> Grant | None:
        """By id."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                f"SELECT {_GRANT_COLUMNS} FROM gateway.oauth_grants WHERE id = %s".encode(),  # noqa: S608
                (grant_id,),
            )
            row = await result.fetchone()
        return None if row is None else _grant_from_row(row)

    async def grants_of(self, tenant: str, sub: str) -> list[Grant]:
        """Of one person."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                (
                    f"SELECT {_GRANT_COLUMNS} FROM gateway.oauth_grants "  # noqa: S608
                    "WHERE tenant_id = %s AND sub = %s AND client_id <> %s "
                    "ORDER BY created_at DESC LIMIT 100"
                ).encode(),
                (tenant, sub, WORKPLACE_CLIENT_ID),
            )
            rows = await result.fetchall()
        return [_grant_from_row(r) for r in rows]

    async def put_token(self, token: TokenRecord) -> None:
        """Insert."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.oauth_tokens
                    (token_hash, grant_id, kind, audience, client_id, issued_at, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    token.digest,
                    token.grant_id,
                    token.kind,
                    token.audience,
                    token.client_id,
                    token.issued_at,
                    token.expires_at,
                ),
            )

    async def token(self, digest: bytes) -> TokenRecord | None:
        """By digest."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT grant_id, kind, audience, client_id, issued_at, expires_at, used_at
                FROM gateway.oauth_tokens WHERE token_hash = %s
                """,
                (digest,),
            )
            row = await result.fetchone()
        if row is None:
            return None
        return TokenRecord(digest, row[0], row[1], row[2], row[3], row[4], row[5], row[6])

    async def use_token(self, digest: bytes, now: datetime) -> bool:
        """Atomic first use."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                UPDATE gateway.oauth_tokens SET used_at = %s
                WHERE token_hash = %s AND used_at IS NULL
                """,
                (now, digest),
            )
            return bool(result.rowcount)

    async def purge(self, now: datetime) -> int:
        """Drop expired entries (tokens go with their grants)."""
        async with self._pool.connection() as conn:
            removed = 0
            for statement in (
                "DELETE FROM gateway.oauth_device_codes WHERE expires_at <= %s",
                "DELETE FROM gateway.oauth_tokens WHERE expires_at <= %s",
                "DELETE FROM gateway.oauth_grants WHERE expires_at <= %s",
            ):
                result = await conn.execute(statement.encode(), (now,))
                removed += int(result.rowcount)
            return removed


def normalize_user_code(value: str) -> str | None:
    """Canonical user code (upper case, no separators) or ``None`` when malformed."""
    cleaned = "".join(ch for ch in value.upper() if ch not in "- ")
    if len(cleaned) != USER_CODE_LENGTH or any(ch not in USER_CODE_ALPHABET for ch in cleaned):
        return None
    return cleaned


def format_user_code(code: str) -> str:
    """``BCDF-GHJK`` for display."""
    return f"{code[:4]}-{code[4:]}"


@dataclass(frozen=True, slots=True)
class Introspection:
    """A validated access token with its grant."""

    token: TokenRecord
    grant: Grant


#: ``(tenant, sub)`` to ``(active, groups, roles)``; ``None`` when unknown.
#: Raises on transport failure (the snapshot is then kept).
PrincipalLookup = Callable[
    [str, str], Awaitable[tuple[bool, frozenset[str], frozenset[str]] | None]
]


#: Tenant to its registered chat clients by client id; ``None`` when unread.
RegistryLookup = Callable[[str], Awaitable[Mapping[str, BuilderRegistration] | None]]


class OAuthServer:
    """Protocol logic; HTTP framing lives in :mod:`papaia_studio_gateway.oauth_routes`."""

    def __init__(
        self,
        store: OAuthStore,
        settings: OAuthSettings,
        clients: Mapping[str, OAuthClient],
        *,
        principal_lookup: PrincipalLookup | None = None,
        on_deprovisioned: Callable[[Grant], None] | None = None,
        platform_tokens: PlatformBuilderTokens | None = None,
        builder_clients: Callable[[str], Awaitable[BuilderClients]] | None = None,
        registry: RegistryLookup | None = None,
    ) -> None:
        self._store = store
        self._settings = settings
        self._clients = dict(clients)
        self._lookup = principal_lookup
        self._on_deprovisioned = on_deprovisioned
        self._platform = platform_tokens
        self._builder_clients = builder_clients
        #: Without a source nobody can register a program: only the built-in one exists.
        self._registry = registry
        #: Grant id of a platform token to the API token issued for it.
        self._issued: OrderedDict[str, tuple[dict[str, Any], datetime]] = OrderedDict()

    @property
    def settings(self) -> OAuthSettings:
        """Lifetimes and URLs."""
        return self._settings

    @property
    def store(self) -> OAuthStore:
        """Backing store."""
        return self._store

    def client(self, client_id: str | None) -> OAuthClient | None:
        """Client of the platform itself by id (registered chat clients: :meth:`client_for`)."""
        return self._clients.get(client_id or "")

    def _chat_client(
        self, client_id: str, registration: BuilderRegistration | None
    ) -> OAuthClient | None:
        """The public client a chat client signs in as: the built-in one under its own id.

        Without a registration it may do nothing (:meth:`client_access` refuses it), so
        name and ceiling fall back to the id and ``public``.
        """
        builtin = self._clients.get(BUILTIN_BUILDER_CLIENT)
        if builtin is None or client_id in RESERVED_BUILDER_CLIENTS:
            return None
        if registration is None:
            if client_id == BUILTIN_BUILDER_CLIENT:
                return builtin
            return replace(builtin, client_id=client_id, name=client_id, ceiling=DataClass.PUBLIC)
        return replace(
            builtin,
            client_id=client_id,
            name=registration.name,
            ceiling=min(builtin.ceiling, parse_data_class(registration.class_ceiling)),
        )

    async def client_for(self, tenant: str, client_id: str) -> OAuthClient | None:
        """The client as ``tenant`` knows it, with the name and ceiling of its registration."""
        if client_id != BUILTIN_BUILDER_CLIENT and client_id in self._clients:
            return self._clients[client_id]
        return self._chat_client(client_id, await self._registration(tenant, client_id))

    def metadata(self) -> dict[str, Any]:
        """RFC 8414 authorization server metadata (all endpoints on the issuer's origin)."""
        base = self._settings.issuer.rstrip("/")
        return {
            "issuer": base,
            "device_authorization_endpoint": f"{base}/gw/v1/oauth/device_authorization",
            "token_endpoint": f"{base}/gw/v1/oauth/token",
            "introspection_endpoint": f"{base}/gw/v1/oauth/introspect",
            "revocation_endpoint": f"{base}/gw/v1/oauth/revoke",
            "grant_types_supported": [DEVICE_GRANT, "refresh_token", TOKEN_EXCHANGE_GRANT],
            "response_types_supported": [],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_basic"],
            "introspection_endpoint_auth_methods_supported": ["client_secret_basic"],
            "revocation_endpoint_auth_methods_supported": ["none", "client_secret_basic"],
            "scopes_supported": [],
        }

    # ------------------------------------------------------- builder clients
    async def builder_clients(self, tenant: str) -> BuilderClients:
        """The tenant's switch for builder clients; unread without a policy source."""
        if self._builder_clients is None:
            return BuilderClients.UNKNOWN
        return await self._builder_clients(tenant)

    async def _registered(self, tenant: str) -> Mapping[str, BuilderRegistration] | None:
        """The tenant's registrations; ``None`` when they cannot be read."""
        return {} if self._registry is None else await self._registry(tenant)

    async def _registration(self, tenant: str, client_id: str) -> BuilderRegistration | None:
        return (await self._registered(tenant) or {}).get(client_id)

    async def client_access(self, tenant: str, client_id: str) -> BuilderClients:
        """Whether ``tenant`` lets this one program build: its switch first, then the registration.

        The built-in client needs no registration; a registration of its name can
        switch it off. Any other program without one is refused. The workplace is
        governed by the platform's pairing and the tenant's switch alone.
        """
        state = await self.builder_clients(tenant)
        if state is not BuilderClients.ON or client_id == WORKPLACE_CLIENT_ID:
            return state
        registered = await self._registered(tenant)
        if registered is None:
            return BuilderClients.UNKNOWN
        found = registered.get(client_id)
        if found is None:
            enabled = client_id == BUILTIN_BUILDER_CLIENT
        else:
            enabled = found.enabled and client_id not in RESERVED_BUILDER_CLIENTS
        return BuilderClients.ON if enabled else BuilderClients.CLIENT_OFF

    async def _require_access(self, grant: Grant) -> None:
        """Refuse a builder client that is switched off, alone or with all others, or unread."""
        if grant.channel is not Channel.BUILDER:
            return
        state = await self.client_access(grant.tenant, grant.client_id)
        if state is BuilderClients.ON:
            return
        text = message(state.message_key, grant.identity.locale)
        event = "builder_clients_refused"
        if state is BuilderClients.UNKNOWN:
            raise OAuthError("temporarily_unavailable", text, 503, event=event, grant=grant)
        raise OAuthError("access_denied", text, event=event, grant=grant)

    async def in_force(self, grant: Grant) -> Grant:
        """``grant`` with the ceiling in force now: never above grant or registration.

        For use only, never to be stored: the grant keeps what the person confirmed.
        """
        if grant.channel is not Channel.BUILDER or grant.client_id == WORKPLACE_CLIENT_ID:
            return grant
        client = await self.client_for(grant.tenant, grant.client_id)
        ceiling = DataClass.PUBLIC if client is None else client.ceiling
        return replace(grant, ceiling=min(grant.ceiling, ceiling, MAX_BUILDER_CEILING))

    # ---------------------------------------------------------------- device
    def _audience_for(self, client: OAuthClient, resource: str | None) -> str:
        if resource is None or resource == "":
            return client.audience
        if resource not in client.resources:
            raise OAuthError("invalid_target", "The requested resource is not allowed.")
        return resource

    async def device_authorization(
        self, *, client_id: str | None, resource: str | None, scope: str | None, now: datetime
    ) -> dict[str, Any]:
        """RFC 8628 section 3.1: issue a device code and a user code."""
        client = self.client(client_id)
        if client is None and client_id:
            registered = await self._registered(self._settings.default_tenant)
            if registered is None:
                raise OAuthError("temporarily_unavailable", "Please try again.", 503)
            found = registered.get(client_id)
            client = self._chat_client(client_id, found) if found is not None else None
        if client is None or client.channel is Channel.SHELL or client.confidential:
            raise OAuthError("invalid_client", "Unknown client.", 401)
        audience = self._audience_for(client, resource)
        device_code = secrets.token_urlsafe(32)
        for _ in range(8):
            user_code = "".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(USER_CODE_LENGTH))
            if await self._store.device_by_user_code(user_code) is None:
                break
        else:  # pragma: no cover - 19^8 codes, collisions are astronomically rare
            raise OAuthError("temporarily_unavailable", "Please try again.", 503)
        ttl = self._settings.device_code_ttl
        await self._store.put_device(
            DeviceRequest(
                device_hash=token_digest(device_code),
                user_code=user_code,
                client_id=client.client_id,
                audience=audience,
                scope=(scope or "")[:256],
                status="pending",
                created_at=now,
                expires_at=now + timedelta(seconds=ttl),
                interval=self._settings.poll_interval,
            )
        )
        uri = self._settings.issuer.rstrip("/") + self._settings.verification_path
        return {
            "device_code": device_code,
            "user_code": format_user_code(user_code),
            "verification_uri": uri,
            "verification_uri_complete": f"{uri}?user_code={format_user_code(user_code)}",
            "expires_in": ttl,
            "interval": self._settings.poll_interval,
        }

    async def pending(self, user_code: str, now: datetime) -> DeviceRequest | None:
        """A device request that may still be confirmed."""
        code = normalize_user_code(user_code)
        if code is None:
            return None
        request = await self._store.device_by_user_code(code)
        if request is None or request.status != "pending" or request.expires_at <= now:
            return None
        return request

    async def decide(
        self, request: DeviceRequest, *, identity: Identity | None, approve: bool, now: datetime
    ) -> None:
        """Record the person's decision for a pending request."""
        status = "approved" if approve else "denied"
        decided = await self._store.transition_device(
            replace(
                request,
                status=status,
                identity=identity if approve else None,
                approved_at=now if approve else None,
            ),
            expected="pending",
        )
        if not decided:
            raise OAuthError("invalid_grant", "The request was already decided.")

    async def _issue(
        self, grant: Grant, client_id: str, audience: str, now: datetime, *, refresh: bool
    ) -> dict[str, Any]:
        access = "tya_" + secrets.token_urlsafe(32)
        ttl = min(
            self._settings.access_token_ttl, max(1, int((grant.expires_at - now).total_seconds()))
        )
        await self._store.put_token(
            TokenRecord(
                token_digest(access),
                grant.id,
                "access",
                audience,
                client_id,
                now,
                now + timedelta(seconds=ttl),
            )
        )
        body: dict[str, Any] = {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": ttl,
            "ty_channel": grant.channel.value,
            "ty_class_ceiling": grant.ceiling.value,
        }
        if refresh:
            token = "tyr_" + secrets.token_urlsafe(32)
            refresh_ttl = min(
                self._settings.refresh_token_ttl,
                max(1, int((grant.expires_at - now).total_seconds())),
            )
            await self._store.put_token(
                TokenRecord(
                    token_digest(token),
                    grant.id,
                    "refresh",
                    audience,
                    client_id,
                    now,
                    now + timedelta(seconds=refresh_ttl),
                )
            )
            body["refresh_token"] = token
        return body

    async def token_device(
        self, *, client_id: str | None, device_code: str | None, now: datetime
    ) -> dict[str, Any]:
        """RFC 8628 section 3.4/3.5: poll for the token."""
        static = self.client(client_id)
        if static is not None and (static.confidential or static.channel is Channel.SHELL):
            raise OAuthError("invalid_client", "Unknown client.", 401)
        request = None
        if device_code and len(device_code) <= 256:  # noqa: PLR2004
            request = await self._store.device_by_hash(token_digest(device_code))
        if request is None or request.client_id != client_id:
            if static is None:
                # Not registered, or not the program that started this sign-in.
                raise OAuthError("invalid_client", "Unknown client.", 401)
            raise OAuthError("invalid_grant", "Unknown device code.")
        if request.expires_at <= now:
            raise OAuthError("expired_token", "The code has expired.")
        if request.status == "denied":
            raise OAuthError("access_denied", "The sign-in was declined.")
        if request.status == "consumed":
            raise OAuthError("invalid_grant", "The code was already used.")
        if request.status == "pending":
            too_fast = (
                request.last_poll is not None
                and (now - request.last_poll).total_seconds() < request.interval
            )
            interval = request.interval + 5 if too_fast else request.interval
            # Conditional: a poll must never overwrite a decision made meanwhile.
            await self._store.transition_device(
                replace(request, last_poll=now, interval=interval), expected="pending"
            )
            raise OAuthError("slow_down" if too_fast else "authorization_pending")
        identity = request.identity
        if identity is None:  # pragma: no cover - approved requests always carry one
            raise OAuthError("invalid_grant", "The sign-in is incomplete.")
        client = await self.client_for(identity.tenant, request.client_id)
        if client is None:  # pragma: no cover - the start refuses such ids
            raise OAuthError("invalid_client", "Unknown client.", 401)
        grant = Grant(
            id=uuid.uuid4().hex,
            tenant=identity.tenant,
            sub=identity.sub,
            client_id=client.client_id,
            channel=client.channel,
            ceiling=min(client.ceiling, MAX_BUILDER_CEILING),
            identity=identity,
            created_at=now,
            expires_at=now + timedelta(seconds=self._settings.grant_max_age),
            identity_refreshed_at=now,
        )
        await self._require_access(grant)
        consumed = await self._store.transition_device(
            replace(request, status="consumed", identity=None), expected="approved"
        )
        if not consumed:
            # Another poll consumed the approval first: one confirmation, one grant.
            raise OAuthError("invalid_grant", "The code was already used.")
        await self._store.put_grant(grant)
        return await self._issue(grant, client.client_id, request.audience, now, refresh=True)

    async def token_refresh(
        self, *, client_id: str | None, refresh_token: str | None, now: datetime
    ) -> dict[str, Any]:
        """Rotate a refresh token; reuse of a rotated token revokes the grant."""
        static = self.client(client_id)
        if static is not None and static.confidential:
            raise OAuthError("invalid_client", "Unknown client.", 401)
        record = None
        if refresh_token and len(refresh_token) <= 256:  # noqa: PLR2004
            digest = token_digest(refresh_token)
            record = await self._store.token(digest)
        if record is None or record.kind != "refresh" or record.client_id != client_id:
            if static is None:
                raise OAuthError("invalid_client", "Unknown client.", 401)
            raise OAuthError("invalid_grant", "Unknown refresh token.")
        grant = await self._store.grant(record.grant_id)
        if grant is not None and grant.active(now):
            grant = await self.refresh_grant(grant, now)
        if grant is None or not grant.active(now) or record.expires_at <= now:
            raise OAuthError("invalid_grant", "The sign-in has expired.")
        if record.used_at is None:
            # Before the rotation: the refresh token stays usable. A reused one goes
            # on to the check below, which ends the grant whatever the switch says.
            await self._require_access(grant)
        if not await self._store.use_token(digest, now):
            revoked = replace(grant, revoked_at=now)
            await self._store.put_grant(revoked)
            raise OAuthError(
                "invalid_grant", "The sign-in was revoked.", event="oauth_refresh_reuse"
            )
        grant = await self.in_force(grant)
        return await self._issue(grant, record.client_id, record.audience, now, refresh=True)

    async def token_exchange(
        self,
        *,
        client: OAuthClient | None,
        subject_token: str | None,
        subject_token_type: str | None,
        audience: str | None,
        now: datetime,
    ) -> dict[str, Any]:
        """RFC 8693 for the builder MCP server: builder token -> control-plane API token."""
        if client is None or not client.confidential:
            raise OAuthError("invalid_client", "Client authentication failed.", 401)
        if subject_token_type != ACCESS_TOKEN_TYPE or not subject_token:
            raise OAuthError("invalid_request", "Unsupported subject token.")
        if audience != self._settings.api_audience:
            raise OAuthError("invalid_target", "The requested audience is not allowed.")
        if self._is_platform_token(client, subject_token):
            return await self._exchange_platform(client, subject_token, now)
        found = await self.introspect(subject_token, now)
        if (
            found is None
            or found.token.audience != self._settings.builder_resource
            or found.grant.channel is not Channel.BUILDER
        ):
            raise OAuthError("invalid_grant", "The subject token is not valid here.")
        await self._require_access(found.grant)
        body = await self._issue(found.grant, found.grant.client_id, audience, now, refresh=False)
        body["issued_token_type"] = ACCESS_TOKEN_TYPE
        return body

    # -------------------------------------------------------------- platform
    def _is_platform_token(self, client: OAuthClient, token: str) -> bool:
        """Whether ``client`` may present ``token`` as the platform's person token.

        Studio's own tokens are opaque and contain no dot, so the two kinds
        never overlap.
        """
        return (
            self._platform is not None
            and client.confidential
            and client.client_id == BUILDER_AUDIENCE
            and looks_like_jwt(token)
        )

    async def _platform_grant(self, token: str, now: datetime) -> Grant:
        """The internal grant ``token`` stands for (not stored yet unless used before).

        Raises :class:`PlatformTokenError`. A person the directory knows as
        inactive is refused; one it does not know yet is new, not inactive. An
        unreachable directory does not refuse: the token lives five minutes at
        most, and every tool reads through the control plane anyway.
        """
        assert self._platform is not None  # noqa: S101 - checked by _is_platform_token
        person = await self._platform.verify(token)
        stored = await self._store.grant(person.grant_id)
        grant = stored or Grant(
            id=person.grant_id,
            tenant=person.identity.tenant,
            sub=person.identity.sub,
            client_id=WORKPLACE_CLIENT_ID,
            channel=Channel.BUILDER,
            ceiling=MAX_BUILDER_CEILING,
            identity=person.identity,
            created_at=person.issued_at,
            expires_at=person.expires_at,
            identity_refreshed_at=now,
        )
        if grant.revoked_at is not None:
            raise PlatformTokenError("revoked")
        if now >= grant.expires_at:
            raise PlatformTokenError("expired")
        if self._lookup is not None:
            try:
                state = await self._lookup(grant.tenant, grant.sub)
            except Exception:  # noqa: BLE001 - see above: unreachable is not inactive
                state = None
            if state is not None and not state[0]:
                raise PlatformTokenError("inactive", 403)
            if stored is None:
                # The workplace's token may name no groups: shared apps need them.
                known = state[1] if state is not None else frozenset()
                grant = replace(grant, identity=self._platform.complete(grant.identity, known))
        return grant

    async def _exchange_platform(
        self, client: OAuthClient, token: str, now: datetime
    ) -> dict[str, Any]:
        """The usual short API token for a platform token; asking again returns the same one."""
        try:
            grant = await self._platform_grant(token, now)
        except PlatformTokenError as exc:
            if exc.status == 503:  # noqa: PLR2004
                raise OAuthError("temporarily_unavailable", "Please try again.", 503) from exc
            raise OAuthError(
                "invalid_grant",
                "The subject token is not valid here.",
                event="builder_platform_token_refused",
            ) from exc
        for key in [k for k, (_, until) in self._issued.items() if until <= now]:
            del self._issued[key]
        held = self._issued.get(grant.id)
        if held is not None:
            body, until = held
            if await self._store.token(token_digest(str(body["access_token"]))) is not None:
                return {**body, "expires_in": max(1, int((until - now).total_seconds()))}
        await self._store.put_grant(grant)
        audience = self._settings.api_audience
        body = await self._issue(grant, client.client_id, audience, now, refresh=False)
        body["issued_token_type"] = ACCESS_TOKEN_TYPE
        self._issued[grant.id] = (body, now + timedelta(seconds=int(body["expires_in"])))
        while len(self._issued) > _ISSUED_MAX:
            self._issued.popitem(last=False)
        return dict(body)

    async def introspect_for(
        self, client: OAuthClient, token: str, now: datetime
    ) -> Introspection | None:
        """What the resource server ``client`` learns about ``token``.

        Only tokens issued for ``client`` itself, and for the builder server
        the platform's person token, answered as a token for the server's
        resource URL. Raises :class:`PlatformTokenError` for a refused platform
        token, so that the caller can record why.
        """
        if self._is_platform_token(client, token):
            grant = await self._platform_grant(token, now)
            record = TokenRecord(
                digest=token_digest(token),
                grant_id=grant.id,
                kind="access",
                audience=self._settings.builder_resource,
                client_id=grant.client_id,
                issued_at=grant.created_at,
                expires_at=grant.expires_at,
            )
            return Introspection(record, grant)
        found = await self.introspect(token, now)
        if found is not None and found.token.audience != client.audience:
            # A resource server learns only about tokens issued for itself.
            return None
        return found

    async def introspect(self, token: str, now: datetime) -> Introspection | None:
        """Active access token of Studio and its grant, or ``None`` (never a platform token).

        The grant carries the ceiling in force now, so whoever reads it (the API proxy,
        the exchange, the builder server) works with a lowered one at once.
        """
        if not token or len(token) > 256:  # noqa: PLR2004
            return None
        record = await self._store.token(token_digest(token))
        if record is None or record.kind != "access" or record.expires_at <= now:
            return None
        grant = await self._store.grant(record.grant_id)
        if grant is None or not grant.active(now):
            return None
        grant = await self.refresh_grant(grant, now)
        if grant is None:
            return None
        return Introspection(record, await self.in_force(grant))

    async def refresh_grant(self, grant: Grant, now: datetime) -> Grant | None:
        """Bring the grant's identity snapshot up to date (M6).

        Returns the grant to use, or ``None`` when the person was deactivated
        or deleted (the grant is revoked). Groups and roles are replaced; the
        rest of the snapshot (qualification, attributes) stays as confirmed.
        """
        due = grant.identity_refreshed_at is None or (
            now - grant.identity_refreshed_at
        ) >= timedelta(seconds=self._settings.grant_refresh_seconds)
        if not due or self._lookup is None:
            return grant
        try:
            state = await self._lookup(grant.tenant, grant.sub)
        except Exception:  # noqa: BLE001 - keep the snapshot when the directory is unreachable
            return grant
        if state is None and grant.client_id == WORKPLACE_CLIENT_ID:
            # New to Studio, not deactivated: the platform vouched minutes ago.
            return grant
        if state is None or not state[0]:
            revoked = replace(grant, revoked_at=now)
            await self._store.put_grant(revoked)
            if self._on_deprovisioned is not None:
                self._on_deprovisioned(revoked)
            return None
        _, groups, roles = state
        refreshed = replace(
            grant,
            identity=replace(grant.identity, groups=groups, roles=roles),
            identity_refreshed_at=now,
        )
        await self._store.put_grant(refreshed)
        return refreshed

    async def introspection_body(self, found: Introspection | None) -> dict[str, Any]:
        """RFC 7662 response.

        With builder clients, or this one, switched off a token stays active and says so, so
        that the builder server can answer each tool with the reason instead of
        sending the person into a new sign-in.
        """
        if found is None:
            return {"active": False}
        grant, token = found.grant, found.token
        return {
            "active": True,
            "iss": self._settings.issuer.rstrip("/"),
            "sub": grant.sub,
            "aud": token.audience,
            "client_id": grant.client_id,
            "token_type": "Bearer",
            "exp": int(token.expires_at.timestamp()),
            "iat": int(token.issued_at.timestamp()),
            "scope": "",
            **({"locale": grant.identity.locale} if grant.identity.locale else {}),
            "ty_tenant": grant.tenant,
            "ty_channel": grant.channel.value,
            "ty_class_ceiling": grant.ceiling.value,
            "ty_builder_clients": (await self.client_access(grant.tenant, grant.client_id)).value,
        }

    async def revoke_token(self, token: str, now: datetime) -> Grant | None:
        """RFC 7009: revoking any token of a grant ends the whole grant."""
        record = await self._store.token(token_digest(token)) if token else None
        if record is None:
            return None
        grant = await self._store.grant(record.grant_id)
        if grant is None or grant.revoked_at is not None:
            return None
        revoked = replace(grant, revoked_at=now)
        await self._store.put_grant(revoked)
        return revoked

    async def revoke_grant(self, tenant: str, sub: str, grant_id: str, now: datetime) -> bool:
        """A person ends one of their own grants (shell)."""
        grant = await self._store.grant(grant_id)
        if (
            grant is None
            or grant.tenant != tenant
            or grant.sub != sub
            or grant.client_id == WORKPLACE_CLIENT_ID
        ):
            return False
        if grant.revoked_at is None:
            await self._store.put_grant(replace(grant, revoked_at=now))
        return True
