"""Database resilience of the control plane (ADR-0067)."""

from __future__ import annotations

import asyncio
import re
import threading
import time
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from papaia_studio_control_plane.db import Database, connect_args, sqlstate_of, wait_for_database
from papaia_studio_control_plane.migrations import (
    MigrationLockError,
    downgrade_to,
    upgrade_head,
)
from papaia_studio_control_plane.settings import Settings


def _with(settings: Settings, **overrides: Any) -> Settings:
    """The test settings with some values changed (validated again)."""
    return Settings(_env_file=None, **(settings.model_dump() | overrides))  # type: ignore[call-arg]


async def test_every_session_carries_statement_and_lock_timeouts(settings: Settings) -> None:
    database = Database(settings)
    try:
        async with database.session() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT current_setting('statement_timeout'),"
                        " current_setting('lock_timeout')"
                    )
                )
            ).one()
        assert tuple(row) == ("30s", "5s")
    finally:
        await database.dispose()


def test_lock_timeout_may_not_exceed_statement_timeout(settings: Settings) -> None:
    with pytest.raises(ValidationError, match="lock timeout"):
        _with(
            settings,
            database_statement_timeout_ms=1_000,
            database_lock_timeout_ms=2_000,
        )
    # 0 disables the statement limit; the lock limit stays.
    unlimited = _with(settings, database_statement_timeout_ms=0)
    assert unlimited.database_limits.session_options()["lock_timeout"] == "5000"


def test_multi_host_url_prefers_the_writable_host(settings: Settings) -> None:
    multi = "postgresql+asyncpg://u:p@/studio?host=db-a:5432&host=db-b:5432"
    several = _with(settings, database_url=SecretStr(multi))
    assert connect_args(several, application_name="x")["target_session_attrs"] == "read-write"
    chosen = _with(settings, database_url=SecretStr(multi + "&target_session_attrs=primary"))
    assert "target_session_attrs" not in connect_args(chosen, application_name="x")
    single = settings
    assert "target_session_attrs" not in connect_args(single, application_name="x")


async def test_unreachable_database_is_retried_until_the_deadline(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeps: list[float] = []
    real_sleep = asyncio.sleep

    async def fast_sleep(delay: float) -> None:
        sleeps.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", fast_sleep)
    closed = _with(
        settings,
        database_url=SecretStr("postgresql+asyncpg://u:p@127.0.0.1:1/studio"),
        database_connect_deadline_s=1.5,
    )
    with pytest.raises(OSError):  # noqa: PT011 - connection refused
        await wait_for_database(closed)
    assert len(sleeps) >= 1


async def test_a_refused_login_is_not_retried(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeps: list[float] = []

    async def no_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    wrong = _with(
        settings,
        database_url=SecretStr(
            re.sub(r"//([^:]+):[^@]+@", r"//\1:wrong@", settings.database_url.get_secret_value())
        ),
    )
    with pytest.raises(Exception) as caught:  # noqa: PT011 - driver error type
        await wait_for_database(wrong)
    assert sqlstate_of(caught.value) == "28P01"
    assert sleeps == []
    await wait_for_database(settings)


def _hold_table_lock(url: str, ready: threading.Event, release: threading.Event) -> None:
    async def hold() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("LOCK TABLE reviewer_deputies IN ACCESS EXCLUSIVE MODE"))
                ready.set()
                await asyncio.to_thread(release.wait, 30)
        finally:
            await engine.dispose()

    asyncio.run(hold())


def _fast(settings: Settings, **overrides: Any) -> Settings:
    values = {
        "database_migration_lock_timeout_ms": 200,
        "database_migration_statement_timeout_ms": 10_000,
        "database_migration_attempts": 2,
    } | overrides
    return _with(settings, **values)


async def test_a_migration_blocked_by_a_lock_is_retried_and_named(settings: Settings) -> None:
    await asyncio.to_thread(downgrade_to, settings, "0016")
    ready, release = threading.Event(), threading.Event()
    holder = threading.Thread(
        target=_hold_table_lock,
        args=(settings.database_url.get_secret_value(), ready, release),
    )
    holder.start()
    try:
        assert ready.wait(10)
        started = time.monotonic()
        with pytest.raises(MigrationLockError, match="migration 0017"):
            await asyncio.to_thread(upgrade_head, _fast(settings))
        assert time.monotonic() - started < 10
    finally:
        release.set()
        holder.join(10)
    # Once the lock is gone, the next start applies it.
    await asyncio.to_thread(upgrade_head, _fast(settings))


async def test_a_migration_waits_out_a_short_lock(settings: Settings) -> None:
    await asyncio.to_thread(downgrade_to, settings, "0016")
    ready, release = threading.Event(), threading.Event()
    holder = threading.Thread(
        target=_hold_table_lock,
        args=(settings.database_url.get_secret_value(), ready, release),
    )
    holder.start()
    try:
        assert ready.wait(10)
        threading.Timer(0.8, release.set).start()
        await asyncio.to_thread(upgrade_head, _fast(settings, database_migration_attempts=6))
    finally:
        release.set()
        holder.join(10)
