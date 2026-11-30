"""Aggregated app usage reported to the control plane (GOV-14, WC-04, WC-07).

The control plane needs two numbers per app and day: how many SDK calls were
made and by how many distinct users. They drive the inactivity lifecycle
(``App.last_used_at``) and the works-council usage report (k-anonymous,
``reports/metrics``). Without them every app would look unused and be
archived 90 days after its creation.

Design:

* :class:`UsageTracker` counts calls in memory on the request path
  (no database write per call) and flushes the counters periodically.
* With PostgreSQL the counters are merged into ``gateway.app_usage``
  (``calls = calls + delta``), keyed by the access-log pseudonym, so
  replicas add up and distinct users are counted across replicas. Without a
  database (development) the in-memory counters are reported directly.
* :meth:`UsageTracker.report` sends absolute per-day totals for today and
  yesterday; the control plane's endpoint is idempotent (the latest report
  for a day wins), so repeated or concurrent reports from several replicas
  converge.
* Rows older than :data:`KEEP_DAYS` are deleted after each report: the
  per-pseudonym rows exist only to count distinct users and are not a usage
  history (works-council promise: aggregated usage only).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from psycopg_pool import AsyncConnectionPool

__all__ = ["KEEP_DAYS", "UsageEntry", "UsageSink", "UsageTracker"]

_LOG = logging.getLogger("papaia_studio.gateway.usage")

#: Days of per-pseudonym rows kept for distinct counting (today + yesterday + slack).
KEEP_DAYS = 3

_Key = tuple[str, str, date, str]  # tenant, app_id, day, pseudonym


@dataclass(frozen=True, slots=True)
class UsageEntry:
    """Totals of one app on one day."""

    tenant: str
    app_id: str
    day: date
    calls: int
    distinct_users: int


class UsageSink(Protocol):
    """Receives per-tenant usage totals (the control-plane client)."""

    async def report_usage(self, tenant: str, entries: list[UsageEntry]) -> None:
        """Deliver ``entries`` for ``tenant``; raise on failure."""


class UsageTracker:
    """Counts SDK calls per app, day and user pseudonym."""

    def __init__(
        self,
        pool: AsyncConnectionPool[Any] | None = None,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._pool = pool
        self._clock = clock
        self._pending: dict[_Key, int] = defaultdict(int)
        # Without a database the tracker is its own store.
        self._memory: dict[_Key, int] = defaultdict(int)

    def record(self, *, tenant: str, app_id: str, pseudonym: str) -> None:
        """Count one call (cheap, synchronous, request path)."""
        self._pending[(tenant, app_id, self._clock().date(), pseudonym)] += 1

    async def flush(self) -> None:
        """Merge pending counters into the shared store."""
        if not self._pending:
            return
        pending, self._pending = self._pending, defaultdict(int)
        if self._pool is None:
            for key, calls in pending.items():
                self._memory[key] += calls
            return
        try:
            async with self._pool.connection() as conn, conn.transaction():
                # One statement for all counters: arrays are unnested server-side.
                keys = list(pending)
                await conn.execute(
                    """
                    INSERT INTO gateway.app_usage (tenant_id, app_id, day, user_pseudonym, calls)
                    SELECT * FROM unnest(
                        %s::text[], %s::text[], %s::date[], %s::text[], %s::bigint[]
                    )
                    ON CONFLICT (tenant_id, app_id, day, user_pseudonym)
                    DO UPDATE SET calls = gateway.app_usage.calls + EXCLUDED.calls
                    """,
                    (
                        [k[0] for k in keys],
                        [k[1] for k in keys],
                        [k[2] for k in keys],
                        [k[3] for k in keys],
                        [pending[k] for k in keys],
                    ),
                )
        except Exception:
            # Put the counters back so the next flush retries them.
            for key, calls in pending.items():
                self._pending[key] += calls
            raise

    async def totals(self, since: date) -> list[UsageEntry]:
        """Absolute totals per tenant, app and day from ``since`` on."""
        if self._pool is None:
            calls: dict[tuple[str, str, date], int] = defaultdict(int)
            users: dict[tuple[str, str, date], int] = defaultdict(int)
            for (tenant, app_id, day, _), count in self._memory.items():
                if day >= since:
                    calls[(tenant, app_id, day)] += count
                    users[(tenant, app_id, day)] += 1
            return [UsageEntry(t, a, d, calls[(t, a, d)], users[(t, a, d)]) for t, a, d in calls]
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT tenant_id, app_id, day, sum(calls), count(*)
                FROM gateway.app_usage WHERE day >= %s
                GROUP BY tenant_id, app_id, day
                """,
                (since,),
            )
            rows = await result.fetchall()
        return [UsageEntry(r[0], r[1], r[2], int(r[3]), int(r[4])) for r in rows]

    async def purge(self, before: date) -> None:
        """Delete per-pseudonym rows of days before ``before``."""
        if self._pool is None:
            for key in [k for k in self._memory if k[2] < before]:
                del self._memory[key]
            return
        async with self._pool.connection() as conn:
            await conn.execute("DELETE FROM gateway.app_usage WHERE day < %s", (before,))

    async def report(self, sink: UsageSink) -> int:
        """Flush, send today's and yesterday's totals per tenant, purge; returns entries sent."""
        await self.flush()
        today = self._clock().date()
        entries = await self.totals(today - timedelta(days=1))
        by_tenant: dict[str, list[UsageEntry]] = defaultdict(list)
        for entry in entries:
            by_tenant[entry.tenant].append(entry)
        sent = 0
        for tenant, items in sorted(by_tenant.items()):
            try:
                await sink.report_usage(tenant, items)
            except Exception as exc:  # noqa: BLE001 - one tenant must not block the others
                _LOG.warning(
                    "usage report failed", extra={"tenant": tenant, "error": type(exc).__name__}
                )
                continue
            sent += len(items)
        await self.purge(today - timedelta(days=KEEP_DAYS - 1))
        return sent
