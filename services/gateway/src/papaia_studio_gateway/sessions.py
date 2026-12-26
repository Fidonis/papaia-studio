"""Server-side sessions (spec section 4, BFF pattern).

The browser holds only an opaque session id in ``__Host-ty_session``; the
session row holds the mapped identity, the IdP tokens (AES-GCM sealed, see
:mod:`papaia_studio_gateway.crypto`), a CSRF token digest and the *data context*.

Design choices:

* **Ids are stored as SHA-256 digests.** A leaked table or backup contains no
  usable cookie.
* **Absolute and idle expiry.** ``expires_at`` caps the session lifetime
  (``PAPAIA_STUDIO_SESSION_TTL``); ``last_seen`` plus the idle timeout ends
  abandoned sessions earlier. ``last_seen`` is written at most once a minute
  to keep the hot path free of writes.
* **Data context per app release.** The highest data class the gateway served
  to an app in this session (spec section 9, "routes by the highest class
  present in the request context"). It lives in the session row, not in
  process memory, so that every gateway replica routes LLM calls the same way.
  It only ever grows within a session.

* **Revocation handles** (M6, S9). ``idp_sid`` is the IdP session id from the
  ID token, so a back-channel logout for one IdP session ends exactly the
  sessions it created; ``kind`` and ``kiosk`` mark sessions on a registered
  shared terminal, whose shorter idle time is enforced here on the server and
  which a device revocation ends as a whole.

:class:`PostgresSessionStore` keeps rows in the ``gateway`` schema;
:class:`MemorySessionStore` exists for tests and single-process development.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_gateway.claims import Identity
from papaia_studio_gateway.crypto import SealedBox
from papaia_studio_gateway.oidc import TokenResponse

__all__ = [
    "KioskInfo",
    "MemorySessionStore",
    "PostgresSessionStore",
    "Session",
    "SessionStore",
    "TOKENS_PURPOSE",
]

TOKENS_PURPOSE = "idp-tokens"
_TOUCH_INTERVAL = timedelta(seconds=60)
#: Kiosk idle times are 30 s to 10 min, so ``last_seen`` must be fresher.
_KIOSK_TOUCH_INTERVAL = timedelta(seconds=5)
SessionKind = Literal["personal", "kiosk"]


@dataclass(frozen=True, slots=True)
class KioskInfo:
    """The device configuration a kiosk session was created under (S9).

    Kept with the session so that the restrictions stay those of sign-in even
    when the control plane is briefly unreachable; a changed or revoked device
    ends its sessions through the revocation feed.
    """

    device_id: str
    device_name: str
    idle_seconds: int
    max_session_minutes: int
    allow_export: bool = False
    allowed_app_ids: frozenset[str] = frozenset()

    def to_json(self) -> dict[str, Any]:
        """Serialisable form (stored next to the identity)."""
        return {
            "device_id": self.device_id,
            "device_name": self.device_name,
            "idle_seconds": self.idle_seconds,
            "max_session_minutes": self.max_session_minutes,
            "allow_export": self.allow_export,
            "allowed_app_ids": sorted(self.allowed_app_ids),
        }

    @classmethod
    def from_json(cls, data: Any) -> KioskInfo | None:
        """Inverse of :meth:`to_json`; ``None`` for anything malformed."""
        if not isinstance(data, dict):
            return None
        try:
            return cls(
                device_id=str(data["device_id"]),
                device_name=str(data["device_name"]),
                idle_seconds=int(data["idle_seconds"]),
                max_session_minutes=int(data["max_session_minutes"]),
                allow_export=bool(data.get("allow_export", False)),
                allowed_app_ids=frozenset(str(a) for a in data.get("allowed_app_ids", ())),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(frozen=True, slots=True)
class Session:
    """One server-side session."""

    id_hash: bytes
    identity: Identity
    sealed_tokens: bytes
    csrf_hash: bytes
    created_at: datetime
    last_seen: datetime
    expires_at: datetime
    data_context: dict[str, str] = field(default_factory=dict)
    #: When the person last authenticated at the IdP (``auth_time`` of the ID
    #: token, or the login time). Publishing and approving need a recent one
    #: (step-up, ADR-0021).
    auth_time: datetime | None = None
    #: IdP session id (``sid`` of the ID token) for back-channel logout (M6).
    idp_sid: str | None = None
    kind: SessionKind = "personal"
    kiosk: KioskInfo | None = None

    @property
    def is_kiosk(self) -> bool:
        """Whether this session runs on a registered shared terminal."""
        return self.kind == "kiosk"

    def tokens(self, box: SealedBox) -> TokenResponse:
        """Decrypt the stored IdP tokens."""
        raw = box.open(self.sealed_tokens, purpose=TOKENS_PURPOSE)
        return TokenResponse.from_json(json.loads(raw))

    def idle_timeout(self, default: timedelta) -> timedelta:
        """The idle limit: the device's for kiosk sessions, never longer than ``default``."""
        if self.kiosk is not None:
            return min(default, timedelta(seconds=self.kiosk.idle_seconds))
        return default

    def is_valid(self, now: datetime, idle_timeout: timedelta) -> bool:
        """Not expired and not idle for longer than the applicable idle timeout."""
        return now < self.expires_at and now - self.last_seen < self.idle_timeout(idle_timeout)

    def touch_due(self, now: datetime) -> bool:
        """Whether ``last_seen`` should be written now."""
        interval = _KIOSK_TOUCH_INTERVAL if self.is_kiosk else _TOUCH_INTERVAL
        return now - self.last_seen >= interval

    def context_class(self, release_key: str) -> DataClass | None:
        """Highest data class served to one app release in this session."""
        value = self.data_context.get(release_key)
        return None if value is None else parse_data_class(value)


def seal_tokens(box: SealedBox, tokens: TokenResponse) -> bytes:
    """Seal IdP tokens for storage."""
    return box.seal(json.dumps(tokens.to_json()).encode("utf-8"), purpose=TOKENS_PURPOSE)


class SessionStore(Protocol):
    """Persistence of sessions."""

    async def create(self, session: Session) -> None:
        """Insert a new session."""
        ...

    async def get(self, id_hash: bytes) -> Session | None:
        """Load a session by id digest."""
        ...

    async def touch(self, session: Session, now: datetime) -> Session:
        """Update ``last_seen`` if due; returns the current view."""
        ...

    async def update_tokens(self, id_hash: bytes, sealed: bytes) -> None:
        """Replace the sealed IdP tokens (after a refresh)."""
        ...

    async def update_identity(self, id_hash: bytes, identity: Identity, sealed: bytes) -> None:
        """Replace identity and sealed tokens after a refresh (groups and roles may change)."""
        ...

    async def raise_context(self, id_hash: bytes, release_key: str, data_class: DataClass) -> None:
        """Raise the data context of one release to at least ``data_class``."""
        ...

    async def delete(self, id_hash: bytes) -> None:
        """End a session."""
        ...

    async def purge_expired(self, now: datetime) -> int:
        """Remove expired sessions; returns the number removed."""
        ...

    async def delete_by_sid(self, tenant: str, idp_sid: str) -> list[bytes]:
        """End the sessions of one IdP session; returns their id digests."""
        ...

    async def delete_subject(self, tenant: str, sub: str) -> list[bytes]:
        """End every session of a person; returns their id digests."""
        ...

    async def address_of(self, tenant: str, sub: str, now: datetime) -> str | None:
        """Mail address the IdP verified, from the person's newest running session."""
        ...

    async def delete_by_device(self, tenant: str, device_id: str) -> list[bytes]:
        """End every session on one kiosk device; returns their id digests."""
        ...


class MemorySessionStore:
    """Process-local session storage for tests and development."""

    def __init__(self) -> None:
        self._rows: dict[bytes, Session] = {}

    async def create(self, session: Session) -> None:
        """Insert a session."""
        self._rows[session.id_hash] = session

    async def get(self, id_hash: bytes) -> Session | None:
        """Load a session."""
        return self._rows.get(id_hash)

    async def touch(self, session: Session, now: datetime) -> Session:
        """Update ``last_seen`` if due."""
        if not session.touch_due(now):
            return session
        updated = replace(session, last_seen=now)
        if session.id_hash in self._rows:
            self._rows[session.id_hash] = replace(self._rows[session.id_hash], last_seen=now)
        return updated

    async def update_tokens(self, id_hash: bytes, sealed: bytes) -> None:
        """Replace sealed tokens."""
        if id_hash in self._rows:
            self._rows[id_hash] = replace(self._rows[id_hash], sealed_tokens=sealed)

    async def update_identity(self, id_hash: bytes, identity: Identity, sealed: bytes) -> None:
        """Replace identity and sealed tokens."""
        if id_hash in self._rows:
            self._rows[id_hash] = replace(
                self._rows[id_hash], identity=identity, sealed_tokens=sealed
            )

    async def raise_context(self, id_hash: bytes, release_key: str, data_class: DataClass) -> None:
        """Raise the data context monotonically."""
        row = self._rows.get(id_hash)
        if row is None:
            return
        current = row.context_class(release_key)
        if current is None or data_class > current:
            context = {**row.data_context, release_key: data_class.value}
            self._rows[id_hash] = replace(row, data_context=context)

    async def delete(self, id_hash: bytes) -> None:
        """End a session."""
        self._rows.pop(id_hash, None)

    async def purge_expired(self, now: datetime) -> int:
        """Remove expired sessions."""
        expired = [k for k, v in self._rows.items() if v.expires_at <= now]
        for key in expired:
            del self._rows[key]
        return len(expired)

    def _delete_where(self, keep: Any) -> list[bytes]:
        gone = [k for k, v in self._rows.items() if not keep(v)]
        for key in gone:
            del self._rows[key]
        return gone

    async def delete_by_sid(self, tenant: str, idp_sid: str) -> list[bytes]:
        """End the sessions of one IdP session."""
        return self._delete_where(
            lambda v: not (v.identity.tenant == tenant and v.idp_sid == idp_sid)
        )

    async def delete_subject(self, tenant: str, sub: str) -> list[bytes]:
        """End every session of a person."""
        return self._delete_where(
            lambda v: not (v.identity.tenant == tenant and v.identity.sub == sub)
        )

    async def address_of(self, tenant: str, sub: str, now: datetime) -> str | None:
        """Address in the newest running session of a person (never one of a kiosk)."""
        found = [
            v
            for v in self._rows.values()
            if v.identity.tenant == tenant
            and v.identity.sub == sub
            and v.identity.email
            and not v.is_kiosk
            and v.expires_at > now
        ]
        return max(found, key=lambda v: v.created_at).identity.email if found else None

    async def delete_by_device(self, tenant: str, device_id: str) -> list[bytes]:
        """End every session on one kiosk device."""
        return self._delete_where(
            lambda v: (
                not (
                    v.identity.tenant == tenant
                    and v.kiosk is not None
                    and v.kiosk.device_id == device_id
                )
            )
        )


class PostgresSessionStore:
    """Sessions in ``gateway.sessions`` (see :mod:`papaia_studio_gateway.db`)."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def create(self, session: Session) -> None:
        """Insert a session and refresh the principal cache row."""
        identity = session.identity
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO gateway.sessions
                    (id_hash, tenant_id, sub, csrf_hash, identity, tokens, data_context,
                     created_at, last_seen, expires_at, auth_time, idp_sid, kind,
                     kiosk_device_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    session.id_hash,
                    identity.tenant,
                    identity.sub,
                    session.csrf_hash,
                    Jsonb(_identity_doc(session)),
                    session.sealed_tokens,
                    Jsonb(session.data_context),
                    session.created_at,
                    session.last_seen,
                    session.expires_at,
                    session.auth_time,
                    session.idp_sid,
                    session.kind,
                    None if session.kiosk is None else session.kiosk.device_id,
                ),
            )
            await conn.execute(
                """
                INSERT INTO gateway.principals (tenant_id, sub, display_name, groups, last_seen)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, sub) DO UPDATE
                SET display_name = EXCLUDED.display_name, groups = EXCLUDED.groups,
                    last_seen = EXCLUDED.last_seen
                """,
                (
                    identity.tenant,
                    identity.sub,
                    identity.display_name,
                    Jsonb(sorted(identity.groups)),
                    session.created_at,
                ),
            )

    async def get(self, id_hash: bytes) -> Session | None:
        """Load a session by id digest."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT identity, tokens, csrf_hash, created_at, last_seen, expires_at,
                       data_context, auth_time, idp_sid, kind
                FROM gateway.sessions WHERE id_hash = %s
                """,
                (id_hash,),
            )
            row = await result.fetchone()
        if row is None:
            return None
        identity, tokens, csrf_hash, created, last_seen, expires, context, auth_time = row[:8]
        sid, kind = row[8], row[9]
        return Session(
            id_hash=id_hash,
            identity=Identity.from_json(identity),
            sealed_tokens=bytes(tokens),
            csrf_hash=bytes(csrf_hash),
            created_at=created,
            last_seen=last_seen,
            expires_at=expires,
            data_context={str(k): str(v) for k, v in dict(context).items()},
            auth_time=auth_time,
            idp_sid=sid,
            kind="kiosk" if kind == "kiosk" else "personal",
            kiosk=KioskInfo.from_json(dict(identity).get("kiosk")),
        )

    async def touch(self, session: Session, now: datetime) -> Session:
        """Update ``last_seen`` at most once per minute (every 5 s on a kiosk)."""
        if not session.touch_due(now):
            return session
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE gateway.sessions SET last_seen = %s WHERE id_hash = %s",
                (now, session.id_hash),
            )
        return replace(session, last_seen=now)

    async def update_tokens(self, id_hash: bytes, sealed: bytes) -> None:
        """Replace the sealed tokens."""
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE gateway.sessions SET tokens = %s WHERE id_hash = %s", (sealed, id_hash)
            )

    async def update_identity(self, id_hash: bytes, identity: Identity, sealed: bytes) -> None:
        """Replace identity and sealed tokens (the principal cache follows).

        The kiosk configuration stored next to the identity is kept.
        """
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                """
                UPDATE gateway.sessions
                SET identity = %s || CASE WHEN identity ? 'kiosk'
                                     THEN jsonb_build_object('kiosk', identity -> 'kiosk')
                                     ELSE '{}'::jsonb END,
                    tokens = %s
                WHERE id_hash = %s
                """,
                (Jsonb(identity.to_json()), sealed, id_hash),
            )
            await conn.execute(
                """
                UPDATE gateway.principals SET display_name = %s, groups = %s
                WHERE tenant_id = %s AND sub = %s
                """,
                (
                    identity.display_name,
                    Jsonb(sorted(identity.groups)),
                    identity.tenant,
                    identity.sub,
                ),
            )

    async def raise_context(self, id_hash: bytes, release_key: str, data_class: DataClass) -> None:
        """Raise the data context monotonically (row lock prevents lost updates)."""
        async with self._pool.connection() as conn, conn.transaction():
            result = await conn.execute(
                "SELECT data_context FROM gateway.sessions WHERE id_hash = %s FOR UPDATE",
                (id_hash,),
            )
            row = await result.fetchone()
            if row is None:
                return
            context = {str(k): str(v) for k, v in dict(row[0]).items()}
            current = context.get(release_key)
            if current is not None and parse_data_class(current) >= data_class:
                return
            context[release_key] = data_class.value
            await conn.execute(
                "UPDATE gateway.sessions SET data_context = %s WHERE id_hash = %s",
                (Jsonb(context), id_hash),
            )

    async def delete(self, id_hash: bytes) -> None:
        """End a session."""
        async with self._pool.connection() as conn:
            await conn.execute("DELETE FROM gateway.sessions WHERE id_hash = %s", (id_hash,))

    async def purge_expired(self, now: datetime) -> int:
        """Remove expired sessions."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.sessions WHERE expires_at <= %s", (now,)
            )
            return int(result.rowcount)

    async def _delete_returning(self, where: str, params: tuple[Any, ...]) -> list[bytes]:
        async with self._pool.connection() as conn:
            result = await conn.execute(
                f"DELETE FROM gateway.sessions WHERE {where} RETURNING id_hash",  # noqa: S608 - fixed clauses
                params,
            )
            rows = await result.fetchall()
        return [bytes(r[0]) for r in rows]

    async def delete_by_sid(self, tenant: str, idp_sid: str) -> list[bytes]:
        """End the sessions of one IdP session."""
        return await self._delete_returning("tenant_id = %s AND idp_sid = %s", (tenant, idp_sid))

    async def delete_subject(self, tenant: str, sub: str) -> list[bytes]:
        """End every session of a person."""
        return await self._delete_returning("tenant_id = %s AND sub = %s", (tenant, sub))

    async def address_of(self, tenant: str, sub: str, now: datetime) -> str | None:
        """Address in the newest running session of a person (never one of a kiosk)."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT identity ->> 'email' FROM gateway.sessions
                WHERE tenant_id = %s AND sub = %s AND expires_at > %s
                  AND kind IS DISTINCT FROM 'kiosk' AND identity ->> 'email' IS NOT NULL
                ORDER BY created_at DESC LIMIT 1
                """,
                (tenant, sub, now),
            )
            row = await result.fetchone()
        return None if row is None else str(row[0])

    async def delete_by_device(self, tenant: str, device_id: str) -> list[bytes]:
        """End every session on one kiosk device."""
        return await self._delete_returning(
            "tenant_id = %s AND kiosk_device_id = %s", (tenant, device_id)
        )


def _identity_doc(session: Session) -> dict[str, Any]:
    """The stored identity document: the identity plus, for kiosks, the device."""
    doc = session.identity.to_json()
    if session.kiosk is not None:
        doc["kiosk"] = session.kiosk.to_json()
    return doc
