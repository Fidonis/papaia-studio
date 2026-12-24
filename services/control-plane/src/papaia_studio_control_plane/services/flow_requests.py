"""Enabling requests for Flow processes and the runs people started (ADR-0092).

**Requests.** An author asks to enable a process for apps; the gateway checks
with Flow that the person may start it and takes the title from Flow. There is
one open request per workflow and tenant, whoever asks again. It closes when a
start target for the workflow is in force, which needs the second person every
target needs, when an administrator declines it, or after 90 days without an
answer. The person who asked reads the last answer at the building block.

**Runs.** For the list "my requests" Studio keeps which run a person started
from which app and target, for 90 days. What a run is about and what became of
it stays in Flow.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    ConfigDocument,
    FlowEnableRequest,
    FlowRunStart,
    PrincipalRecord,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.build_rights import require_build_right
from papaia_studio_core.observability import current_request_id

__all__ = [
    "DECIDERS",
    "RETENTION",
    "VIEWERS",
    "DeclinedRequest",
    "OpenEnableRequest",
    "close_fulfilled",
    "decline",
    "declined_for",
    "enable_requests_by_id",
    "enable_requests_of",
    "erase_runs",
    "open_enable_requests",
    "purge",
    "record_run",
    "request_enabling",
    "requested_workflows",
    "runs_by_id",
    "runs_for_app",
    "runs_of",
]

#: Roles that decide enabling requests and get them as a task: only platform
#: administrators may propose and approve the start target that answers one.
DECIDERS: Final = (Role.PLATFORM_ADMIN,)
#: Roles that see the open requests.
VIEWERS: Final = (*DECIDERS, Role.CONNECTOR_ADMIN)
#: How long a started run and a closed request are kept, and how long a request stays open.
RETENTION: Final = timedelta(days=90)
#: Runs of one app and target a person gets at most.
MAX_RUNS: Final = 20
_MAX_OPEN: Final = 200


@dataclass(frozen=True, slots=True)
class OpenEnableRequest:
    """One open request to enable a Flow process for apps."""

    id: uuid.UUID
    workflow: str
    title: str
    #: Display name of the person who asked, if the directory knows one.
    requested_by: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DeclinedRequest:
    """The answer to a person's own request, as the building block shows it."""

    workflow: str
    closed_at: datetime
    reason: str | None
    #: Nobody answered within :data:`RETENTION`.
    expired: bool


# -- enabling requests -------------------------------------------------------------


async def _enabled(session: AsyncSession, tenant: str) -> set[str]:
    """Workflows with a start target in force."""
    specs = (
        await session.execute(
            select(ConfigDocument.spec).where(
                ConfigDocument.tenant_id == tenant, ConfigDocument.collection == "egress-targets"
            )
        )
    ).scalars()
    return {
        str(spec["workflow"])
        for spec in specs
        if spec.get("channel") == "flow" and spec.get("mode") == "start" and spec.get("workflow")
    }


async def _trail(
    ctx: AppContext,
    session: AsyncSession,
    row: FlowEnableRequest,
    event: TrailEventType,
    *,
    actor_sub: str | None,
    now: datetime,
) -> None:
    await ctx.trail.append(
        session,
        tenant=row.tenant_id,
        event_type=event,
        actor_sub=actor_sub,
        now=now,
        subject={"flow_enable_request_id": str(row.id)},
        data={"workflow": row.workflow, "correlation_id": current_request_id()},
    )


async def request_enabling(
    ctx: AppContext, session: AsyncSession, actor: Actor, *, workflow: str, title: str
) -> None:
    """File the request unless one is open (``403 STUDIO-BUILD-001`` without build right)."""
    await require_build_right(ctx, session, actor)
    if workflow in await _enabled(session, actor.tenant):
        raise conflict("already_enabled", "A start target for this workflow is in force.")
    now = ctx.clock()
    # The partial unique index decides between two people asking at the same time.
    created = (
        await session.execute(
            insert(FlowEnableRequest)
            .values(
                id=uuid.uuid4(),
                tenant_id=actor.tenant,
                workflow=workflow,
                title=title,
                sub=actor.sub,
                state="open",
                created_at=now,
            )
            .on_conflict_do_nothing()
            .returning(FlowEnableRequest)
        )
    ).scalar_one_or_none()
    if created is not None:
        await _trail(
            ctx,
            session,
            created,
            TrailEventType.FLOW_ENABLE_REQUESTED,
            actor_sub=actor.sub,
            now=now,
        )


async def _open_rows(
    session: AsyncSession, tenant: str
) -> list[tuple[FlowEnableRequest, str | None]]:
    enabled = await _enabled(session, tenant)
    query = (
        select(FlowEnableRequest, PrincipalRecord.display_name)
        .outerjoin(
            PrincipalRecord,
            (PrincipalRecord.tenant_id == FlowEnableRequest.tenant_id)
            & (PrincipalRecord.sub == FlowEnableRequest.sub),
        )
        .where(FlowEnableRequest.tenant_id == tenant, FlowEnableRequest.state == "open")
        .order_by(FlowEnableRequest.created_at.desc(), FlowEnableRequest.id)
        .limit(_MAX_OPEN)
    )
    if enabled:
        query = query.where(FlowEnableRequest.workflow.not_in(sorted(enabled)))
    return [(row, name) for row, name in (await session.execute(query)).all()]


async def requested_workflows(session: AsyncSession, tenant: str) -> list[str]:
    """Workflows with an open request, without who asked."""
    return sorted({row.workflow for row, _ in await _open_rows(session, tenant)})


async def declined_for(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> list[DeclinedRequest]:
    """The person's own requests whose last answer was no, newest first."""
    rows = (
        await session.execute(
            select(FlowEnableRequest)
            .where(
                FlowEnableRequest.tenant_id == actor.tenant,
                FlowEnableRequest.sub == actor.sub,
                FlowEnableRequest.closed_at >= ctx.clock() - RETENTION,
            )
            .order_by(FlowEnableRequest.closed_at.desc(), FlowEnableRequest.id)
            .limit(_MAX_OPEN)
        )
    ).scalars()
    last: dict[str, FlowEnableRequest] = {}
    for row in rows:
        last.setdefault(row.workflow, row)
    return [
        DeclinedRequest(row.workflow, row.closed_at, row.reason, expired=row.closed_by is None)
        for row in last.values()
        if row.state == "declined" and row.closed_at is not None
    ]


async def enable_requests_of(session: AsyncSession, tenant: str, sub: str) -> list[dict[str, Any]]:
    """Every enabling request a person made, newest first (data export)."""
    return await _enable_requests(session, tenant, FlowEnableRequest.sub == sub)


async def enable_requests_by_id(
    session: AsyncSession, tenant: str, ids: Sequence[uuid.UUID]
) -> list[dict[str, Any]]:
    """The enabling requests a subject search found (Art. 15 copy), newest first."""
    return await _enable_requests(session, tenant, FlowEnableRequest.id.in_(ids))


async def _enable_requests(
    session: AsyncSession, tenant: str, which: ColumnElement[bool]
) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(FlowEnableRequest)
        .where(FlowEnableRequest.tenant_id == tenant, which)
        .order_by(FlowEnableRequest.created_at.desc(), FlowEnableRequest.id)
    )
    return [
        {
            "workflow": row.workflow,
            "title": row.title,
            "state": row.state,
            "created_at": row.created_at.isoformat(),
            "closed_at": None if row.closed_at is None else row.closed_at.isoformat(),
            "reason": row.reason,
        }
        for row in rows.scalars()
    ]


async def open_enable_requests(session: AsyncSession, actor: Actor) -> list[OpenEnableRequest]:
    """Open requests for people who may see them, newest first; empty for everyone else."""
    if not actor.has_role(*VIEWERS):
        return []
    return [
        OpenEnableRequest(row.id, row.workflow, row.title, name, row.created_at)
        for row, name in await _open_rows(session, actor.tenant)
    ]


async def decline(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    request_id: uuid.UUID,
    reason: str | None = None,
) -> None:
    """Close an open request without enabling the process (platform administrators only).

    ``reason`` is for the person who asked; it stays out of the governance trail.
    """
    actor.require_role(*DECIDERS)
    now = ctx.clock()
    row = (
        await session.execute(
            update(FlowEnableRequest)
            .where(
                FlowEnableRequest.tenant_id == actor.tenant,
                FlowEnableRequest.id == request_id,
                FlowEnableRequest.state == "open",
            )
            .values(
                state="declined",
                closed_at=now,
                closed_by=actor.sub,
                reason=(reason or "").strip() or None,
            )
            .returning(FlowEnableRequest)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("enabling request")
    await _trail(
        ctx, session, row, TrailEventType.FLOW_ENABLE_DECLINED, actor_sub=actor.sub, now=now
    )


async def close_fulfilled(
    ctx: AppContext, session: AsyncSession, tenant: str, actor_sub: str | None, now: datetime
) -> int:
    """Close the requests whose workflow has a start target in force."""
    enabled = await _enabled(session, tenant)
    if not enabled:
        return 0
    rows: Sequence[FlowEnableRequest] = (
        (
            await session.execute(
                update(FlowEnableRequest)
                .where(
                    FlowEnableRequest.tenant_id == tenant,
                    FlowEnableRequest.state == "open",
                    FlowEnableRequest.workflow.in_(sorted(enabled)),
                )
                .values(state="fulfilled", closed_at=now, closed_by=actor_sub)
                .returning(FlowEnableRequest)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        await _trail(
            ctx, session, row, TrailEventType.FLOW_ENABLE_FULFILLED, actor_sub=actor_sub, now=now
        )
    return len(rows)


# -- started runs --------------------------------------------------------------------


async def record_run(  # noqa: PLR0913 - the facts of one start
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    app_id: uuid.UUID,
    target: str,
    run_id: str,
) -> None:
    """Keep a started run for the person (the same run twice is one entry)."""
    known = await session.execute(
        select(App.id).where(App.tenant_id == actor.tenant, App.id == app_id)
    )
    if known.scalar_one_or_none() is None:
        raise not_found("app")
    await session.execute(
        insert(FlowRunStart)
        .values(
            id=uuid.uuid4(),
            tenant_id=actor.tenant,
            sub=actor.sub,
            app_id=app_id,
            target=target,
            run_id=run_id,
            started_at=ctx.clock(),
        )
        .on_conflict_do_nothing()
    )


async def runs_for_app(
    ctx: AppContext, session: AsyncSession, actor: Actor, *, app_id: uuid.UUID, target: str
) -> list[FlowRunStart]:
    """The person's own runs of one app and target within the retention, newest first."""
    return list(
        (
            await session.execute(
                select(FlowRunStart)
                .where(
                    FlowRunStart.tenant_id == actor.tenant,
                    FlowRunStart.sub == actor.sub,
                    FlowRunStart.app_id == app_id,
                    FlowRunStart.target == target,
                    FlowRunStart.started_at >= ctx.clock() - RETENTION,
                )
                .order_by(FlowRunStart.started_at.desc(), FlowRunStart.id)
                .limit(MAX_RUNS)
            )
        ).scalars()
    )


async def runs_of(session: AsyncSession, tenant: str, sub: str) -> list[dict[str, Any]]:
    """Every run a person started from apps, newest first (data export).

    ``{run_id, app, app_id, target, started_at}``; ``app`` is the current name.
    """
    return await _runs(session, tenant, FlowRunStart.sub == sub)


async def runs_by_id(
    session: AsyncSession, tenant: str, ids: Sequence[uuid.UUID]
) -> list[dict[str, Any]]:
    """The started runs a subject search found (Art. 15 copy), newest first."""
    return await _runs(session, tenant, FlowRunStart.id.in_(ids))


async def _runs(
    session: AsyncSession, tenant: str, which: ColumnElement[bool]
) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(FlowRunStart, App.name)
        .join(App, App.id == FlowRunStart.app_id)
        .where(FlowRunStart.tenant_id == tenant, which)
        .order_by(FlowRunStart.started_at.desc(), FlowRunStart.id)
    )
    return [
        {
            "run_id": run.run_id,
            "app": name,
            "app_id": str(run.app_id),
            "target": run.target,
            "started_at": run.started_at.isoformat(),
        }
        for run, name in rows.all()
    ]


async def erase_runs(session: AsyncSession, tenant: str, sub: str) -> int:
    """Delete the runs a person started from apps; returns how many.

    The runs themselves are Flow's records and stay there.
    """
    erased = await session.execute(
        delete(FlowRunStart)
        .where(FlowRunStart.tenant_id == tenant, FlowRunStart.sub == sub)
        .returning(FlowRunStart.id)
    )
    return len(erased.scalars().all())


async def _expire(ctx: AppContext, session: AsyncSession, now: datetime) -> None:
    """Close the requests nobody answered within :data:`RETENTION`."""
    rows = (
        (
            await session.execute(
                update(FlowEnableRequest)
                .where(
                    FlowEnableRequest.state == "open",
                    FlowEnableRequest.created_at < now - RETENTION,
                )
                .values(state="declined", closed_at=now, closed_by=None)
                .returning(FlowEnableRequest)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        await _trail(
            ctx, session, row, TrailEventType.FLOW_ENABLE_DECLINED, actor_sub=None, now=now
        )


async def purge(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Close fulfilled and unanswered requests, then drop what is past 90 days."""
    tenants = await session.execute(
        select(FlowEnableRequest.tenant_id).where(FlowEnableRequest.state == "open").distinct()
    )
    for tenant in tenants.scalars().all():
        await close_fulfilled(ctx, session, tenant, None, now)
    await _expire(ctx, session, now)
    cutoff = now - RETENTION
    runs = await session.execute(
        delete(FlowRunStart).where(FlowRunStart.started_at < cutoff).returning(FlowRunStart.id)
    )
    closed = await session.execute(
        delete(FlowEnableRequest)
        .where(FlowEnableRequest.closed_at < cutoff)
        .returning(FlowEnableRequest.id)
    )
    return len(runs.scalars().all()) + len(closed.scalars().all())
