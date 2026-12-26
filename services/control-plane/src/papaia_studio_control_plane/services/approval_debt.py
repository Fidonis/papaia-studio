"""Which version met its requirement, and the review a live version still owes.

A version may go live before its review (``post_review``). Two rules keep that
from turning into "never reviewed":

* **Comparison** (:func:`comparison_base`): a new version is compared with the
  last version that met its requirement, not with the live one. Otherwise the
  changes of a version nobody approved would vanish from the next review.
* **Debt** (:func:`pass_on`): the open review of a live version passes to its
  successor with its deadline until somebody decides. The successor's own
  review covers the changes of both, because of the comparison above.

A version met its requirement when a review approved it or when it needed none:
harmless ones (tier G) and those that changed nothing against a version that
met it.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, Release, Review

__all__ = [
    "COMPARED_WITH",
    "POST_REVIEW_ACTOR",
    "comparison_base",
    "last_rejection",
    "met_requirement",
    "oldest_undecided",
    "open_debts",
    "pass_on",
    "refused",
    "settle_successors",
    "status_facts",
    "unsettled",
]

#: Actor of the private system release written when a review is overdue (M9).
POST_REVIEW_ACTOR = "system:post-review"
#: Key in ``Release.risk``: id of the version the capability diff compares with
#: (``None``: nothing). Versions of earlier releases have no such key; they were
#: compared with the version that was live.
COMPARED_WITH = "compared_with"
_APPROVED = "approved"
_REJECTED = "rejected"


async def _met_ids(session: AsyncSession, tenant: str, app_id: uuid.UUID) -> dict[uuid.UUID, bool]:
    """For every version of the app, oldest first, whether it met its requirement."""
    reviews: dict[uuid.UUID, list[tuple[str, str]]] = {}
    for release_id, kind, status in (
        await session.execute(
            select(Review.release_id, Review.kind, Review.status).where(
                Review.tenant_id == tenant, Review.app_id == app_id
            )
        )
    ).all():
        reviews.setdefault(release_id, []).append((kind, status))
    rows = await session.execute(
        select(
            Release.id,
            Release.tier,
            Release.status,
            Release.requested_by,
            Release.previous_release_id,
            Release.risk.has_key(COMPARED_WITH),
        )
        .where(Release.tenant_id == tenant, Release.app_id == app_id)
        .order_by(Release.number)
    )
    met: dict[uuid.UUID, bool] = {}
    for release_id, tier, status, requested_by, previous, compared in rows.all():
        found = reviews.get(release_id, [])
        if any(state == _APPROVED for _, state in found):
            met[release_id] = True
        elif (
            status != _APPROVED
            or requested_by == POST_REVIEW_ACTOR
            or any(kind in {"pre", "post"} or state == "rejected" for kind, state in found)
        ):
            met[release_id] = False
        elif tier == "G" or compared:
            # No review was needed: harmless, or no change against a version that met it.
            met[release_id] = True
        else:
            # Compared with the version that was live then, whatever its standing.
            met[release_id] = previous is None or met.get(previous, False)
    return met


async def met_requirement(session: AsyncSession, release: Release) -> bool:
    """Whether ``release`` was approved, or needed no approval."""
    return (await _met_ids(session, release.tenant_id, release.app_id)).get(release.id, False)


async def comparison_base(session: AsyncSession, app: App) -> Release | None:
    """The version a new one is compared with: the live one, or the last before it that counts."""
    if app.current_release_id is None:
        return None
    current = await session.get(Release, app.current_release_id)
    if current is None:  # pragma: no cover - the live release exists
        return None
    met = await _met_ids(session, app.tenant_id, app.id)
    if met.get(current.id):
        return current
    earlier = await session.execute(
        select(Release.id)
        .where(
            Release.tenant_id == app.tenant_id,
            Release.app_id == app.id,
            Release.number < current.number,
        )
        .order_by(Release.number.desc())
    )
    for (release_id,) in earlier.all():
        if met.get(release_id):
            return await session.get(Release, release_id)
    return None


async def unsettled(session: AsyncSession, app: App, digest: str) -> Review | None:
    """The review that was refused or never finished for exactly these files, if it is the latest.

    Asking for the same files again, or restoring them, is no way around it.
    """
    latest = (
        (
            await session.execute(
                select(Review)
                .join(Release, Release.id == Review.release_id)
                .where(
                    Review.tenant_id == app.tenant_id,
                    Review.app_id == app.id,
                    Release.digest == digest,
                    Review.status.in_((_APPROVED, _REJECTED)) | (Review.kind == "post"),
                )
                .order_by(Release.number.desc(), Review.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    return None if latest is None or latest.status == _APPROVED else latest


async def last_rejection(session: AsyncSession, app: App) -> Review | None:
    """The app's latest decision if it was a rejection: nothing was approved since."""
    latest = (
        (
            await session.execute(
                select(Review)
                .where(
                    Review.tenant_id == app.tenant_id,
                    Review.app_id == app.id,
                    Review.status.in_((_APPROVED, _REJECTED)),
                )
                .order_by(Review.closed_at.desc(), Review.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    return latest if latest is not None and latest.status == _REJECTED else None


async def good_before(session: AsyncSession, release: Release, rejection: Review) -> bool:
    """Whether ``release`` ran before the rejected version was made and owes no review."""
    refused = await session.get(Release, rejection.release_id)
    return (
        refused is not None
        and release.number < refused.number
        and release.promoted_at is not None
        and await met_requirement(session, release)
    )


async def oldest_undecided(session: AsyncSession, app: App) -> Review | None:
    """The review with the earliest deadline that a version which ran still lacks.

    Of all versions since the last approved one, the running one or not: going
    back in between, or replacing the version, starts no new period.
    """
    approved = (
        select(func.coalesce(func.max(Release.number), 0))
        .join(Review, Review.release_id == Release.id)
        .where(
            Release.tenant_id == app.tenant_id,
            Release.app_id == app.id,
            Review.status == _APPROVED,
        )
        .scalar_subquery()
    )
    # A version that comes back and waits for a review is not marked as promoted any more.
    reopened = aliased(Review)
    ran = or_(
        Release.promoted_at.is_not(None),
        select(reopened.id)
        .where(reopened.release_id == Release.id, reopened.kind == "pre")
        .exists(),
    )
    return (
        (
            await session.execute(
                select(Review)
                .join(Release, Release.id == Review.release_id)
                .where(
                    Review.tenant_id == app.tenant_id,
                    Review.app_id == app.id,
                    Review.kind == "post",
                    Review.status.in_(("open", "superseded")),
                    Release.number > approved,
                    ran,
                )
                .order_by(Review.due_at)
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def refused(session: AsyncSession, release: Release) -> bool:
    """Whether a review of ``release`` was rejected."""
    found = await session.execute(
        select(Review.id)
        .where(
            Review.tenant_id == release.tenant_id,
            Review.release_id == release.id,
            Review.status == _REJECTED,
        )
        .limit(1)
    )
    return found.first() is not None


async def open_debts(session: AsyncSession, app: App) -> list[Review]:
    """Open reviews the live version owes, its predecessors' included; oldest deadline first.

    Empty while the live version met its requirement: a version that was rolled
    back does not burden the one that runs instead.
    """
    if app.current_release_id is None:
        return []
    current = await session.get(Release, app.current_release_id)
    if current is None or await met_requirement(session, current):
        return []
    return list(
        (
            await session.execute(
                select(Review)
                .join(Release, Release.id == Review.release_id)
                .where(
                    Review.tenant_id == app.tenant_id,
                    Review.app_id == app.id,
                    Review.kind == "post",
                    Review.status == "open",
                    Release.number <= current.number,
                )
                .order_by(Review.due_at)
            )
        ).scalars()
    )


async def pass_on(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    debts: Collection[Review],
    now: datetime,
) -> None:
    """Hand the open reviews of the replaced version to ``release``, which just went live.

    A review that approved ``release`` before it went live covered their changes
    too. Otherwise its own open review takes the earliest deadline, and a
    version without one gets a review with the approvers of the old.
    """
    debts = [r for r in debts if r.release_id != release.id and r.status == "open"]
    if not debts:
        return
    own = (
        (
            await session.execute(
                select(Review)
                .where(
                    Review.tenant_id == app.tenant_id,
                    Review.release_id == release.id,
                    Review.kind.in_(("pre", "post")),
                    Review.status.in_(("open", _APPROVED)),
                )
                .order_by(Review.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    first = min(debts, key=lambda r: r.due_at)
    if own is None:
        own = Review(
            tenant_id=app.tenant_id,
            app_id=app.id,
            release_id=release.id,
            kind="post",
            tier=first.tier,
            required_roles=list(first.required_roles),
            entries=list(first.entries or []),
            on_overdue=first.on_overdue,
            status="open",
            due_at=first.due_at,
        )
        session.add(own)
        await session.flush()
        # Nothing was compared away: the version owes the review it inherited.
        release.reviewed = False
    elif own.status == "open":
        own.due_at = min(own.due_at, first.due_at)
        own.on_overdue = own.on_overdue or first.on_overdue
    for review in debts:
        review.status = "superseded"
        review.closed_at = now
        await ctx.trail.append(
            session,
            tenant=app.tenant_id,
            event_type=TrailEventType.REVIEW_PASSED_ON,
            actor_sub=None,
            now=now,
            subject={
                "app_id": str(app.id),
                "release_id": str(release.id),
                "review_id": str(own.id),
            },
            data={
                "from_review_id": str(review.id),
                "from_release_id": str(review.release_id),
                "due_at": own.due_at.isoformat(),
                "covered": own.status == _APPROVED,
            },
        )
    await session.flush()


async def settle_successors(session: AsyncSession, release: Release) -> None:
    """Mark the later versions that changed nothing against ``release`` as reviewed with it.

    Only versions of earlier releases of Studio: they went live without taking
    the open review along.
    """
    met = await _met_ids(session, release.tenant_id, release.app_id)
    later = await session.execute(
        select(Release)
        .where(
            Release.tenant_id == release.tenant_id,
            Release.app_id == release.app_id,
            Release.number > release.number,
            Release.status == _APPROVED,
        )
        .order_by(Release.number)
    )
    for row in later.scalars():
        if row.diff or not met.get(row.id) or COMPARED_WITH in (row.risk or {}):
            return
        row.reviewed = True


async def status_facts(
    session: AsyncSession, tenant: str, release_ids: Collection[uuid.UUID]
) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """``(open, rejected)``: live versions with a review still owed, and with a refused one.

    A version whose predecessor left an open review behind (before the debt
    passed on) counts as open too.
    """
    if not release_ids:
        return set(), set()
    owed = select(Release.id, Review.status).where(
        Release.tenant_id == tenant,
        Release.id.in_(sorted(release_ids)),
        Review.tenant_id == tenant,
        Review.app_id == Release.app_id,
    )
    same = await session.execute(
        owed.where(
            Review.release_id == Release.id,
            Review.kind.in_(("post", "sample")),
            Review.status.in_(("open", "rejected")),
            (Review.kind == "post") | (Review.status == "rejected"),
        )
    )
    pending: set[uuid.UUID] = set()
    refused: set[uuid.UUID] = set()
    for release_id, status in same.all():
        (pending if status == "open" else refused).add(release_id)
    reviewed_release = select(Release.number).where(Release.id == Review.release_id)
    inherited = await session.execute(
        owed.where(
            Release.reviewed.is_(False),
            Release.requested_by != POST_REVIEW_ACTOR,
            Review.kind == "post",
            Review.status == "open",
            reviewed_release.correlate(Review).scalar_subquery() < Release.number,
        )
    )
    candidates = {release_id for release_id, _ in inherited.all()} - pending
    for release_id in candidates:
        row = await session.get(Release, release_id)
        if row is not None and not await met_requirement(session, row):
            pending.add(release_id)
    return pending, refused
