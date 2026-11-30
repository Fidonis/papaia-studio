"""At-least-once export of the governance trail to the SIEM (ADR-0068).

Per tenant, the control plane stores the sequence number of the last trail
event the SIEM acknowledged (``trail_export_positions``). Each scheduler tick
sends the events after it in chain order, in batches of
``PAPAIA_STUDIO_CP_SIEM_BATCH_SIZE``, as JSON (``papaia.trail/1``) to
``PAPAIA_STUDIO_CP_SIEM_URL``. The position moves only after a ``2xx``
answer, so an event is never lost; after a failure the same batch is sent
again, so a receiver deduplicates by ``(tenant, seq)`` (the ``hash`` makes a
repeated event recognisable as identical). Events carry what the trail
stores: pseudonyms, never names.

The backlog (events not yet acknowledged, over all tenants) and the time of
the last acknowledged batch are exposed on ``/metrics``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import TrailEvent, TrailExportPosition

__all__ = ["FORMAT", "SINK", "TrailExportStats", "backlog", "export_trail"]

LOG = logging.getLogger("papaia_studio.control_plane.trail_export")

FORMAT = "papaia.trail/1"
SINK = "siem"
#: Batches per tenant and tick, so one large backlog cannot hold the job.
_MAX_BATCHES_PER_TICK = 20


@dataclass
class TrailExportStats:
    """Values for ``/metrics`` (process-local, updated by the job)."""

    backlog: int = 0
    exported: int = 0
    failures: int = 0
    last_success: float | None = None


class TrailExportError(RuntimeError):
    """The SIEM did not acknowledge a batch; it is sent again next tick."""


def _event(row: TrailEvent) -> dict[str, Any]:
    return {
        "seq": row.seq,
        "id": str(row.id),
        "type": row.event_type,
        "actor": row.actor,
        "occurred_at": row.occurred_at.isoformat(),
        "body": row.body,
        "prev_hash": row.prev_hash,
        "hash": row.hash,
    }


async def _position(session: AsyncSession, tenant: str, now: datetime) -> TrailExportPosition:
    row = (
        await session.execute(
            select(TrailExportPosition)
            .where(TrailExportPosition.tenant_id == tenant, TrailExportPosition.sink == SINK)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        row = TrailExportPosition(tenant_id=tenant, sink=SINK, last_seq=0, updated_at=now)
        session.add(row)
        await session.flush()
    return row


async def backlog(session: AsyncSession) -> int:
    """Trail events no SIEM acknowledged yet, over all tenants."""
    positions = (
        select(TrailExportPosition.tenant_id, TrailExportPosition.last_seq)
        .where(TrailExportPosition.sink == SINK)
        .subquery()
    )
    query = (
        select(func.count())
        .select_from(TrailEvent)
        .outerjoin(positions, positions.c.tenant_id == TrailEvent.tenant_id)
        .where(TrailEvent.seq > func.coalesce(positions.c.last_seq, 0))
    )
    return int((await session.execute(query)).scalar_one())


async def _send(
    http: httpx.AsyncClient, url: str, tenant: str, events: list[dict[str, Any]]
) -> None:
    try:
        response = await http.post(url, json={"format": FORMAT, "tenant": tenant, "events": events})
    except httpx.HTTPError as exc:
        raise TrailExportError(f"SIEM not reachable: {type(exc).__name__}") from exc
    if not response.is_success:
        raise TrailExportError(f"SIEM answered {response.status_code}")


async def export_trail(
    ctx: AppContext,
    session: AsyncSession,
    now: datetime,
    *,
    http: httpx.AsyncClient | None = None,
) -> int:
    """Send unacknowledged events of every tenant; returns the events acknowledged."""
    settings = ctx.settings
    stats = ctx.trail_export
    if settings.siem_url is None:
        return 0
    own = http is None
    client = http or httpx.AsyncClient(
        timeout=settings.siem_timeout_seconds,
        follow_redirects=False,
        verify=settings.siem_tls.context(strict=settings.security_profile.strict),
    )
    sent = 0
    try:
        tenants = (await session.execute(select(TrailEvent.tenant_id).distinct())).scalars().all()
        for tenant in sorted(tenants):
            for _ in range(_MAX_BATCHES_PER_TICK):
                # One transaction per batch: the position moves with the
                # acknowledgement, and a failure rolls back only this batch.
                async with ctx.db.session() as batch:
                    position = await _position(batch, tenant, now)
                    rows = (
                        (
                            await batch.execute(
                                select(TrailEvent)
                                .where(
                                    TrailEvent.tenant_id == tenant,
                                    TrailEvent.seq > position.last_seq,
                                )
                                .order_by(TrailEvent.seq)
                                .limit(settings.siem_batch_size)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    if not rows:
                        break
                    try:
                        await _send(client, settings.siem_url, tenant, [_event(r) for r in rows])
                    except TrailExportError:
                        stats.failures += 1
                        raise
                    position.last_seq = rows[-1].seq
                    position.updated_at = now
                sent += len(rows)
                stats.exported += len(rows)
                stats.last_success = now.timestamp()
    finally:
        try:
            stats.backlog = await backlog(session)
        except Exception:  # noqa: BLE001 - the metric keeps its last value
            LOG.warning("trail export backlog not measured")
        if own:
            await client.aclose()
    return sent
