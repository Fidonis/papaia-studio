"""Security events: recording, automatic response and acknowledgement (spec section 7).

Sources:

* the gateway reports denials, bursts of denials, information-flow refusals
  at a sink, bridge observations and anomalies through
  ``POST /internal/v1/tenants/{tenant}/security-events`` - pseudonymous
  actor, never payloads or arguments;
* the control plane raises events itself, for example a problem report
  marked "suspicious".

Every denial produces an event (ADR-0020: never a silent drop), so
administrators see attempted leaks, not only successful calls. Events of
kind ``anomaly.*`` with severity ``high`` or ``critical`` that name an app
trigger the tenant's ``anomaly_response``: notify (always), freeze the app,
or raise an app kill switch that a person must confirm.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, AppOwner, SecurityEvent
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import killswitches
from papaia_studio_control_plane.services.notifications import notify, notify_role
from papaia_studio_control_plane.services.tenant_settings import load_tenant_settings
from papaia_studio_core.policy import KillLevel

__all__ = [
    "SEVERITIES",
    "EventIn",
    "acknowledge",
    "acknowledge_many",
    "record_events",
]

SEVERITIES = ("info", "warn", "high", "critical")
_RESPONDING = frozenset({"high", "critical"})


@dataclass(frozen=True, slots=True)
class EventIn:
    """One event to record (validated by the API model)."""

    occurred_at: datetime
    kind: str
    severity: str
    source: str = "gateway"
    reason_code: str | None = None
    app_id: uuid.UUID | None = None
    release_id: str | None = None
    scope: str | None = None
    data_class: str | None = None
    sink: str | None = None
    actor_pseudonym: str | None = None
    count: int = 1
    details: dict[str, Any] = field(default_factory=dict)


async def _respond(
    ctx: AppContext, session: AsyncSession, tenant: str, event: SecurityEvent, app: App
) -> str:
    settings = await load_tenant_settings(session, tenant)
    owners = sorted(
        set(
            (
                await session.execute(
                    select(AppOwner.sub).where(
                        AppOwner.tenant_id == tenant, AppOwner.app_id == app.id
                    )
                )
            ).scalars()
        )
    )
    for sub in owners:
        await notify(
            session, tenant, sub, "security.anomaly", app_id=app.id, data={"kind": event.kind}
        )
    if app.state in {"killed", "archived"}:
        return "notify"
    if settings.anomaly_response == "freeze":
        from papaia_studio_control_plane.services.apps import set_frozen  # noqa: PLC0415 - cycle

        await set_frozen(ctx, session, app, frozen=True, actor_sub=None, reason="anomaly")
        return "freeze"
    if settings.anomaly_response == "kill":
        await killswitches.activate(
            ctx,
            session,
            tenant,
            KillLevel.APP,
            str(app.id),
            f"Automatic response to {event.kind} ({event.severity})",
            created_by=killswitches.SYSTEM_CREATOR,
            actor_sub=None,
        )
        return "kill"
    return "notify"


async def record_events(
    ctx: AppContext, session: AsyncSession, tenant: str, events: Sequence[EventIn]
) -> list[SecurityEvent]:
    """Store events; run the anomaly response for anomalies about a known app."""
    known = {
        a.id: a
        for a in (await session.execute(select(App).where(App.tenant_id == tenant))).scalars()
    }
    stored: list[SecurityEvent] = []
    notified_security = False
    for item in events:
        app = known.get(item.app_id) if item.app_id is not None else None
        row = SecurityEvent(
            id=uuid.uuid4(),
            tenant_id=tenant,
            occurred_at=item.occurred_at,
            source=item.source,
            kind=item.kind,
            severity=item.severity,
            reason_code=item.reason_code,
            app_id=app.id if app is not None else None,
            release_id=item.release_id,
            scope=item.scope,
            data_class=item.data_class,
            sink=item.sink,
            actor_pseudonym=item.actor_pseudonym,
            count=item.count,
            details=dict(item.details),
        )
        session.add(row)
        await session.flush()
        if item.severity in _RESPONDING:
            if not notified_security:
                await notify_role(
                    session,
                    tenant,
                    Role.KILLSWITCH,
                    "security.event",
                    data={"kind": item.kind, "severity": item.severity},
                )
                notified_security = True
            if app is not None and item.kind.startswith("anomaly."):
                row.response = await _respond(ctx, session, tenant, row, app)
        stored.append(row)
    return stored


async def acknowledge_many(
    ctx: AppContext, session: AsyncSession, actor: Actor, ids: list[uuid.UUID], note: str
) -> list[uuid.UUID]:
    """Acknowledge the open events among ``ids``; each gets its own trail entry."""
    rows = (
        (
            await session.execute(
                select(SecurityEvent)
                .where(
                    SecurityEvent.tenant_id == actor.tenant,
                    SecurityEvent.id.in_(ids),
                    SecurityEvent.acknowledged_at.is_(None),
                )
                .order_by(SecurityEvent.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    now = ctx.clock()
    for row in rows:
        row.acknowledged_by = actor.sub
        row.acknowledged_at = now
        row.ack_note = note
        await ctx.trail.append(
            session,
            tenant=actor.tenant,
            event_type=TrailEventType.SECURITY_EVENT_ACKNOWLEDGED,
            actor_sub=actor.sub,
            now=now,
            subject={"security_event_id": str(row.id)},
            data={"kind": row.kind, "severity": row.severity, "bulk": True},
        )
    return [row.id for row in rows]


async def acknowledge(
    ctx: AppContext, session: AsyncSession, actor: Actor, event_id: uuid.UUID, note: str | None
) -> SecurityEvent:
    """Mark an event as handled (who and when are recorded, also in the trail)."""
    row = (
        await session.execute(
            select(SecurityEvent)
            .where(SecurityEvent.tenant_id == actor.tenant, SecurityEvent.id == event_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("security event")
    if row.acknowledged_at is not None:
        raise conflict("already_acknowledged", "The event is already acknowledged.")
    now = ctx.clock()
    row.acknowledged_by = actor.sub
    row.acknowledged_at = now
    row.ack_note = note
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SECURITY_EVENT_ACKNOWLEDGED,
        actor_sub=actor.sub,
        now=now,
        subject={"security_event_id": str(row.id)},
        data={"kind": row.kind, "severity": row.severity},
    )
    return row
