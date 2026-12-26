"""Reviewer deputies and two-stage review escalation (S2).

Reviews stalled whenever the one qualified reviewer was away. A person may
name deputies per approver role for a period (at most the configured
``deputy_max_days``, ADR-0074). A deputy
gains *no* rights: they decide only if they hold the role and qualification
themselves at decision time, and separation of duties applies to them as to
anyone. What a deputy relation changes is who is asked: a deputy may take
over a review claimed by the person they stand in for, and the escalation
job notifies the deputies first.

Escalation: when a review passes ``due_at`` the deputies of the claiming
reviewer (or, unclaimed, every holder of the required roles) are told; after
``preset.review_fallback.after_working_days`` more working days the preset's
``notify_roles`` are told (``reviews.escalated``). Required roles never
change.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import Review, ReviewerDeputy
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.approval_rules import entries_of
from papaia_studio_control_plane.services.common import add_working_days, lock_apps
from papaia_studio_control_plane.services.notifications import notify, notify_role
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.approvals import alternatives_of

__all__ = ["NAMED", "deputies_of", "is_deputy", "names_of", "run_escalation"]

#: Deputy for approvals a person gives by name or as a member of a group.
NAMED: Final = "named"


async def deputies_of(
    session: AsyncSession, tenant: str, principal_sub: str, roles: list[str], now: datetime
) -> list[str]:
    """Deputies of ``principal_sub`` valid at ``now`` for any of ``roles``."""
    rows = (
        await session.execute(
            select(ReviewerDeputy).where(
                ReviewerDeputy.tenant_id == tenant,
                ReviewerDeputy.principal_sub == principal_sub,
                ReviewerDeputy.valid_from <= now,
                ReviewerDeputy.valid_until > now,
            )
        )
    ).scalars()
    wanted = set(roles)
    return sorted({r.deputy_sub for r in rows if wanted & {str(x) for x in r.roles or []}})


async def is_deputy(  # noqa: PLR0913 - relation facts
    session: AsyncSession,
    tenant: str,
    principal_sub: str,
    deputy_sub: str,
    names: list[str],
    now: datetime,
) -> bool:
    """Whether ``deputy_sub`` stands in for ``principal_sub`` for any of ``names`` at ``now``."""
    return deputy_sub in await deputies_of(session, tenant, principal_sub, names, now)


def names_of(entries: Iterable[Mapping[str, Any]]) -> list[str]:
    """What a deputy relation must name to cover ``entries``: the roles, and ``named``.

    :data:`NAMED` stands for every entry that lists people or groups.
    """
    found = [a for e in entries for a in alternatives_of(e)]
    names = {str(a["id"]) if a["kind"] == "role" else NAMED for a in found}
    return sorted(names)


async def run_escalation(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Job: tell the deputies at the deadline, the fallback roles after the grace period."""
    count = 0
    # The apps first, before a review or the trail (``common.lock_apps``).
    late = select(Review.app_id).where(Review.status == "open", Review.due_at < now)
    await lock_apps(session, (await session.execute(late)).scalars())
    first = (
        (
            await session.execute(
                select(Review).where(
                    Review.status == "open",
                    Review.due_at < now,
                    Review.claimed_by.is_not(None),
                    Review.overdue_notified_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for review in first:
        assert review.claimed_by is not None  # noqa: S101 - filtered above
        for sub in await deputies_of(
            session, review.tenant_id, review.claimed_by, names_of(entries_of(review)), now
        ):
            await notify(
                session,
                review.tenant_id,
                sub,
                "review.overdue_deputy",
                app_id=review.app_id,
                data={"review_id": str(review.id)},
            )
            count += 1
    open_reviews = (
        (
            await session.execute(
                select(Review).where(
                    Review.status == "open", Review.due_at < now, Review.escalated_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    for review in open_reviews:
        preset = await active_preset(ctx, session, review.tenant_id)
        fallback = preset.review_fallback
        if add_working_days(review.due_at, fallback.after_working_days) > now:
            continue
        review.escalated_at = now
        for name in fallback.notify_roles:
            await notify_role(
                session,
                review.tenant_id,
                Role(name),
                "reviews.escalated",
                app_id=review.app_id,
                data={"review_id": str(review.id)},
            )
        await ctx.trail.append(
            session,
            tenant=review.tenant_id,
            event_type=TrailEventType.REVIEW_ESCALATED,
            actor_sub=None,
            now=now,
            subject={"review_id": str(review.id), "app_id": str(review.app_id)},
            data={"roles": list(fallback.notify_roles)},
        )
        count += 1
    return count
