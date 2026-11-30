"""Database resilience of the gateway (ADR-0067): session limits, migration retry, reconnect."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from papaia_studio_core.dbresilience import DatabaseLimits
from papaia_studio_gateway import db as gateway_db
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.db import MigrationLockError, create_pool, migrate, prepare_dsn

FAST = DatabaseLimits(
    statement_timeout_ms=10_000,
    lock_timeout_ms=200,
    connect_deadline_s=1,
    migration_lock_timeout_ms=200,
    migration_statement_timeout_ms=1_000,
    migration_attempts=2,
)


def test_multi_host_dsn_prefers_the_writable_host() -> None:
    multi = conninfo_to_dict(prepare_dsn("postgresql://u:p@db-a:5432,db-b:5432/studio"))
    assert multi["target_session_attrs"] == "read-write"
    chosen = prepare_dsn("postgresql://u:p@db-a,db-b/studio?target_session_attrs=primary")
    assert conninfo_to_dict(chosen)["target_session_attrs"] == "primary"
    single = "postgresql://u:p@db/studio"
    assert prepare_dsn(single) == single


async def test_unreachable_database_is_retried_until_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts: list[float] = []

    async def refuse(*_args: Any, **_kwargs: Any) -> Any:
        attempts.append(time.monotonic())
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", refuse)
    started = time.monotonic()
    with pytest.raises(psycopg.OperationalError):
        await gateway_db._wait_for_database("postgresql://u:p@db/studio", FAST)
    assert len(attempts) >= 2
    assert time.monotonic() - started < 3


async def test_a_refused_login_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[int] = []

    class Refused(psycopg.OperationalError):
        sqlstate = "28P01"

    async def refuse(*_args: Any, **_kwargs: Any) -> Any:
        attempts.append(1)
        raise Refused("password authentication failed")

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", refuse)
    with pytest.raises(psycopg.OperationalError):
        await gateway_db._wait_for_database("postgresql://u:p@db/studio", FAST)
    assert attempts == [1]


def test_limits_are_validated_at_start() -> None:
    base = {
        "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com",
        "PAPAIA_STUDIO_OIDC_ISSUER": "https://idp.example.com",
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "gw",
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp:8080",
        "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": "A" * 43 + "=",
        "PAPAIA_STUDIO_PSEUDONYM_KEY": "B" * 43 + "=",
    }
    settings = load_settings(base)
    assert settings.database_limits.session_options() == {
        "statement_timeout": "30000",
        "lock_timeout": "5000",
    }
    with pytest.raises(ConfigError):
        load_settings(
            base
            | {
                "PAPAIA_STUDIO_DATABASE_STATEMENT_TIMEOUT_MS": "2000",
                "PAPAIA_STUDIO_DATABASE_LOCK_TIMEOUT_MS": "3000",
            }
        )


@pytest.fixture
async def database(postgres_dsn: str) -> AsyncIterator[str]:
    name = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(postgres_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    dsn = postgres_dsn.rsplit("/", 1)[0] + f"/{name}"
    try:
        yield dsn
    finally:
        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.mark.postgres
async def test_every_session_carries_statement_and_lock_timeouts(database: str) -> None:
    pool = await create_pool(database, max_size=2, limits=FAST)
    try:
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT current_setting('statement_timeout'), current_setting('lock_timeout')"
            )
            assert await cur.fetchone() == ("10s", "200ms")
    finally:
        await pool.close()


@pytest.mark.postgres
async def test_a_migration_blocked_by_a_lock_is_retried_and_then_refused(database: str) -> None:
    pool = await create_pool(database, max_size=2, limits=FAST)
    try:
        await migrate(pool, FAST)
        async with pool.connection() as conn:
            await conn.execute("DELETE FROM gateway.schema_migrations WHERE version >= 7")
        # Another session holds the table that migration 7 alters.
        with psycopg.connect(database) as blocker:
            blocker.execute("LOCK TABLE gateway.frames IN ACCESS EXCLUSIVE MODE")
            started = time.monotonic()
            with pytest.raises(MigrationLockError, match="gateway migration 7"):
                await migrate(pool, FAST)
            assert time.monotonic() - started < 5
            blocker.rollback()
    finally:
        await pool.close()


@pytest.mark.postgres
async def test_a_migration_waits_out_a_short_lock(database: str) -> None:
    limits = DatabaseLimits(
        statement_timeout_ms=10_000,
        lock_timeout_ms=200,
        migration_lock_timeout_ms=200,
        migration_statement_timeout_ms=600,
        migration_attempts=5,
    )
    pool = await create_pool(database, max_size=2, limits=limits)
    try:
        with psycopg.connect(database, autocommit=True) as blocker:
            # Another replica holds the migration lock for a moment.
            blocker.execute("SELECT pg_advisory_lock(%s)", (gateway_db._MIGRATION_LOCK,))
            release = asyncio.get_running_loop().call_later(
                1.0,
                lambda: blocker.execute(
                    "SELECT pg_advisory_unlock(%s)", (gateway_db._MIGRATION_LOCK,)
                ),
            )
            try:
                version = await migrate(pool, limits)
            finally:
                release.cancel()
        assert version == max(v for v, _ in gateway_db.MIGRATIONS)
    finally:
        await pool.close()
