"""Alembic environment (async engine, advisory-locked, bounded lock waits).

The run waits for another replica's migration by polling the advisory lock
(at most the migration statement limit), then runs every pending migration in
one transaction with ``SET LOCAL lock_timeout`` (ADR-0067): a migration that
cannot get a table lock fails fast instead of queueing every later statement
on that table behind it. :func:`papaia_studio_control_plane.migrations.upgrade_head`
retries such a failure with jitter.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from alembic import context
from sqlalchemy import Connection, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine

from papaia_studio_control_plane.db import lock_key
from papaia_studio_control_plane.models import Base

config = context.config
target_metadata = Base.metadata

_POLL_SECONDS = 0.5


class MigrationLockBusyError(OperationalError):
    """Another replica held the migration lock longer than the migration limit."""

    sqlstate = "55P03"


def _limit(name: str, default: int) -> int:
    value = config.attributes.get(name)
    return int(value) if isinstance(value, int) else default


def _take_lock(connection: Connection, key: int, wait_ms: int) -> None:
    deadline = time.monotonic() + wait_ms / 1000
    while True:
        if connection.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar():
            return
        if time.monotonic() >= deadline:
            raise MigrationLockBusyError("SELECT pg_try_advisory_lock", None, Exception("busy"))
        time.sleep(_POLL_SECONDS)


def _record(ctx: Any, step: Any, heads: Any, run_args: Any) -> None:  # noqa: ARG001
    config.attributes["last_applied"] = step.up_revision_id


def _run(connection: Connection) -> None:
    key = lock_key("papaia-studio", "migrations")
    statement_ms = _limit("migration_statement_timeout_ms", 1_800_000)
    lock_ms = _limit("migration_lock_timeout_ms", 5_000)
    _take_lock(connection, key, statement_ms)
    failed = False
    try:
        # set_config(..., true) is SET LOCAL with the value bound, not spliced in.
        connection.execute(
            text("SELECT set_config('statement_timeout', :ms, true)"), {"ms": str(statement_ms)}
        )
        connection.execute(
            text("SELECT set_config('lock_timeout', :ms, true)"), {"ms": str(lock_ms)}
        )
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            transaction_per_migration=True,
            on_version_apply=_record,
        )
        with context.begin_transaction():
            context.run_migrations()
    except BaseException:
        failed = True
        raise
    finally:
        if failed:
            # The transaction is aborted; roll back so the unlock can run.
            connection.rollback()
        connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
        connection.commit()


async def _main() -> None:
    url = config.attributes.get("database_url") or config.get_main_option("sqlalchemy.url")
    args = config.attributes.get("connect_args") or {}
    engine = create_async_engine(str(url), connect_args=args)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run)
    finally:
        await engine.dispose()


if context.is_offline_mode():  # pragma: no cover - offline SQL generation is not supported
    raise NotImplementedError("Offline migrations are not supported; run against a database.")
asyncio.run(_main())
