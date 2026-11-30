"""Alembic migrations, shipped inside the package so the image needs no source tree.

:func:`upgrade_head` runs at startup (``PAPAIA_STUDIO_CP_RUN_MIGRATIONS=true``)
under a PostgreSQL advisory lock, so several replicas starting at once apply
each migration exactly once. A run whose migration does not get a table lock
within ``PAPAIA_STUDIO_CP_DATABASE_MIGRATION_LOCK_TIMEOUT_MS`` is rolled back and
retried after a jittered pause; after the last attempt the start is refused
and the error names the migration (ADR-0067).

All pending migrations of a start run in one transaction (``env.py``). When one
of them fails, the whole run is rolled back: the database stays at the revision
it had before the start, and :class:`MigrationError` names the migration that
failed and that revision. The one-shot ``migrate`` service then exits non-zero
and the control plane does not start (BE-12). Released migrations are never
edited; a release only adds new ones.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from papaia_studio_control_plane.db import connect_args, sqlstate_of
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.dbresilience import LOCK_NOT_AVAILABLE, migration_backoff

__all__ = [
    "MIGRATIONS_DIR",
    "MigrationError",
    "MigrationLockError",
    "alembic_config",
    "downgrade_to",
    "upgrade_head",
]

logger = logging.getLogger(__name__)


class MigrationError(RuntimeError):
    """A migration failed; the run was rolled back and the start is refused."""


class MigrationLockError(MigrationError):
    """A migration did not get its lock within the attempts (the start is refused)."""


MIGRATIONS_DIR = Path(__file__).resolve().parent


def alembic_config(settings: Settings) -> Config:
    """Programmatic Alembic configuration (no ``alembic.ini`` needed at runtime)."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", str(MIGRATIONS_DIR / "versions"))
    config.attributes["database_url"] = settings.database_url.get_secret_value()
    config.attributes["connect_args"] = connect_args(
        settings, application_name="papaia-studio-migrations"
    )
    limits = settings.database_limits
    config.attributes["migration_statement_timeout_ms"] = limits.migration_statement_timeout_ms
    config.attributes["migration_lock_timeout_ms"] = limits.migration_lock_timeout_ms
    return config


def _blocked_migration(
    config: Config, start: str | None, fallback: str = "the migration lock"
) -> str:
    """Name of the migration that waited or failed: the one after the last applied revision."""
    current = config.attributes.get("last_applied") or start
    script = ScriptDirectory.from_config(config)
    for revision in script.walk_revisions():
        if revision.down_revision == current:
            return f"migration {revision.revision} ({revision.doc.splitlines()[0]})"
    return fallback


def _cause(exc: BaseException) -> str:
    """First line of the database's own message, without the statement."""
    origin = getattr(exc, "orig", None) or exc
    first = (str(origin).strip().splitlines() or [type(origin).__name__])[0]
    return first[:200]


def upgrade_head(settings: Settings) -> None:
    """Apply all pending migrations, retrying a run that waited too long for a lock.

    Raises :class:`MigrationError` when a migration fails (the database is left
    at the revision it had before) and :class:`MigrationLockError` when the
    lock attempts are used up.
    """
    attempts = settings.database_limits.migration_attempts
    attempt = 0
    while True:
        attempt += 1
        config = alembic_config(settings)
        try:
            command.upgrade(config, "head")
        except Exception as exc:
            if sqlstate_of(exc) != LOCK_NOT_AVAILABLE:
                current = _current(settings)
                name = _blocked_migration(config, current, "the migration run")
                raise MigrationError(
                    f"{name} failed: {_cause(exc)}; the database is still at revision "
                    f"{current or 'none'}"
                ) from exc
            name = _blocked_migration(config, _current(settings))
            if attempt >= attempts:
                raise MigrationLockError(
                    f"{name} did not get its lock after {attempt} attempts"
                ) from exc
            delay = migration_backoff(attempt)
            logger.warning("%s waits for a lock; retrying in %.1f s", name, delay)
            time.sleep(delay)
        else:
            return


def _current(settings: Settings) -> str | None:
    """The revision the database is at (``None`` before the first migration)."""
    import asyncio  # noqa: PLC0415 - only needed on the error path

    from alembic.runtime.migration import MigrationContext  # noqa: PLC0415
    from sqlalchemy.ext.asyncio import create_async_engine  # noqa: PLC0415

    async def read() -> str | None:
        engine = create_async_engine(settings.database_url.get_secret_value())
        try:
            async with engine.connect() as conn:
                return await conn.run_sync(
                    lambda sync: MigrationContext.configure(sync).get_current_revision()
                )
        finally:
            await engine.dispose()

    return asyncio.run(read())


def downgrade_to(settings: Settings, revision: str) -> None:
    """Revert to ``revision``.

    Only the release 0.2 migrations (``0005`` onwards) can be reverted; the
    0.1 schema is forward-only. Operators use this to roll back a failed
    upgrade before data was written into the new tables.
    """
    command.downgrade(alembic_config(settings), revision)
