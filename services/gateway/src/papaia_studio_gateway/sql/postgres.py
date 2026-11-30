"""PostgreSQL driver for data views (release 0.1 behaviour plus S5 user context).

Every query runs in its own ``READ ONLY`` transaction with a transaction-local
``statement_timeout`` and reads at most ``max_rows + 1`` rows.

**User context** (``identity: user_context``). In the same transaction and
before the view query, the driver runs::

    SELECT set_config('papaia_studio.user', <user>, true),
           set_config('papaia_studio.groups', <groups as JSON array>, true)

``true`` makes both settings local to the transaction, so a pooled connection
never carries one person's identity into the next person's query. Row-level
security policies on the source read ``current_setting('papaia_studio.user', true)``.

This only protects anything if row-level security actually applies to the
login: a superuser or a role with ``BYPASSRLS`` sees every row. A user-context
source therefore checks its role when it is opened and again inside every
query transaction (one catalog lookup; a pool connection may outlive a role
change), and is refused (:class:`RlsBypassError`) when the role could bypass
the policies. (Owners of a table also bypass its policies unless the table uses
``FORCE ROW LEVEL SECURITY``; the guide explains that the login must not own
the tables.)
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal

from psycopg import AsyncConnection, sql
from psycopg_pool import AsyncConnectionPool

from papaia_studio_gateway.controlplane import DataSourceConfig
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sql import (
    CompiledQuery,
    RlsBypassError,
    SqlDriverError,
    SqlResult,
    UserContext,
)

__all__ = ["PoolFactory", "PostgresDriver", "default_pool_factory"]

#: ``(dsn, max_size)`` to an unopened pool; tests substitute it.
PoolFactory = Callable[[str, int], AsyncConnectionPool[Any]]

_ROLE_CHECK = "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
_READ_CONTEXT = (
    "SELECT current_setting('papaia_studio.user', true), "
    "current_setting('papaia_studio.groups', true)"
)


async def _refuse_changed_context(conn: AsyncConnection[Any], user_context: UserContext) -> None:
    """Refuse the result when the view changed the person's context (RT-06).

    The statement guard refuses ``set_config`` in view SQL; this second line
    re-reads the settings in the same transaction after the rows were read.
    A view that switched the person to somebody else (and did not switch
    back within the same statement) is caught here, and its rows never leave.
    """
    row = await (await conn.execute(_READ_CONTEXT)).fetchone()
    expected = (user_context.user, json.dumps(sorted(user_context.groups or ())))
    if row is None or (row[0], row[1]) != expected:
        raise SqlDriverError("view query changed the person's context")


_SET_CONTEXT = (
    "SELECT set_config('papaia_studio.user', %(user)s, true), "
    "set_config('papaia_studio.groups', %(groups)s, true)"
)


def default_pool_factory(dsn: str, max_size: int) -> AsyncConnectionPool[Any]:
    """An unopened pool with autocommit connections (transactions are explicit)."""
    return AsyncConnectionPool(
        dsn, min_size=0, max_size=max_size, open=False, kwargs={"autocommit": True}
    )


async def _refuse_rls_bypass(conn: AsyncConnection[Any]) -> None:
    """Refuse a login that can bypass row-level security."""
    result = await conn.execute(_ROLE_CHECK)
    row = await result.fetchone()
    if row is None or bool(row[0]) or bool(row[1]):
        raise RlsBypassError("the login can bypass row-level security")


class PostgresDriver:
    """A pool to one PostgreSQL data source."""

    dialect: Literal["postgres", "mssql"] = "postgres"

    def __init__(self, *, pool_factory: PoolFactory = default_pool_factory) -> None:
        self._pool_factory = pool_factory
        self._pool: AsyncConnectionPool[Any] | None = None
        self._user_context = False

    async def open(self, source: DataSourceConfig, secrets: SecretResolver) -> None:
        """Open the pool; a user-context source is verified on its first connection."""
        if source.dsn_ref is None:
            raise SqlDriverError("postgres data source has no DSN reference")
        dsn = secrets.resolve(source.dsn_ref)
        self._user_context = source.identity == "user_context"
        pool = self._pool_factory(dsn, source.pool_max_size)
        try:
            await pool.open(wait=True, timeout=10)
            if self._user_context:
                async with pool.connection(timeout=10) as conn:
                    await _refuse_rls_bypass(conn)
        except RlsBypassError:
            await pool.close()
            raise
        except Exception as exc:
            await pool.close()
            raise SqlDriverError(f"postgres source unavailable: {type(exc).__name__}") from exc
        self._pool = pool

    async def close(self) -> None:
        """Close the pool."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def fetch(
        self,
        query: CompiledQuery,
        *,
        timeout_ms: int,
        max_rows: int,
        user_context: UserContext | None,
    ) -> SqlResult:
        """Run ``query`` read-only, optionally under a person's context."""
        if self._pool is None:
            raise SqlDriverError("driver is not open")
        if self._user_context and user_context is None:
            # A user-context source never runs a query without a person: the
            # policies would see an empty setting and might be written to
            # treat that as "everyone".
            raise SqlDriverError("user-context source queried without a person")
        try:
            async with self._pool.connection() as conn, conn.transaction():
                await conn.execute("SET TRANSACTION READ ONLY")
                await conn.execute(
                    sql.SQL("SET LOCAL statement_timeout = {}").format(sql.Literal(timeout_ms))
                )
                if user_context is not None:
                    await _refuse_rls_bypass(conn)
                    await conn.execute(
                        _SET_CONTEXT,
                        {
                            "user": user_context.user,
                            "groups": json.dumps(sorted(user_context.groups or ())),
                        },
                    )
                result = await conn.execute(sql.SQL(query.text), dict(query.params))
                if result.description is None:
                    raise SqlDriverError("view query returned no result set")
                names = tuple(d.name for d in result.description)
                raw = await result.fetchmany(max_rows + 1)
                if user_context is not None:
                    await _refuse_changed_context(conn, user_context)
        except (SqlDriverError, RlsBypassError):
            raise
        except Exception as exc:
            raise SqlDriverError(f"view query failed: {type(exc).__name__}") from exc
        return SqlResult(names, tuple(tuple(r) for r in raw[:max_rows]), len(raw) > max_rows)
