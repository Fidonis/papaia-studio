"""Database engine, sessions and PostgreSQL advisory locks.

One :class:`Database` per process owns the async engine. Request handlers get
an :class:`~sqlalchemy.ext.asyncio.AsyncSession` per request that commits when
the handler returns normally and rolls back otherwise, so a handler never
leaves half-written state behind.

Advisory locks serialise the few places where ordering matters across
replicas: the per-tenant trail hash chain, per-app Git ref updates, the
kill-switch version counter and the scheduler leader election. Lock keys are
derived from a namespace and an identifier with a stable 63-bit hash, so the
same resource always maps to the same lock on every replica.

Every session carries ``statement_timeout`` and ``lock_timeout`` (ADR-0067).
A multi-host URL (``?host=db-a:5432&host=db-b:5432``) prefers the writable
host, and :func:`wait_for_database` retries the first connection with backoff
until a deadline, so a database fail-over or restart does not stop the start.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.dbresilience import (
    NOT_RETRIED_SQLSTATES,
    backoff_delays,
    has_session_attrs,
    is_multi_host,
)

__all__ = [
    "Database",
    "advisory_xact_lock",
    "connect_args",
    "lock_key",
    "sqlstate_of",
    "utcnow",
    "wait_for_database",
]

logger = logging.getLogger(__name__)


def sqlstate_of(exc: BaseException) -> str | None:
    """SQLSTATE of a database error, looking through driver and SQLAlchemy wrappers."""
    seen: set[int] = set()
    todo: list[BaseException | None] = [exc]
    while todo:
        current = todo.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        state = getattr(current, "sqlstate", None) or getattr(current, "pgcode", None)
        if isinstance(state, str) and state:
            return state
        orig = getattr(current, "orig", None)
        todo.extend([orig if isinstance(orig, BaseException) else None, current.__cause__])
    return None


def connect_args(settings: Settings, *, application_name: str) -> dict[str, object]:
    """asyncpg arguments: session limits and, for several hosts, the writable host."""
    url = settings.database_url.get_secret_value()
    limits = settings.database_limits
    server_settings = {
        "application_name": application_name,
        "lock_timeout": str(limits.lock_timeout_ms),
        "statement_timeout": str(limits.statement_timeout_ms),
        "timezone": "UTC",
    }
    args: dict[str, object] = {"server_settings": server_settings}
    if is_multi_host(url) and not has_session_attrs(url):
        args["target_session_attrs"] = "read-write"
    return args


async def wait_for_database(settings: Settings) -> None:
    """Connect once, retrying transient failures until the connect deadline.

    A refused login or an unknown database is not retried: waiting does not
    heal it.
    """
    deadline = time.monotonic() + settings.database_limits.connect_deadline_s
    delays = backoff_delays()
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        connect_args=connect_args(settings, application_name="papaia-studio-control-plane"),
    )
    try:
        while True:
            try:
                async with engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
            except Exception as exc:
                state = sqlstate_of(exc) or ""
                remaining = deadline - time.monotonic()
                if remaining <= 0 or any(state.startswith(c) for c in NOT_RETRIED_SQLSTATES):
                    raise
                delay = min(next(delays), remaining)
                logger.warning("database not reachable yet; retrying in %.1f s", delay)
                await asyncio.sleep(delay)
            else:
                return
    finally:
        await engine.dispose()


def utcnow() -> datetime:
    """Current time, timezone aware (UTC). Every timestamp goes through here."""
    return datetime.now(UTC)


def lock_key(namespace: str, identifier: str) -> int:
    """Stable signed 64-bit advisory lock key for ``namespace:identifier``."""
    digest = hashlib.sha256(f"{namespace}:{identifier}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


async def advisory_xact_lock(session: AsyncSession, namespace: str, identifier: str) -> None:
    """Take a transaction-scoped advisory lock (released on commit/rollback)."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key(namespace, identifier)}
    )


async def git_write_lock(session: AsyncSession, tenant: str, app_id: str) -> None:
    """Single writer per app repository across replicas (C1, high availability).

    The key is computed by PostgreSQL (``hashtextextended``) from a readable
    name so operators can find the holder in ``pg_locks`` with the same
    expression. Held until the transaction ends.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
        {"name": f"papaia-studio:git:{tenant}:{app_id}"},
    )


#: Session lock names of the job runner leader (C1) and of the catalog reader (S-03).
JOBS_LOCK = "papaia-studio:jobs"
CATALOG_LOCK = "papaia-studio:catalog"


class Database:
    """Owns the engine and hands out sessions."""

    def __init__(self, settings: Settings) -> None:
        self.engine: AsyncEngine = create_async_engine(
            settings.database_url.get_secret_value(),
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_pre_ping=True,
            connect_args=connect_args(settings, application_name="papaia-studio-control-plane"),
        )
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """A session in a transaction: commit on success, roll back on error."""
        async with self.sessionmaker() as session, session.begin():
            yield session

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection]:
        """A raw connection (used for session-level advisory locks)."""
        async with self.engine.connect() as conn:
            yield conn

    async def ping(self) -> bool:
        """True when the database answers."""
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - readiness must never raise
            return False
        return True

    async def dispose(self) -> None:
        """Close all pooled connections."""
        await self.engine.dispose()
