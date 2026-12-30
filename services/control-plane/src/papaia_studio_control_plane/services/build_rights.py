"""Build right for handovers from papaia Data and "Baurecht anfragen" (S-15 Nr. 2, RE-77).

The build right is the right to create a private app (author action
``build_private`` under the active preset). Data checks it before it offers
"Dashboard in Studio bauen"; Studio checks it again before it stores a
handover or opens its landing page, so a person without it never leaves an
orphan behind: the refusal is ``403 STUDIO-BUILD-001`` and nothing is written.

A build request is kept once per person and day. Every person with the
administrator role sees open requests as tasks; a request closes as soon as
its person can build. Roles are assigned only in the Manager (PLT-77), so the
task links there and Studio never grants anything itself.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Final, Literal

from sqlalchemy import select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import BuildRequest, PrincipalRecord
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.observability import current_request_id
from papaia_studio_core.qualification import (
    AuthorAction,
    AuthorActionKind,
    authorize_author_action,
)

__all__ = [
    "BUILD_RIGHT_CODE",
    "OpenRequest",
    "close_open",
    "has_build_right",
    "open_requests",
    "request_build_right",
    "require_build_right",
]

#: A person without build right (S-27; Data reads ``code``).
BUILD_RIGHT_CODE: Final = "STUDIO-BUILD-001"
#: Open requests listed at most (same cap as the task list).
_MAX_OPEN: Final = 200

OpenRequest = tuple[BuildRequest, str | None]


async def has_build_right(ctx: AppContext, session: AsyncSession, actor: Actor) -> bool:
    """Whether the person may create a private app now."""
    preset = await active_preset(ctx, session, actor.tenant)
    decision = authorize_author_action(
        actor.principal,
        AuthorAction(AuthorActionKind.BUILD_PRIVATE),
        preset.author_context(ctx.clock()),
    )
    return decision.allow


async def require_build_right(ctx: AppContext, session: AsyncSession, actor: Actor) -> None:
    """Raise ``403 STUDIO-BUILD-001`` unless the person may build; nothing is written."""
    if not await has_build_right(ctx, session, actor):
        raise ProblemError(
            403,
            BUILD_RIGHT_CODE,
            "You may not build apps in Studio yet; nothing was stored.",
            extra={"error": "forbidden_or_not_found"},
        )


async def _trail(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    row: BuildRequest,
    event: TrailEventType,
) -> None:
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=event,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"build_request_id": str(row.id)},
        data={"day": row.day.isoformat(), "correlation_id": current_request_id()},
    )


async def request_build_right(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> Literal["requested", "not_needed"]:
    """File the person's request once per day; ``not_needed`` when they can build already."""
    if await has_build_right(ctx, session, actor):
        return "not_needed"
    now = ctx.clock()
    day = now.date()
    found = await _for_day(session, actor, day)
    if found is not None:
        return "requested"
    row = BuildRequest(
        id=uuid.uuid4(), tenant_id=actor.tenant, sub=actor.sub, day=day, state="open"
    )
    session.add(row)
    # A concurrent request of the same person and day loses on the unique
    # constraint; the nested transaction keeps the request's one usable.
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        if await _for_day(session, actor, day) is None:
            raise
        return "requested"
    await _trail(ctx, session, actor, row, TrailEventType.BUILD_REQUEST_CREATED)
    return "requested"


async def _for_day(session: AsyncSession, actor: Actor, day: date) -> BuildRequest | None:
    return (
        await session.execute(
            select(BuildRequest).where(
                BuildRequest.tenant_id == actor.tenant,
                BuildRequest.sub == actor.sub,
                BuildRequest.day == day,
            )
        )
    ).scalar_one_or_none()


async def close_open(ctx: AppContext, session: AsyncSession, actor: Actor) -> None:
    """Close the person's open requests: they can build now (called after a passed check)."""
    now: datetime = ctx.clock()
    closed = (
        (
            await session.execute(
                update(BuildRequest)
                .where(
                    BuildRequest.tenant_id == actor.tenant,
                    BuildRequest.sub == actor.sub,
                    BuildRequest.state == "open",
                )
                .values(state="closed", closed_at=now)
                .returning(BuildRequest)
            )
        )
        .scalars()
        .all()
    )
    for row in closed:
        await _trail(ctx, session, actor, row, TrailEventType.BUILD_REQUEST_CLOSED)


async def open_requests(
    session: AsyncSession, actor: Actor, *, others_only: bool = True
) -> list[OpenRequest]:
    """Open requests with their display name, newest per person first.

    ``others_only`` leaves out the caller's own (platform four-eyes setting on, ADR-0106).
    """
    rows = (
        await session.execute(
            select(BuildRequest, PrincipalRecord.display_name)
            .outerjoin(
                PrincipalRecord,
                (PrincipalRecord.tenant_id == BuildRequest.tenant_id)
                & (PrincipalRecord.sub == BuildRequest.sub),
            )
            .where(
                BuildRequest.tenant_id == actor.tenant,
                BuildRequest.state == "open",
                BuildRequest.sub != actor.sub if others_only else true(),
            )
            .order_by(BuildRequest.day.desc())
            .limit(_MAX_OPEN)
        )
    ).all()
    newest: dict[str, OpenRequest] = {}
    for row, name in rows:
        newest.setdefault(row.sub, (row, name))
    return list(newest.values())
