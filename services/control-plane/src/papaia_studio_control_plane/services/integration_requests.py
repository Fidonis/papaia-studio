""" "Freischaltung anfragen": a request to enable a connection for apps (STU-31-A8, S-26).

The builder offers the action while no connection is enabled for apps. A
request is kept once per person and day and only for people with build right
(nobody else builds, so nobody else needs a connection). Everyone who may
enable connections (platform and connector administrators) sees an open
request as the task "Anbindung für Apps freischalten"; it is open until a
connection becomes active after it. Studio never enables anything itself:
the task leads to the page where administrators decide.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Final

from sqlalchemy import exists, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import Connector, IntegrationRequest, PrincipalRecord
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.build_rights import require_build_right
from papaia_studio_core.observability import current_request_id

__all__ = ["DECIDERS", "OpenRequest", "open_requests", "request_integration"]

#: Roles that enable connections for apps and therefore see the requests.
DECIDERS: Final = (Role.PLATFORM_ADMIN, Role.CONNECTOR_ADMIN)
#: Open requests listed at most (same cap as the task list).
_MAX_OPEN: Final = 200

OpenRequest = tuple[IntegrationRequest, str | None]


async def request_integration(ctx: AppContext, session: AsyncSession, actor: Actor) -> None:
    """File the person's request once per day (``403 STUDIO-BUILD-001`` without build right)."""
    await require_build_right(ctx, session, actor)
    now = ctx.clock()
    day = now.date()
    if await _for_day(session, actor, day) is not None:
        return
    row = IntegrationRequest(
        id=uuid.uuid4(), tenant_id=actor.tenant, sub=actor.sub, day=day, created_at=now
    )
    session.add(row)
    # A concurrent request of the same person and day loses on the unique
    # constraint; the request that won is the one that counts.
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        if await _for_day(session, actor, day) is None:
            raise
        return
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.INTEGRATION_REQUEST_CREATED,
        actor_sub=actor.sub,
        now=now,
        subject={"integration_request_id": str(row.id)},
        data={"day": day.isoformat(), "correlation_id": current_request_id()},
    )


async def _for_day(session: AsyncSession, actor: Actor, day: date) -> IntegrationRequest | None:
    return (
        await session.execute(
            select(IntegrationRequest).where(
                IntegrationRequest.tenant_id == actor.tenant,
                IntegrationRequest.sub == actor.sub,
                IntegrationRequest.day == day,
            )
        )
    ).scalar_one_or_none()


async def open_requests(
    session: AsyncSession, actor: Actor, *, others_only: bool = True
) -> list[OpenRequest]:
    """Open requests with their display name, the newest per person.

    ``others_only`` leaves out the caller's own (platform four-eyes setting on, ADR-0106).

    A request is open while no enabled, active connection of the tenant was
    created or changed after it.
    """
    answered = exists().where(
        Connector.tenant_id == IntegrationRequest.tenant_id,
        Connector.enabled.is_(True),
        Connector.state == "active",
        Connector.updated_at >= IntegrationRequest.created_at,
    )
    rows = (
        await session.execute(
            select(IntegrationRequest, PrincipalRecord.display_name)
            .outerjoin(
                PrincipalRecord,
                (PrincipalRecord.tenant_id == IntegrationRequest.tenant_id)
                & (PrincipalRecord.sub == IntegrationRequest.sub),
            )
            .where(
                IntegrationRequest.tenant_id == actor.tenant,
                IntegrationRequest.sub != actor.sub if others_only else true(),
                ~answered,
            )
            .order_by(IntegrationRequest.day.desc())
            .limit(_MAX_OPEN)
        )
    ).all()
    newest: dict[str, OpenRequest] = {}
    for row, name in rows:
        newest.setdefault(row.sub, (row, name))
    return list(newest.values())
