"""What the people responsible for an app may know about a version's way to release.

Their own page has to answer three questions the review page answers only for
reviewers: who still has to approve, what a reviewer asked for or refused, and
whether the works council holds the version and why. The answers name roles and
reasons, never the person who decided (ADR-0065, ADR-0048).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.api.schemas import (
    ApprovalEntryOut,
    ReleaseDecisionOut,
    ReleaseReviewOut,
    ReleaseWorksCouncilOut,
)
from papaia_studio_control_plane.models import (
    Release,
    Review,
    ReviewDecision,
    WcFeedItem,
    WcObjection,
)
from papaia_studio_control_plane.services import works_council
from papaia_studio_control_plane.services.approval_rules import entries_of, entries_out

#: Statuses of a version that never goes live; nothing holds it any more.
_ENDED = frozenset(works_council.ENDED_RELEASE)

__all__ = ["review_states", "works_council_states"]

#: Decisions whose reason is meant for the author; a comment on an approval is not.
_FOR_AUTHOR = frozenset({"reject", "changes"})


async def review_states(
    session: AsyncSession, tenant: str, releases: Sequence[Release]
) -> dict[uuid.UUID, ReleaseReviewOut]:
    """The latest review of each release, with its decisions by role."""
    if not releases:
        return {}
    reviews = {
        review.release_id: review
        for review in (
            await session.execute(
                select(Review)
                .where(
                    Review.tenant_id == tenant,
                    Review.release_id.in_([r.id for r in releases]),
                )
                .order_by(Review.created_at)
            )
        ).scalars()
    }
    decisions: dict[uuid.UUID, list[ReleaseDecisionOut]] = {}
    if reviews:
        rows = await session.execute(
            select(ReviewDecision)
            .join(Review, Review.id == ReviewDecision.review_id)
            .where(
                ReviewDecision.tenant_id == tenant,
                ReviewDecision.review_id.in_([r.id for r in reviews.values()]),
                ReviewDecision.round == Review.round,
            )
            .order_by(ReviewDecision.created_at)
        )
        for row in rows.scalars():
            decisions.setdefault(row.review_id, []).append(
                ReleaseDecisionOut(
                    role=row.role,
                    self_approval=row.self_approval,
                    decision=row.decision,
                    created_at=row.created_at,
                    reason=row.reason if row.decision in _FOR_AUTHOR else None,
                )
            )
    return {
        release_id: ReleaseReviewOut(
            status=review.status,
            required_roles=list(review.required_roles),
            entries=[ApprovalEntryOut.model_validate(e) for e in entries_out(entries_of(review))],
            due_at=review.due_at,
            decisions=decisions.get(review.id, []),
        )
        for release_id, review in reviews.items()
    }


async def works_council_states(
    session: AsyncSession, tenant: str, releases: Sequence[Release]
) -> dict[uuid.UUID, ReleaseWorksCouncilOut]:
    """The works council's state of each release, and the standing objections against the app.

    An objection is against the app's processing and holds every release of
    the app (``works_council.hold_code``), so a later version without an
    objection of its own is shown as objected too.
    """
    if not releases:
        return {}
    app_ids = {r.app_id for r in releases}
    items = list(
        (
            await session.execute(
                select(WcFeedItem).where(
                    WcFeedItem.tenant_id == tenant, WcFeedItem.app_id.in_(app_ids)
                )
            )
        ).scalars()
    )
    objected = {i.id: i.app_id for i in items if i.status == "objected"}
    reasons: dict[uuid.UUID, list[str]] = {}
    if objected:
        rows = await session.execute(
            select(WcObjection.item_id, WcObjection.reason)
            .where(WcObjection.item_id.in_(list(objected)), WcObjection.withdrawn_at.is_(None))
            .order_by(WcObjection.raised_at)
        )
        for item_id, reason in rows.all():
            reasons.setdefault(objected[item_id], []).append(reason)
    own = {i.release_id: i for i in items}
    out: dict[uuid.UUID, ReleaseWorksCouncilOut] = {}
    for release in releases:
        if release.status in _ENDED:
            continue
        item = own.get(release.id)
        held = release.app_id in objected.values() and release.promoted_at is None
        if item is None and not held:
            continue
        status = "objected" if held or item is None else item.status
        out[release.id] = ReleaseWorksCouncilOut(
            status=status,
            objection_deadline=item.objection_deadline if item is not None else None,
            holds=held
            or (
                status == "open"
                and item is not None
                and (item.summary or {}).get("feed_mode") != "live_during_period"
            ),
            reasons=reasons.get(release.app_id, []) if status == "objected" else [],
        )
    return out
