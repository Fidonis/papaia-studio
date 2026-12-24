"""Periodic jobs with a single leader across replicas.

Every replica runs the scheduler loop, but each tick first takes the
session-level advisory lock ``papaia_studio.scheduler`` with
``pg_try_advisory_lock``; only the holder runs the jobs. This needs no extra
infrastructure (no Redis, no cron container) and survives replica restarts:
the lock is released with the connection.

Each job runs in its own transaction so a failure in one job neither rolls
back nor blocks the others; failures are logged and retried next tick.

The platform catalog has a loop of its own (``CATALOG_JOBS``, lock
``papaia-studio:catalog``, every ``platform_services_poll_seconds``): a new
entry must be offered within 60 s, far below the general interval.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.db import CATALOG_LOCK, JOBS_LOCK
from papaia_studio_control_plane.models import IdempotencyRecord, TrailEvent
from papaia_studio_control_plane.services import (
    deputies,
    flow_requests,
    imports,
    killswitches,
    lifecycle,
    platform_sources,
    studio_notices,
    trail_export,
    works_council_digest,
    works_council_flow,
)

__all__ = ["CATALOG_JOBS", "JOBS", "Scheduler", "catalog_scheduler", "run_jobs_once"]

LOG = logging.getLogger("papaia_studio.control_plane.jobs")

Job = Callable[[AppContext, AsyncSession, datetime], Awaitable[int]]


async def anchor_trails(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Store yesterday's anchor for every tenant with trail events."""
    yesterday = (now - timedelta(days=1)).date()
    tenants = (await session.execute(select(TrailEvent.tenant_id).distinct())).scalars().all()
    stored = 0
    for tenant in tenants:
        if await ctx.trail.anchor_day(session, tenant, yesterday) is not None:
            stored += 1
    return stored


async def purge_idempotency(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Drop idempotency records past their retention."""
    cutoff = now - timedelta(hours=ctx.settings.idempotency_retention_hours)
    result = await session.execute(
        delete(IdempotencyRecord).where(IdempotencyRecord.created_at < cutoff)
    )
    return int(getattr(result, "rowcount", 0) or 0)


#: Ordered: lapses first so recertification and handover see current state.
JOBS: tuple[tuple[str, Job], ...] = (
    ("qualification_lapse", lifecycle.run_qualification_lapse),
    ("handover_expiry", lifecycle.expire_handovers),
    ("recertification", lifecycle.run_recertifications),
    ("inactivity", lifecycle.run_inactivity),
    # Deputies first (claimed reviews), then the existing role notification.
    ("review_escalation", deputies.run_escalation),
    ("review_sla", lifecycle.run_review_sla),
    ("post_review_revert", lifecycle.run_post_review_revert),
    ("killswitch_escalation", killswitches.escalate_unconfirmed),
    ("trail_anchor", anchor_trails),
    ("trail_export", trail_export.export_trail),
    ("idempotency_purge", purge_idempotency),
    ("import_purge", imports.purge_imports),
    # Records of opened shared apps live at most 14 days (ADR-0080).
    ("shared_app_views_purge", studio_notices.purge_views),
    # Runs started from apps and closed enabling requests live 90 days (ADR-0092).
    ("flow_requests_purge", flow_requests.purge),
    ("works_council_deadlines", works_council_flow.run_deadlines),
    # After the deadlines, so a digest shows the states the job just set.
    ("works_council_digest", works_council_digest.run_digest),
)

#: Connections offered by the core's catalog (S-03); off without a file.
CATALOG_JOBS: tuple[tuple[str, Job], ...] = (("platform_catalog_sync", platform_sources.run_sync),)


async def run_jobs_once(
    ctx: AppContext, now: datetime | None = None, jobs: tuple[tuple[str, Job], ...] = JOBS
) -> dict[str, int | None]:
    """Run every job once (``None`` marks a failed job). Used by the loop and tests."""
    when = now or ctx.clock()
    results: dict[str, int | None] = {}
    for name, job in jobs:
        try:
            async with ctx.db.session() as session:
                results[name] = await job(ctx, session, when)
        except Exception:
            LOG.exception("job %s failed", name)
            results[name] = None
    return results


#: How often a replica that is not the job leader tries to become it (C1).
FOLLOWER_RETRY_SECONDS = 30


class Scheduler:
    """Background loop; only the advisory-lock holder executes jobs."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        jobs: tuple[tuple[str, Job], ...] = JOBS,
        lock: str = JOBS_LOCK,
        interval: int | None = None,
    ) -> None:
        self._ctx = ctx
        self._jobs = jobs
        self._lock = lock
        self._interval = interval or ctx.settings.scheduler_interval_seconds
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        """Start the loop on the running event loop."""
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="papaia-studio-scheduler")

    async def stop(self) -> None:
        """Stop the loop and wait for the current tick."""
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def tick(self) -> bool:
        """One tick; returns True when this replica was the leader."""
        async with self._ctx.db.connection() as conn:
            acquired = bool(
                (
                    await conn.execute(
                        text("SELECT pg_try_advisory_lock(hashtextextended(:n, 0))"),
                        {"n": self._lock},
                    )
                ).scalar()
            )
            await conn.commit()
            if not acquired:
                return False
            try:
                await run_jobs_once(self._ctx, jobs=self._jobs)
            finally:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended(:n, 0))"), {"n": self._lock}
                )
                await conn.commit()
        return True

    async def _loop(self) -> None:
        interval = self._interval
        while not self._stop.is_set():
            leader = False
            try:
                # No background work while behind the erasure journal (§4.9 (2));
                # a provisional result is checked again when the kit asks.
                erasure = self._ctx.erasure
                if erasure is not None:
                    await erasure.check_if_due(self._ctx)
                if erasure is None or erasure.gate.background_allowed():
                    leader = await self.tick()
            except Exception:
                LOG.exception("scheduler tick failed")
            # Followers retry every 30 s (C1): fast enough to take over, cheap.
            wait = interval if leader else max(interval, FOLLOWER_RETRY_SECONDS)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=wait)


def catalog_scheduler(ctx: AppContext) -> Scheduler:
    """The loop that reads the platform catalog every ``platform_services_poll_seconds``."""
    return Scheduler(
        ctx,
        jobs=CATALOG_JOBS,
        lock=CATALOG_LOCK,
        interval=ctx.settings.platform_services_poll_seconds,
    )
