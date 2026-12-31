"""PostgreSQL connection pool and the gateway's own schema.

The gateway owns the schema ``gateway`` (sessions, principal cache, app table
registry, LLM usage, app usage counters, pending exports, frames, decision
log, volume counters and freezes, OAuth grants; since migration 4 also IdP
session ids and kiosk sessions, the revocation feed position, logout token
ids, photo attachments, offline receipts and mail counters; since migration 8 the
audit outbox; since migration 9 files beside the photos, ADR-0117; since migration 10 the
shared storage count per app, ADR-0118) and one schema
per app for app storage (``app_<id>``, see :mod:`papaia_studio_gateway.store`). It never touches the
control plane's tables.

Migrations are forward-only, numbered SQL steps applied at startup inside one
transaction under a PostgreSQL advisory lock, so several replicas starting at
once apply each step exactly once. Every row carries ``tenant_id`` (spec
principle 10).

Every pooled session carries ``statement_timeout`` and ``lock_timeout``
(ADR-0067): a statement stuck behind a lock costs a bounded time and an error
instead of a stalled gateway. Migrations wait a bounded time for another
replica's migration lock, run with their own lock limit and are retried with
jitter. A multi-host DSN prefers the writable host
(``target_session_attrs=read-write`` unless the operator chose otherwise), and
the first connection is retried with backoff until a deadline, so a database
fail-over or restart does not stop the gateway from starting.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import psycopg
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.dbresilience import (
    NOT_RETRIED_SQLSTATES,
    DatabaseLimits,
    backoff_delays,
    migration_backoff,
)
from papaia_studio_gateway.platform_audit import OUTBOX_MIGRATION

__all__ = [
    "MIGRATIONS",
    "MigrationError",
    "MigrationLockError",
    "create_pool",
    "migrate",
    "prepare_dsn",
]

logger = logging.getLogger(__name__)

# Advisory lock key: an arbitrary constant reserved for gateway migrations.
_MIGRATION_LOCK = 0x7459_6777

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE gateway.sessions (
            id_hash      bytea PRIMARY KEY,
            tenant_id    text        NOT NULL,
            sub          text        NOT NULL,
            csrf_hash    bytea       NOT NULL,
            identity     jsonb       NOT NULL,
            tokens       bytea       NOT NULL,
            data_context jsonb       NOT NULL DEFAULT '{}'::jsonb,
            created_at   timestamptz NOT NULL,
            last_seen    timestamptz NOT NULL,
            expires_at   timestamptz NOT NULL
        );
        CREATE INDEX sessions_expires_idx ON gateway.sessions (expires_at);
        CREATE INDEX sessions_subject_idx ON gateway.sessions (tenant_id, sub);

        CREATE TABLE gateway.principals (
            tenant_id    text        NOT NULL,
            sub          text        NOT NULL,
            display_name text        NOT NULL,
            groups       jsonb       NOT NULL,
            last_seen    timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, sub)
        );

        CREATE TABLE gateway.app_tables (
            tenant_id      text        NOT NULL,
            app_id         text        NOT NULL,
            table_name     text        NOT NULL,
            schema_name    text        NOT NULL,
            declared_class text        NOT NULL,
            observed_class text        NOT NULL,
            retention_days integer,
            columns        jsonb       NOT NULL,
            updated_at     timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, app_id, table_name)
        );

        CREATE TABLE gateway.app_releases (
            tenant_id  text        NOT NULL,
            app_id     text        NOT NULL,
            release_id text        NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, app_id, release_id)
        );

        CREATE TABLE gateway.llm_usage (
            tenant_id    text   NOT NULL,
            subject_kind text   NOT NULL,
            subject      text   NOT NULL,
            period       text   NOT NULL,
            tokens       bigint NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, subject_kind, subject, period)
        );

        CREATE TABLE gateway.exports (
            id_hash      bytea PRIMARY KEY,
            tenant_id    text        NOT NULL,
            session_hash bytea       NOT NULL,
            filename     text        NOT NULL,
            media_type   text        NOT NULL,
            content      bytea       NOT NULL,
            expires_at   timestamptz NOT NULL
        );
        CREATE INDEX exports_expires_idx ON gateway.exports (expires_at);
        """,
    ),
    (
        2,
        # Per-day usage counters (papaia_studio_gateway.usage). The pseudonym is the
        # access-log HMAC pseudonym; rows live for a few days only and exist to
        # count distinct users across replicas.
        """
        CREATE TABLE gateway.app_usage (
            tenant_id      text   NOT NULL,
            app_id         text   NOT NULL,
            day            date   NOT NULL,
            user_pseudonym text   NOT NULL,
            calls          bigint NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, app_id, day, user_pseudonym)
        );
        CREATE INDEX app_usage_day_idx ON gateway.app_usage (day);
        """,
    ),
    (
        3,
        # Information flow control (ADR-0020), decision log, volume guard and
        # the OAuth authorization server for CLI and builder clients (ADR-0021).
        """
        ALTER TABLE gateway.sessions ADD COLUMN auth_time timestamptz;

        CREATE TABLE gateway.frames (
            key_hash     bytea PRIMARY KEY,
            tenant_id    text        NOT NULL,
            session_hash bytea,
            app_id       text        NOT NULL,
            release_id   text        NOT NULL,
            label        jsonb       NOT NULL,
            explicit     boolean     NOT NULL,
            created_at   timestamptz NOT NULL,
            expires_at   timestamptz NOT NULL
        );
        CREATE INDEX frames_expires_idx ON gateway.frames (expires_at);
        CREATE INDEX frames_session_idx ON gateway.frames (session_hash);

        CREATE TABLE gateway.decision_log (
            id             text PRIMARY KEY,
            at             timestamptz NOT NULL,
            tenant_id      text        NOT NULL,
            user_pseudonym text        NOT NULL,
            app_id         text,
            release_id     text,
            method         text        NOT NULL,
            scope          text,
            decision       text        NOT NULL,
            reason_codes   text[]      NOT NULL,
            label          text,
            channel        text        NOT NULL,
            request_id     text,
            obligations    text[]      NOT NULL,
            details        jsonb       NOT NULL
        );
        CREATE INDEX decision_log_tenant_at_idx ON gateway.decision_log (tenant_id, at DESC, id);
        CREATE INDEX decision_log_user_idx ON gateway.decision_log (tenant_id, user_pseudonym, at);
        CREATE INDEX decision_log_app_idx ON gateway.decision_log (tenant_id, app_id, at);

        CREATE TABLE gateway.volume_daily (
            tenant_id text   NOT NULL,
            app_id    text   NOT NULL,
            subject   text   NOT NULL,
            day       date   NOT NULL,
            rows      bigint NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, app_id, subject, day)
        );
        CREATE INDEX volume_daily_day_idx ON gateway.volume_daily (day);

        CREATE TABLE gateway.app_freezes (
            tenant_id  text             NOT NULL,
            app_id     text             NOT NULL,
            reason     text             NOT NULL,
            since      timestamptz      NOT NULL,
            rows_today bigint           NOT NULL,
            baseline   double precision NOT NULL,
            PRIMARY KEY (tenant_id, app_id)
        );

        CREATE TABLE gateway.oauth_device_codes (
            device_hash bytea PRIMARY KEY,
            user_code   text        NOT NULL UNIQUE,
            client_id   text        NOT NULL,
            audience    text        NOT NULL,
            scope       text        NOT NULL,
            status      text        NOT NULL,
            created_at  timestamptz NOT NULL,
            expires_at  timestamptz NOT NULL,
            interval_s  integer     NOT NULL,
            last_poll   timestamptz,
            identity    jsonb,
            approved_at timestamptz
        );
        CREATE INDEX oauth_device_expires_idx ON gateway.oauth_device_codes (expires_at);

        CREATE TABLE gateway.oauth_grants (
            id         text PRIMARY KEY,
            tenant_id  text        NOT NULL,
            sub        text        NOT NULL,
            client_id  text        NOT NULL,
            channel    text        NOT NULL,
            ceiling    text        NOT NULL,
            identity   jsonb       NOT NULL,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz
        );
        CREATE INDEX oauth_grants_subject_idx ON gateway.oauth_grants (tenant_id, sub);

        CREATE TABLE gateway.oauth_tokens (
            token_hash bytea PRIMARY KEY,
            grant_id   text        NOT NULL REFERENCES gateway.oauth_grants (id) ON DELETE CASCADE,
            kind       text        NOT NULL,
            audience   text        NOT NULL,
            client_id  text        NOT NULL,
            issued_at  timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            used_at    timestamptz
        );
        CREATE INDEX oauth_tokens_expires_idx ON gateway.oauth_tokens (expires_at);
        """,
    ),
    (
        4,
        # Release 0.2 (contract section 2.6): IdP session ids and kiosk sessions
        # (M6, S9), grant snapshot refresh (M6), the applied revocation feed
        # position and back-channel logout replay protection (M6), photo
        # attachments (S6), idempotent offline inserts (C2) and per-target mail
        # rate limits (S12).
        """
        ALTER TABLE gateway.sessions ADD COLUMN idp_sid text;
        ALTER TABLE gateway.sessions ADD COLUMN kind text NOT NULL DEFAULT 'personal';
        ALTER TABLE gateway.sessions ADD COLUMN kiosk_device_id text;
        CREATE INDEX sessions_idp_sid_idx ON gateway.sessions (tenant_id, idp_sid);
        ALTER TABLE gateway.oauth_grants ADD COLUMN identity_refreshed_at timestamptz;
        CREATE TABLE gateway.revocation_state (
            singleton boolean PRIMARY KEY DEFAULT true,
            last_seq  bigint  NOT NULL
        );
        CREATE TABLE gateway.logout_jti (
            jti        text PRIMARY KEY,
            expires_at timestamptz NOT NULL
        );
        CREATE TABLE gateway.app_attachments (
            id         uuid PRIMARY KEY,
            tenant_id  text        NOT NULL,
            app_id     text        NOT NULL,
            release_id text        NOT NULL,
            owner_sub  text        NOT NULL,
            mime       text        NOT NULL,
            size_bytes integer     NOT NULL,
            width      integer,
            height     integer,
            label      jsonb       NOT NULL,
            data       bytea       NOT NULL,
            created_at timestamptz NOT NULL,
            expires_at timestamptz
        );
        CREATE INDEX app_attachments_app_idx ON gateway.app_attachments (tenant_id, app_id);
        CREATE INDEX app_attachments_owner_idx ON gateway.app_attachments (tenant_id, owner_sub);
        CREATE TABLE gateway.offline_receipts (
            tenant_id   text        NOT NULL,
            app_id      text        NOT NULL,
            entry_id    uuid        NOT NULL,
            received_at timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, app_id, entry_id)
        );
        CREATE TABLE gateway.egress_counters (
            tenant_id text        NOT NULL,
            target    text        NOT NULL,
            hour      timestamptz NOT NULL,
            sent      integer     NOT NULL,
            PRIMARY KEY (tenant_id, target, hour)
        );
        """,
    ),
    (
        5,
        # Third review round, RT-02: an export keeps the app, frame and label it
        # was created under, so attaching it to mail checks the export's label.
        """
        ALTER TABLE gateway.exports ADD COLUMN app_id text;
        ALTER TABLE gateway.exports ADD COLUMN label jsonb;
        ALTER TABLE gateway.exports ADD COLUMN frame_key bytea;
        """,
    ),
    (
        6,
        # C2: offline inserts idempotent end to end. The shell sends the queue
        # entry id with the first (online) attempt too; the receipt keeps the
        # ids of the stored rows (answered again for a resend) and a digest of
        # the batch (a key reused for other rows is refused).
        """
        ALTER TABLE gateway.offline_receipts ADD COLUMN ids jsonb;
        ALTER TABLE gateway.offline_receipts ADD COLUMN rows_digest bytea;
        CREATE INDEX offline_receipts_received_idx ON gateway.offline_receipts (received_at);
        """,
    ),
    (
        7,
        # S-18: a frame opened for a Flow task is bound to that task for its life.
        """
        ALTER TABLE gateway.frames ADD COLUMN task_id text;
        """,
    ),
    (
        8,
        # STU-05, GV-01: the kit's audit outbox (``papaia.audit/1`` rows waiting
        # for delivery to papaia-audit), in the gateway's own schema.
        OUTBOX_MIGRATION,
    ),
    (
        9,
        # ADR-0117: files picked in the shell beside photos. Existing rows are
        # photos that were readable, so they stay ``clean`` and count as held
        # by an entry (the purge of files never saved does not touch photos).
        """
        ALTER TABLE gateway.app_attachments ADD COLUMN kind text NOT NULL DEFAULT 'photo';
        ALTER TABLE gateway.app_attachments ADD COLUMN name text;
        ALTER TABLE gateway.app_attachments ADD COLUMN status text NOT NULL DEFAULT 'clean';
        ALTER TABLE gateway.app_attachments ADD COLUMN scanned_by text;
        ALTER TABLE gateway.app_attachments ADD COLUMN attached_at timestamptz;
        ALTER TABLE gateway.app_attachments
            ADD CONSTRAINT app_attachments_kind_check CHECK (kind IN ('photo', 'file'));
        ALTER TABLE gateway.app_attachments
            ADD CONSTRAINT app_attachments_status_check CHECK (status IN ('pending', 'clean'));
        UPDATE gateway.app_attachments SET attached_at = created_at;
        CREATE INDEX app_attachments_pending_idx ON gateway.app_attachments (created_at)
            WHERE status = 'pending' OR attached_at IS NULL;
        """,
    ),
    (
        10,
        # ADR-0118, security review 2026-12-30: the storage count per app that
        # every replica shares; writes reserve their rows and bytes on it, so
        # replicas writing at once cannot pass a limit together. ``rows`` is
        # NULL for an app without a store.
        """
        CREATE TABLE gateway.app_storage (
            tenant_id   text        NOT NULL,
            app_id      text        NOT NULL,
            rows        bigint,
            file_bytes  bigint      NOT NULL,
            measured_at timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, app_id)
        );
        """,
    ),
)


class MigrationError(RuntimeError):
    """A migration step failed; the run was rolled back and the start is refused."""


class MigrationLockError(MigrationError):
    """A migration did not get its lock within the attempts (the start is refused)."""


def prepare_dsn(dsn: str) -> str:
    """Prefer the writable host of a multi-host DSN.

    libpq tries the hosts in order; with ``target_session_attrs=read-write``
    it skips a standby, so after a fail-over the gateway finds the new
    primary. An attribute the operator set explicitly stays.
    """
    params = conninfo_to_dict(dsn)
    host = str(params.get("host") or "")
    if "," in host and "target_session_attrs" not in params:
        return make_conninfo(dsn, target_session_attrs="read-write")
    return dsn


def _retried(exc: psycopg.Error) -> bool:
    """Transient connection errors are retried; a refused login is not."""
    state = exc.sqlstate or ""
    return not any(state.startswith(code) for code in NOT_RETRIED_SQLSTATES)


async def _wait_for_database(dsn: str, limits: DatabaseLimits) -> None:
    """Connect once, retrying transient failures until the connect deadline."""
    deadline = time.monotonic() + limits.connect_deadline_s
    delays = backoff_delays()
    while True:
        try:
            conn = await psycopg.AsyncConnection.connect(dsn, connect_timeout=10)
        except psycopg.OperationalError as exc:
            remaining = deadline - time.monotonic()
            if not _retried(exc) or remaining <= 0:
                raise
            delay = min(next(delays), remaining)
            logger.warning("database not reachable yet; retrying in %.1f s", delay)
            await asyncio.sleep(delay)
        else:
            await conn.close()
            return


async def create_pool(
    dsn: str,
    *,
    min_size: int = 1,
    max_size: int = 10,
    limits: DatabaseLimits | None = None,
) -> AsyncConnectionPool[Any]:
    """Open a connection pool whose sessions carry the time limits of ``limits``."""
    limits = limits or DatabaseLimits()
    dsn = prepare_dsn(dsn)
    await _wait_for_database(dsn, limits)
    options = limits.session_options()

    async def configure(conn: psycopg.AsyncConnection[Any]) -> None:
        # Session level (autocommit), so every later transaction inherits it.
        for name, value in options.items():
            await conn.execute(
                sql.SQL("SET {} = {}").format(sql.Identifier(name), sql.Literal(f"{value}ms"))
            )

    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        dsn,
        min_size=min_size,
        max_size=max_size,
        open=False,
        kwargs={"autocommit": True},
        configure=configure,
    )
    await pool.open(wait=True, timeout=30)
    return pool


async def migrate(pool: AsyncConnectionPool[Any], limits: DatabaseLimits | None = None) -> int:
    """Apply pending migrations; returns the schema version afterwards.

    A step that does not get its table lock within the migration lock limit
    is rolled back and the whole run is retried after a jittered pause; after
    the last attempt the start is refused with the step's number. Any other
    failure rolls back the whole run (one transaction), so the schema stays at
    the version it had, and raises :class:`MigrationError` naming the step,
    the database's reason and that version (BE-12).
    """
    limits = limits or DatabaseLimits()
    attempt = 0
    while True:
        attempt += 1
        step: list[int] = []
        try:
            return await _migrate_once(pool, limits, step)
        except errors.LockNotAvailable as exc:
            name = f"gateway migration {step[0]}" if step else "gateway migration lock"
            if attempt >= limits.migration_attempts:
                raise MigrationLockError(
                    f"{name} did not get its lock after {attempt} attempts"
                ) from exc
            delay = migration_backoff(attempt)
            logger.warning("%s waits for a lock; retrying in %.1f s", name, delay)
            await asyncio.sleep(delay)
        except psycopg.Error as exc:
            if not step:
                raise
            reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0][:200]
            raise MigrationError(
                f"gateway migration {step[0]} failed: {reason}; the database is still at "
                f"version {step[1]}"
            ) from exc


async def _take_migration_lock(conn: psycopg.AsyncConnection[Any], limits: DatabaseLimits) -> None:
    """Wait for another replica's migration, at most the migration statement limit."""
    deadline = time.monotonic() + limits.migration_statement_timeout_ms / 1000
    while True:
        cur = await conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        row = await cur.fetchone()
        if row is not None and row[0]:
            return
        if time.monotonic() >= deadline:
            raise errors.LockNotAvailable("gateway migration lock is held elsewhere")
        await asyncio.sleep(0.5)


async def _migrate_once(
    pool: AsyncConnectionPool[Any], limits: DatabaseLimits, step: list[int]
) -> int:
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {}").format(
                sql.Literal(f"{limits.migration_statement_timeout_ms}ms")
            )
        )
        await _take_migration_lock(conn, limits)
        await conn.execute(
            sql.SQL("SET LOCAL lock_timeout = {}").format(
                sql.Literal(f"{limits.migration_lock_timeout_ms}ms")
            )
        )
        await conn.execute("CREATE SCHEMA IF NOT EXISTS gateway")
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS gateway.schema_migrations (
                version    integer PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        result = await conn.execute(
            "SELECT coalesce(max(version), 0) FROM gateway.schema_migrations"
        )
        row = await result.fetchone()
        current = int(row[0]) if row is not None else 0
        start = current
        for version, statement in MIGRATIONS:
            if version <= current:
                continue
            step[:] = [version, start]
            await conn.execute(statement)
            await conn.execute(
                "INSERT INTO gateway.schema_migrations (version) VALUES (%s)", (version,)
            )
            current = version
        return current
