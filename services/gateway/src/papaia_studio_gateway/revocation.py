"""Deprovisioning: back-channel logout and the subject revocation feed (M6, ADR-0036).

Release 0.1 let a command-line or builder grant outlive an IdP deactivation by
up to 12 hours, and a browser session until it went idle. Two paths now end
access promptly:

* **Back-channel logout** (OIDC Back-Channel Logout 1.0). The IdP posts a
  signed logout token to ``POST /gw/v1/auth/backchannel-logout``. With a
  ``sid`` the sessions created from that IdP session end; with only a ``sub``
  every session, grant and token of the person ends. The gateway then reports
  the logout to the control plane so the other replicas apply it through the
  feed.
* **Revocation feed.** The control plane records SCIM deactivations and
  deletions, group changes, administrator actions, reported logouts and
  kiosk device revocations as numbered entries. The kill-switch poller sees
  ``revocation_seq`` grow and :meth:`RevocationService.apply_feed` applies the
  new entries in the same cycle; the last applied number is persisted
  (``gateway.revocation_state``) so a restart neither replays nor skips.

Effects per kind: ``deactivated``/``deleted``/``logout_all`` end sessions,
revoke grants and drop cached exchanged tokens; ``logout_session`` ends the
sessions of one IdP session; ``groups_changed`` marks the person's grants
for an identity refresh and drops their cached release resolutions;
``kiosk_device_revoked`` ends every session on that device.

A logout token whose subject is the IdP ``sub`` while the gateway maps
another claim to the subject (Entra deployments use ``oid``) matches sessions
only by ``sid``; the operations guide says so.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from psycopg_pool import AsyncConnectionPool

from papaia_studio_gateway.audit import SecurityEvents
from papaia_studio_gateway.controlplane import ControlPlaneClient, RevocationItem
from papaia_studio_gateway.oauth import OAuthStore
from papaia_studio_gateway.oidc import OidcClient, OidcError
from papaia_studio_gateway.presence import SessionGlances
from papaia_studio_gateway.sessions import Session, SessionStore
from papaia_studio_gateway.state import PolicyState
from papaia_studio_gateway.token_exchange import TokenExchangeCache

__all__ = [
    "LOGOUT_JTI_TTL",
    "LogoutRejectedError",
    "MemoryRevocationStore",
    "PostgresRevocationStore",
    "RevocationService",
    "RevocationStore",
]

_LOG = logging.getLogger("papaia_studio.gateway.revocation")

#: How long a logout token's ``jti`` is remembered (its ``iat`` window is 5 minutes).
LOGOUT_JTI_TTL = timedelta(minutes=10)
_FEED_PAGE = 500
_MAX_PAGES_PER_CYCLE = 20


class LogoutRejectedError(Exception):
    """The logout token failed validation (answered 400 without detail)."""


class RevocationStore(Protocol):
    """Position in the revocation feed and seen logout-token ids."""

    async def last_seq(self) -> int | None:
        """Last applied feed sequence number (``None``: never applied)."""
        ...

    async def set_last_seq(self, seq: int) -> None:
        """Persist the last applied sequence number."""
        ...

    async def remember_jti(self, jti: str, expires_at: datetime) -> bool:
        """Record a logout token id; ``False`` when it was seen before (replay)."""
        ...

    async def purge(self, now: datetime) -> int:
        """Forget expired logout token ids."""
        ...


class MemoryRevocationStore:
    """Process-local store for tests and development."""

    def __init__(self) -> None:
        self.seq: int | None = None
        self.jtis: dict[str, datetime] = {}

    async def last_seq(self) -> int | None:
        """Last applied sequence number."""
        return self.seq

    async def set_last_seq(self, seq: int) -> None:
        """Persist the position."""
        self.seq = seq

    async def remember_jti(self, jti: str, expires_at: datetime) -> bool:
        """Record a token id once."""
        if jti in self.jtis:
            return False
        self.jtis[jti] = expires_at
        return True

    async def purge(self, now: datetime) -> int:
        """Forget expired ids."""
        gone = [k for k, v in self.jtis.items() if v <= now]
        for key in gone:
            del self.jtis[key]
        return len(gone)


class PostgresRevocationStore:
    """Tables ``gateway.revocation_state`` and ``gateway.logout_jti`` (migration 4)."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def last_seq(self) -> int | None:
        """Last applied sequence number."""
        async with self._pool.connection() as conn:
            result = await conn.execute("SELECT last_seq FROM gateway.revocation_state")
            row = await result.fetchone()
        return None if row is None else int(row[0])

    async def set_last_seq(self, seq: int) -> None:
        """Persist the position; never moves backwards (replicas race harmlessly)."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.revocation_state (singleton, last_seq) VALUES (true, %s)
                ON CONFLICT (singleton) DO UPDATE
                SET last_seq = GREATEST(gateway.revocation_state.last_seq, EXCLUDED.last_seq)
                """,
                (seq,),
            )

    async def remember_jti(self, jti: str, expires_at: datetime) -> bool:
        """Insert once; a conflict is a replay."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                INSERT INTO gateway.logout_jti (jti, expires_at) VALUES (%s, %s)
                ON CONFLICT (jti) DO NOTHING
                """,
                (jti, expires_at),
            )
            return bool(result.rowcount)

    async def purge(self, now: datetime) -> int:
        """Forget expired ids."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.logout_jti WHERE expires_at <= %s", (now,)
            )
            return int(result.rowcount)


@dataclass(slots=True)
class RevocationService:
    """Applies logouts and feed entries to sessions, grants and caches."""

    sessions: SessionStore
    oauth: OAuthStore
    exchange_cache: TokenExchangeCache
    store: RevocationStore
    control_plane: ControlPlaneClient
    security: SecurityEvents
    policy: PolicyState | None = None
    #: What the halt route remembers. Asked by person, IdP session and device,
    #: not by the digests: another replica may have deleted the rows already.
    glances: SessionGlances | None = None
    oidc: OidcClient | None = None
    tenant: str = "default"
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    # ------------------------------------------------------------ effects
    def _forget_glances(self, ended: Callable[[Session], bool]) -> None:
        if self.glances is not None:
            self.glances.forget_where(ended)

    def _forget(self, hashes: list[bytes]) -> None:
        for digest in hashes:
            self.exchange_cache.forget_session(digest)

    async def end_subject(self, tenant: str, sub: str) -> int:
        """End every session and grant of a person; returns the sessions ended."""
        hashes = await self.sessions.delete_subject(tenant, sub)
        self._forget_glances(lambda s: (s.identity.tenant, s.identity.sub) == (tenant, sub))
        self._forget(hashes)
        # The kit keeps its own per-person cache; the lifecycle signal purges it.
        self.exchange_cache.forget_subject(sub)
        revoked = await self.oauth.revoke_grants_of(tenant, sub, self.clock())
        if self.policy is not None:
            self.policy.forget_subject(tenant, sub)
        if revoked:
            self.security.emit("grant_revoked_deprovisioned", tenant=tenant, grants=revoked)
        return len(hashes)

    async def end_idp_session(self, tenant: str, sid: str) -> int:
        """End the sessions created from one IdP session."""
        hashes = await self.sessions.delete_by_sid(tenant, sid)
        self._forget_glances(lambda s: (s.identity.tenant, s.idp_sid) == (tenant, sid))
        self._forget(hashes)
        return len(hashes)

    async def end_device(self, tenant: str, device_id: str) -> int:
        """End every session on one kiosk device."""
        hashes = await self.sessions.delete_by_device(tenant, device_id)
        self._forget_glances(
            lambda s: (
                s.identity.tenant == tenant
                and s.kiosk is not None
                and s.kiosk.device_id == device_id
            )
        )
        self._forget(hashes)
        return len(hashes)

    async def apply(self, item: RevocationItem) -> None:
        """Apply one feed entry."""
        if item.kind in {"deactivated", "deleted", "logout_all"}:
            await self.end_subject(item.tenant, item.sub)
        elif item.kind == "logout_session":
            if item.sid:
                await self.end_idp_session(item.tenant, item.sid)
        elif item.kind == "groups_changed":
            await self.oauth.mark_grants_for_refresh(item.tenant, item.sub)
            if self.policy is not None:
                self.policy.forget_subject(item.tenant, item.sub)
        elif item.kind == "kiosk_device_revoked" and item.device_id:
            await self.end_device(item.tenant, item.device_id)

    # --------------------------------------------------------------- feed
    async def apply_feed(self, current_seq: int) -> int:
        """Fetch and apply entries after the persisted position; returns how many.

        On the very first run of a fresh installation the position starts at
        the control plane's current number: entries from before the gateway
        existed concern sessions it never had.
        """
        last = await self.store.last_seq()
        if last is None:
            await self.store.set_last_seq(current_seq)
            return 0
        applied = 0
        for _ in range(_MAX_PAGES_PER_CYCLE):
            if last >= current_seq:
                break
            page = await self.control_plane.revocations(after_seq=last, limit=_FEED_PAGE)
            for item in page.items:
                if item.seq <= last:
                    continue
                await self.apply(item)
                last = item.seq
                applied += 1
            if not page.items:
                # Nothing after ``last``: the numbers in between belong to
                # rolled-back writes; continue from the feed's own position.
                last = max(last, page.last_seq)
                await self.store.set_last_seq(last)
                break
            # Persist after every page: a crash replays at most one page, and
            # every effect is idempotent.
            await self.store.set_last_seq(last)
        return applied

    # ------------------------------------------------- back-channel logout
    async def backchannel_logout(self, logout_token: str) -> None:
        """Validate and apply a logout token; raises :class:`LogoutRejectedError`."""
        if self.oidc is None:
            raise LogoutRejectedError("no identity provider configured")
        now = self.clock()
        try:
            claims = await self.oidc.verify_logout_token(logout_token, now=now.timestamp())
        except OidcError as exc:
            self.security.emit("backchannel_logout_rejected", tenant=self.tenant, error=str(exc))
            raise LogoutRejectedError(str(exc)) from exc
        if not await self.store.remember_jti(str(claims["jti"]), now + LOGOUT_JTI_TTL):
            self.security.emit("backchannel_logout_rejected", tenant=self.tenant, error="replay")
            raise LogoutRejectedError("logout token replayed")
        sid = claims.get("sid") if isinstance(claims.get("sid"), str) else None
        sub = claims.get("sub") if isinstance(claims.get("sub"), str) else None
        if sid:
            ended = await self.end_idp_session(self.tenant, sid)
            if sub:
                await self.control_plane.report_revocation(
                    self.tenant, sub=sub, kind="logout_session", sid=sid
                )
        elif sub:
            ended = await self.end_subject(self.tenant, sub)
            await self.control_plane.report_revocation(
                self.tenant, sub=sub, kind="logout_all", sid=None
            )
        else:  # pragma: no cover - verify_logout_token requires one of them
            raise LogoutRejectedError("no subject")
        _LOG.info("back-channel logout applied", extra={"sessions": ended})
