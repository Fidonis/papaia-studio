"""Reviewer deputies and the review capacity metric (S2).

``/me/deputies`` lets a reviewer name stand-ins per approver role;
``/me/deputies/candidates`` lists the people the caller may choose (UI-14), so
nobody has to know an identity provider's account id. The
capacity metric shows administrators per tier how many reviews are open or
overdue and whether a role has no or only one holder - aggregates only, never
per-person figures (works-council rule).
"""

from __future__ import annotations

import statistics
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import PrincipalRecord, Review, ReviewerDeputy
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import approval_rules
from papaia_studio_control_plane.services.deputies import NAMED
from papaia_studio_core.approvals import alternatives_of

__all__ = ["admin_router", "router"]

router = APIRouter(prefix="/me/deputies", tags=["people"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])
#: ``named``: approvals given by name or as a member of a group (ADR-0109).
ApproverName = Literal["team_reviewer", "data_owner", "iso", "dpo", "works_council", "named"]
_APPROVER_ROLES: tuple[str, ...] = ("team_reviewer", "data_owner", "iso", "dpo", "works_council")
_MAX_CANDIDATES = 500
_OVERDUE_SHARE = 0.25


class DeputyIn(BaseModel):
    """A stand-in for some approver roles during a period."""

    model_config = ConfigDict(extra="forbid")

    deputy_sub: Annotated[str, Field(min_length=1, max_length=255)]
    roles: list[ApproverName] = Field(min_length=1, max_length=6)
    valid_from: datetime
    valid_until: datetime


class DeputyOut(BaseModel):
    """A deputy entry."""

    id: uuid.UUID
    deputy: dict[str, str | None]
    roles: list[str]
    valid_from: datetime
    valid_until: datetime


class DeputyCandidateOut(BaseModel):
    """A person who can stand in for at least one of the caller's approver roles."""

    sub: str
    display_name: str | None
    roles: list[str]


async def _names(session: SessionDep, tenant: str, subs: list[str]) -> dict[str, str | None]:
    rows = await session.execute(
        select(PrincipalRecord.sub, PrincipalRecord.display_name).where(
            PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub.in_(subs)
        )
    )
    return {sub: name for sub, name in rows.all()} if subs else {}


@router.get("", response_model=list[DeputyOut])
async def list_deputies(session: SessionDep, actor: ActorDep) -> list[DeputyOut]:
    """The caller's deputies."""
    rows = (
        (
            await session.execute(
                select(ReviewerDeputy)
                .where(
                    ReviewerDeputy.tenant_id == actor.tenant,
                    ReviewerDeputy.principal_sub == actor.sub,
                )
                .order_by(ReviewerDeputy.valid_from)
            )
        )
        .scalars()
        .all()
    )
    names = await _names(session, actor.tenant, [r.deputy_sub for r in rows])
    return [
        DeputyOut(
            id=r.id,
            deputy={"sub": r.deputy_sub, "display_name": names.get(r.deputy_sub)},
            roles=[str(x) for x in r.roles],
            valid_from=r.valid_from,
            valid_until=r.valid_until,
        )
        for r in rows
    ]


@router.get("/candidates", response_model=list[DeputyCandidateOut])
async def deputy_candidates(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[DeputyCandidateOut]:
    """Active personal accounts holding an approver role the caller holds.

    Only roles the caller holds are considered, so the list shows nobody to a
    person without a review role, and ``roles`` names only those shared roles,
    never the rest of a person's roles. ``named`` stands for people who may
    decide an entry of the approval rules that the caller may decide too, by
    name or through a group.
    """
    mine = {r for r in _APPROVER_ROLES if r in actor.principal.roles}
    named = await approval_rules.named_with(ctx, session, actor)
    if not mine and not named:
        return []
    rows = (
        (
            await session.execute(
                select(PrincipalRecord).where(
                    PrincipalRecord.tenant_id == actor.tenant,
                    PrincipalRecord.active.is_(True),
                    PrincipalRecord.account_type == "personal",
                    PrincipalRecord.sub != actor.sub,
                )
            )
        )
        .scalars()
        .all()
    )
    out: list[DeputyCandidateOut] = []
    for record in rows:
        shared = sorted(mine & {str(r) for r in record.roles or []})
        if record.sub in named:
            shared.append(NAMED)
        if shared:
            out.append(
                DeputyCandidateOut(sub=record.sub, display_name=record.display_name, roles=shared)
            )
    out.sort(key=lambda c: ((c.display_name or c.sub).casefold(), c.sub))
    return out[:_MAX_CANDIDATES]


@router.post("", response_model=DeputyOut, status_code=status.HTTP_201_CREATED)
async def add_deputy(
    body: DeputyIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> DeputyOut:
    """Name a deputy; they must hold every role themselves (``422 deputy_not_qualified``).

    The period may last at most ``deputy_max_days`` (``PAPAIA_DEPUTY_MAX_DAYS``,
    default 90 days); a longer one answers ``422 deputy_period_invalid``.

    An account id that names no active person answers ``422 deputy_unknown``.
    """
    if body.deputy_sub == actor.sub:
        raise unprocessable("deputy_invalid", "You cannot be your own deputy.")
    # The longest period is a customer setting shared with papaia-flow (ADR-0074);
    # it is checked here, when an entry is named, and never shortens older entries.
    days = ctx.settings.deputy_max_days
    if body.valid_until <= body.valid_from or body.valid_until - body.valid_from > timedelta(
        days=days
    ):
        raise unprocessable("deputy_period_invalid", f"The period must be 1 second to {days} days.")
    record = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == actor.tenant,
                PrincipalRecord.sub == body.deputy_sub,
                PrincipalRecord.active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if record is None:
        raise unprocessable("deputy_unknown", "No active person has this account id.")
    held = {str(r) for r in record.roles or []}
    if NAMED in body.roles and body.deputy_sub in await approval_rules.named_with(
        ctx, session, actor
    ):
        held.add(NAMED)
    if not set(body.roles) <= held:
        raise unprocessable(
            "deputy_not_qualified", "The deputy does not hold every one of these roles."
        )
    row = ReviewerDeputy(
        tenant_id=actor.tenant,
        principal_sub=actor.sub,
        deputy_sub=body.deputy_sub,
        roles=sorted(set(body.roles)),
        valid_from=body.valid_from,
        valid_until=body.valid_until,
        created_at=ctx.clock(),
    )
    session.add(row)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.DEPUTY_ADDED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"deputy_id": str(row.id)},
        # Pseudonymised like the actor: the trail names nobody (works-council rule).
        data={
            "deputy": await ctx.trail.pseudonymize(session, actor.tenant, body.deputy_sub),
            "roles": row.roles,
        },
    )
    return DeputyOut(
        id=row.id,
        deputy={"sub": row.deputy_sub, "display_name": record.display_name},
        roles=list(row.roles),
        valid_from=row.valid_from,
        valid_until=row.valid_until,
    )


@router.delete("/{deputy_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def remove_deputy(
    deputy_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> Response:
    """Remove one of the caller's deputies."""
    row = (
        await session.execute(
            select(ReviewerDeputy).where(
                ReviewerDeputy.tenant_id == actor.tenant,
                ReviewerDeputy.principal_sub == actor.sub,
                ReviewerDeputy.id == deputy_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("deputy")
    await session.delete(row)
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.DEPUTY_REMOVED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"deputy_id": str(deputy_id)},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class TierCapacity(BaseModel):
    """Aggregated review load of one tier."""

    tier: str
    open: int
    overdue: int
    median_hours_to_decision_90d: float | None
    role_holders: int
    holders_with_deputy: int


class ReviewerCapacityOut(BaseModel):
    """Capacity per tier and warnings (aggregates only)."""

    per_tier: list[TierCapacity]
    warnings: list[Literal["no_holder", "single_holder", "overdue_share_high"]]


@admin_router.get("/reviewer-capacity", response_model=ReviewerCapacityOut)
async def reviewer_capacity(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ReviewerCapacityOut:
    """Open and overdue reviews, decision time and staffing per tier."""
    actor.require_role(Role.PLATFORM_ADMIN, *COMPLIANCE_READERS)
    now = ctx.clock()
    reviews = (
        (
            await session.execute(
                select(Review).where(
                    Review.tenant_id == actor.tenant,
                    (Review.status == "open") | (Review.created_at >= now - timedelta(days=90)),
                )
            )
        )
        .scalars()
        .all()
    )
    holders = (
        await session.execute(
            select(PrincipalRecord.sub, PrincipalRecord.roles).where(
                PrincipalRecord.tenant_id == actor.tenant, PrincipalRecord.active.is_(True)
            )
        )
    ).all()
    deputies = (
        (
            await session.execute(
                select(ReviewerDeputy.principal_sub).where(
                    ReviewerDeputy.tenant_id == actor.tenant,
                    ReviewerDeputy.valid_from <= now,
                    ReviewerDeputy.valid_until > now,
                )
            )
        )
        .scalars()
        .all()
    )
    with_deputy = set(deputies)
    per_tier: list[TierCapacity] = []
    warnings: set[str] = set()
    for tier in ("T", "H", "K"):
        rows = [r for r in reviews if r.tier == tier]
        found = {
            (str(a["kind"]), str(a["id"]))
            for r in rows
            for e in approval_rules.entries_of(r)
            for a in alternatives_of(e)
        } or ({("role", "team_reviewer")} if tier == "T" else set())
        roles = {ident for kind, ident in found if kind == "role"}
        # Realms that still map the legacy name ``reviewer`` review team apps (F12).
        wanted = roles | ({"reviewer"} if "team_reviewer" in roles else set())
        subs = {sub for sub, held in holders if wanted & {str(x) for x in held or []}}
        subs |= {sub for sub, _ in holders if ("person", sub) in found}
        for kind, ident in found:
            if kind == "group":
                subs |= await approval_rules.members(ctx, session, actor.tenant, ident)
        open_rows = [r for r in rows if r.status == "open"]
        overdue = [r for r in open_rows if r.due_at < now]
        hours = [
            (r.closed_at - r.created_at).total_seconds() / 3600
            for r in rows
            if r.closed_at is not None and r.created_at >= now - timedelta(days=90)
        ]
        if found and not subs:
            warnings.add("no_holder")
        elif len(subs) == 1:
            warnings.add("single_holder")
        if open_rows and len(overdue) / len(open_rows) > _OVERDUE_SHARE:
            warnings.add("overdue_share_high")
        per_tier.append(
            TierCapacity(
                tier=tier,
                open=len(open_rows),
                overdue=len(overdue),
                median_hours_to_decision_90d=round(statistics.median(hours), 1) if hours else None,
                role_holders=len(subs),
                holders_with_deputy=len(subs & with_deputy),
            )
        )
    return ReviewerCapacityOut(per_tier=per_tier, warnings=sorted(warnings))  # type: ignore[arg-type]
