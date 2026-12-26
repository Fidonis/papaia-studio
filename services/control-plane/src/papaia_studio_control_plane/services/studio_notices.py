"""Notices of review results and shares, and the task "App ansehen" (S-14 no. 5, 6; ADR-0080).

The control plane has no network path to the mail relay, the preference
store or the assistant (ADR-0056). When a review is decided it queues one
notice per event in ``studio_notices``:

* ``review_result`` for the person who requested the release: approved or
  rejected, the reviewer's name, the version, and with an approval the
  groups or people it is now shared with. The reason of a rejection is never
  part of it; it stays in Studio under "Versionen".
* ``app_shared`` for the shares that took effect with the approval: the
  named people (``sub``) and the group ids, never a group's members, plus
  whether the whole organisation was added. Rows copied from the manifest
  reach are left out, because those people could open the app before.

The gateway claims a notice, looks up group members in memory, delivers by
each person's preference and reports counts. The report becomes one trail
event (``studio.share.notified`` or ``studio.review.notified``) with the app,
the version and the counts, never a name, and the payload is emptied.

The task "App ansehen: <Titel>" needs no member list: it is computed per
request from the shares in force and the caller's session, for 14 days after
the share took effect, until the person opens the app (``shared_app_views``).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppShare,
    PrincipalRecord,
    Release,
    SharedAppView,
    StudioNotice,
)
from papaia_studio_control_plane.services.common import owner_subs
from papaia_studio_core.observability import current_request_id

__all__ = [
    "CLAIM_LEASE",
    "TASK_DAYS",
    "ClaimedNotice",
    "Outcome",
    "claim",
    "mark_opened",
    "purge_views",
    "queue_app_shared",
    "queue_review_result",
    "record_result",
    "shared_apps_for",
]

#: How long a claimed notice belongs to one gateway replica.
CLAIM_LEASE = timedelta(minutes=5)
#: Claims after which a notice is given up (its payload is dropped).
MAX_ATTEMPTS = 5
#: The task "App ansehen" lasts this long after the share took effect.
TASK_DAYS = 14
_KINDS = {"review_result": TrailEventType.STUDIO_REVIEW_NOTIFIED}


@dataclass(frozen=True, slots=True)
class ClaimedNotice:
    """A notice leased to the caller, as the internal route answers it."""

    id: uuid.UUID
    kind: str
    app_id: uuid.UUID
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Outcome:
    """What the gateway reports: counts per channel and people held back."""

    mail: int
    chat_window: int
    failed: int
    task_only: int
    task_only_groups: int
    deferred: Sequence[str] = ()
    not_before: datetime | None = None


async def _name(session: AsyncSession, tenant: str, sub: str | None) -> str | None:
    if not sub:
        return None
    return (
        await session.execute(
            select(PrincipalRecord.display_name).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()


def _versions_link(app: App) -> str:
    return f"/apps/{app.id}/versions"


def _run_link(app: App) -> str:
    return f"/a/{app.slug}"


async def queue_review_result(  # noqa: PLR0913 - the facts of one decision
    session: AsyncSession,
    app: App,
    release: Release,
    actor_sub: str,
    *,
    approved: bool,
    shared_with: Sequence[str] = (),
    shared_with_organisation: bool = False,
    waits_for_owner: bool = False,
) -> None:
    """One notice for the person who requested the release; never the reason.

    ``waits_for_owner``: the version was approved but does not run; the owners
    are told as well, because they decide about it.

    ``shared_with`` are the labels of the groups and people; the whole
    organisation is a flag, so the gateway words it in the installation's
    language.
    """
    owners = (await owner_subs(session, app)).values() if waits_for_owner else ()
    session.add(
        StudioNotice(
            tenant_id=app.tenant_id,
            app_id=app.id,
            kind="review_result",
            requested_by=actor_sub,
            payload={
                "version": release.number,
                "title": app.name,
                "actor_name": await _name(session, app.tenant_id, actor_sub),
                "decision": "approved" if approved else "rejected",
                "shared_with": ", ".join(shared_with) or None,
                "shared_with_organisation": shared_with_organisation,
                "waits_for_owner": waits_for_owner,
                "link": _versions_link(app),
                "persons": sorted({release.requested_by, *owners}),
                "groups": [],
                "organisation": False,
                "skip": [],
            },
        )
    )


async def queue_app_shared(
    session: AsyncSession,
    app: App,
    release: Release,
    actor_sub: str,
    activated: Sequence[AppShare],
) -> tuple[list[str], bool]:
    """One notice for the shares that took effect.

    Returns the labels of the groups and people and whether the whole
    organisation was added, for the review result.

    ``activated`` are the rows that waited for this review (never the rows
    copied from the manifest); the owners are skipped, so they never get it.
    """
    persons: list[str] = []
    groups: list[str] = []
    labels: list[str] = []
    organisation = False
    sharer: str | None = None
    owners = set((await owner_subs(session, app)).values())
    for row in activated:
        sharer = sharer or row.created_by
        if row.audience_kind == "organisation":
            organisation = True
        elif row.audience_kind == "persons" and row.principal and row.principal not in owners:
            persons.append(row.principal)
            labels.append(row.principal_label or "")
        elif row.audience_kind == "idp_group" and row.principal:
            groups.append(row.principal)
            labels.append(row.principal_label or "")
    named = [label for label in labels if label]
    if not (persons or groups or organisation):
        return named, organisation
    session.add(
        StudioNotice(
            tenant_id=app.tenant_id,
            app_id=app.id,
            kind="app_shared",
            requested_by=actor_sub,
            payload={
                "version": release.number,
                "title": app.name,
                "actor_name": await _name(session, app.tenant_id, sharer),
                "decision": None,
                "shared_with": None,
                "shared_with_organisation": False,
                "link": _run_link(app),
                "persons": sorted(set(persons)),
                "groups": sorted(set(groups)),
                "organisation": organisation,
                "skip": sorted(owners),
            },
        )
    )
    return named, organisation


async def _give_up(
    ctx: AppContext, session: AsyncSession, row: StudioNotice, now: datetime
) -> None:
    """Close a notice after ``MAX_ATTEMPTS`` claims: one trail event, no names."""
    payload = row.payload
    await ctx.trail.append(
        session,
        tenant=row.tenant_id,
        event_type=_KINDS.get(row.kind, TrailEventType.STUDIO_SHARE_NOTIFIED),
        actor_sub=None,
        now=now,
        subject={"app_id": str(row.app_id)},
        data={
            "version": payload.get("version"),
            "notified": {"mail": 0, "chat_window": 0},
            # Named people nobody reached; groups and the organisation keep the task entry.
            "failed": len(payload.get("persons") or []),
            "task_only": 0,
            "task_only_groups": len(payload.get("groups") or [])
            + (1 if payload.get("organisation") else 0),
            "deferred": 0,
            "given_up": True,
            "attempts": row.attempts,
            "correlation_id": current_request_id(),
        },
    )
    row.done_at, row.payload, row.claimed_until = now, {}, None


async def claim(  # noqa: PLR0913 - the claim's filters
    ctx: AppContext,
    session: AsyncSession,
    now: datetime,
    limit: int,
    *,
    requested_by: str | None = None,
    min_age: timedelta | None = None,
) -> list[ClaimedNotice]:
    """Lease up to ``limit`` open notices; ``SKIP LOCKED`` so replicas never share one.

    The gateway asks with ``requested_by`` right after a person decided a
    review (it then holds that person's token for the group lookup) and
    without it, with ``min_age``, in its background run.
    """
    query = select(StudioNotice).where(
        StudioNotice.done_at.is_(None),
        or_(StudioNotice.claimed_until.is_(None), StudioNotice.claimed_until < now),
        or_(StudioNotice.not_before.is_(None), StudioNotice.not_before <= now),
    )
    if requested_by is not None:
        query = query.where(StudioNotice.requested_by == requested_by)
    if min_age is not None:
        query = query.where(
            or_(StudioNotice.not_before.is_not(None), StudioNotice.created_at <= now - min_age)
        )
    rows = (
        (
            await session.execute(
                query.order_by(StudioNotice.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    out: list[ClaimedNotice] = []
    for row in rows:
        if row.attempts >= MAX_ATTEMPTS:
            await _give_up(ctx, session, row, now)
            continue
        row.claimed_until = now + CLAIM_LEASE
        row.attempts += 1
        out.append(ClaimedNotice(row.id, row.kind, row.app_id, dict(row.payload)))
    await session.flush()
    return out


async def record_result(
    ctx: AppContext, session: AsyncSession, notice_id: uuid.UUID, outcome: Outcome, now: datetime
) -> bool:
    """Write the trail event and settle or hold back the notice; ``False`` if settled already."""
    row = (
        await session.execute(
            select(StudioNotice).where(StudioNotice.id == notice_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.done_at is not None:
        return False
    listed = set(row.payload.get("persons") or [])
    deferred = sorted(set(outcome.deferred))
    if not set(deferred) <= listed:
        # Only people the notice names can be held back: a member list never comes back.
        raise unprocessable("notice_deferred_unknown", "Only listed people can be held back.")
    if deferred and outcome.not_before is None:
        raise unprocessable("notice_not_before_missing", "Say until when people are held back.")
    await ctx.trail.append(
        session,
        tenant=row.tenant_id,
        event_type=_KINDS.get(row.kind, TrailEventType.STUDIO_SHARE_NOTIFIED),
        actor_sub=None,
        now=now,
        subject={"app_id": str(row.app_id)},
        data={
            "version": row.payload.get("version"),
            "notified": {"mail": outcome.mail, "chat_window": outcome.chat_window},
            "failed": outcome.failed,
            "task_only": outcome.task_only,
            "task_only_groups": outcome.task_only_groups,
            "deferred": len(deferred),
            "given_up": False,
            "correlation_id": current_request_id(),
        },
    )
    if deferred:
        row.payload = {**row.payload, "persons": deferred, "groups": [], "organisation": False}
        row.not_before, row.claimed_until, row.attempts = outcome.not_before, None, 0
    else:
        row.done_at, row.payload, row.claimed_until = now, {}, None
    await session.flush()
    return True


# -- "App ansehen" in "Meine Aufgaben" -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class SharedApp:
    """An app a share opened to the caller recently, not opened since."""

    app: App
    activated_at: datetime


def _admits(row: AppShare, actor: Actor) -> bool:
    if row.audience_kind == "organisation":
        return True
    if row.audience_kind == "persons":
        return row.principal == actor.sub
    return row.audience_kind == "idp_group" and row.principal in actor.principal.groups


async def shared_apps_for(session: AsyncSession, actor: Actor, now: datetime) -> list[SharedApp]:
    """Apps newly shared with the caller in the last 14 days that they have not opened."""
    since = now - timedelta(days=TASK_DAYS)
    rows = (
        await session.execute(
            select(AppShare, App)
            .join(App, App.id == AppShare.app_id)
            .where(
                AppShare.tenant_id == actor.tenant,
                AppShare.state == "active",
                AppShare.audience_kind.in_(("persons", "idp_group", "organisation")),
                AppShare.activated_at > since,
                # Shared by hand and released by a review, not copied from the manifest.
                AppShare.from_manifest.is_(False),
                App.state.in_(("released", "in_review")),
                App.current_release_id.is_not(None),
            )
        )
    ).all()
    candidates: dict[uuid.UUID, SharedApp] = {}
    for share, app in rows:
        if share.activated_at is None or not _admits(share, actor):
            continue
        known = candidates.get(app.id)
        if known is None or known.activated_at < share.activated_at:
            candidates[app.id] = SharedApp(app, share.activated_at)
    if not candidates:
        return []
    opened = set(
        (
            await session.execute(
                select(SharedAppView.app_id).where(
                    SharedAppView.tenant_id == actor.tenant,
                    SharedAppView.sub == actor.sub,
                    SharedAppView.app_id.in_(list(candidates)),
                )
            )
        ).scalars()
    )
    out: list[SharedApp] = []
    for item in candidates.values():
        if item.app.id in opened:
            continue
        if actor.sub in (await owner_subs(session, item.app)).values():
            continue
        out.append(item)
    return out


async def mark_opened(
    session: AsyncSession, actor: Actor, app_id: uuid.UUID, now: datetime
) -> None:
    """The person opened the app: their task "App ansehen" is done.

    A row is written only when the person has that task, i.e. a share made by
    hand in the last 14 days admits them (the rule of :func:`shared_apps_for`).
    People who could open the app before, such as the team of the manifest
    reach, leave no record. Rows expire after 14 days (:func:`purge_views`,
    run periodically).
    """
    since = now - timedelta(days=TASK_DAYS)
    rows = (
        (
            await session.execute(
                select(AppShare).where(
                    AppShare.tenant_id == actor.tenant,
                    AppShare.app_id == app_id,
                    AppShare.state == "active",
                    AppShare.audience_kind.in_(("persons", "idp_group", "organisation")),
                    AppShare.activated_at > since,
                    AppShare.from_manifest.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    if not any(_admits(row, actor) for row in rows):
        return
    await session.execute(
        insert(SharedAppView)
        .values(
            id=uuid.uuid4(), tenant_id=actor.tenant, app_id=app_id, sub=actor.sub, opened_at=now
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "app_id", "sub"])
    )


async def purge_views(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Periodic job: drop records of opened apps older than 14 days (no task left to close)."""
    del ctx
    result = await session.execute(
        delete(SharedAppView).where(SharedAppView.opened_at < now - timedelta(days=TASK_DAYS))
    )
    return int(getattr(result, "rowcount", 0) or 0)
