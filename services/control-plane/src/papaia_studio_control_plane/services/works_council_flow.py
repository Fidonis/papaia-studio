"""Works-council decisions and the deadline job (M8, ADR-0040).

Separate from :mod:`works_council` because these steps promote and freeze
apps (``services.apps``), which itself publishes feed items.

Only the works council lifts what it caused: an objection holds a release or
freezes a live app until the works council withdraws it or records an
agreement. Administrators' ``:unfreeze`` lifts only the reasons they set, so
the ``works_council_objection`` freeze reason survives it (``set_frozen``
with explicit ``lifts`` here).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import Release, WcFeedItem, WcObjection
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.apps import continue_held, set_frozen
from papaia_studio_control_plane.services.common import get_app, lock_apps, owner_subs
from papaia_studio_control_plane.services.notifications import notify, notify_role
from papaia_studio_control_plane.services.works_council import (
    FREEZE_REASON,
    objected_items,
    waits_for_nobody,
)

__all__ = ["get_item", "object_to", "record_agreement", "run_deadlines", "withdraw_objection"]

_NEAR = timedelta(days=2)


async def get_item(
    session: AsyncSession, tenant: str, item_id: uuid.UUID, *, for_update: bool = False
) -> WcFeedItem:
    """Feed item of ``tenant`` or 404."""
    query = select(WcFeedItem).where(WcFeedItem.tenant_id == tenant, WcFeedItem.id == item_id)
    if for_update:
        # The app first, like every other change of what runs (``common.lock_apps``).
        app_id = await session.scalar(
            select(WcFeedItem.app_id).where(
                WcFeedItem.tenant_id == tenant, WcFeedItem.id == item_id
            )
        )
        if app_id is not None:
            await lock_apps(session, [app_id])
        query = query.with_for_update().execution_options(populate_existing=True)
    item = (await session.execute(query)).scalar_one_or_none()
    if item is None:
        raise not_found("feed item")
    return item


async def _trail(
    ctx: AppContext,
    session: AsyncSession,
    item: WcFeedItem,
    event: TrailEventType,
    actor_sub: str | None,
    data: dict[str, object] | None = None,
) -> None:
    await ctx.trail.append(
        session,
        tenant=item.tenant_id,
        event_type=event,
        actor_sub=actor_sub,
        now=ctx.clock(),
        subject={"item_id": str(item.id), "app_id": str(item.app_id)},
        data=data,
    )


async def _release(session: AsyncSession, item: WcFeedItem) -> Release:
    return (
        await session.execute(select(Release).where(Release.id == item.release_id))
    ).scalar_one()


async def _lift(ctx: AppContext, session: AsyncSession, item: WcFeedItem, now: datetime) -> None:
    """Continue what the item held: thaw the app, promote a held release.

    The freeze is lifted only when no other item of the app is still objected:
    deemed consent on a later release must not undo an objection against an
    earlier one (RT-03, third review round). Releases of later items that were
    held only because of this item's objection continue as well, in release
    order, so the newest approved release ends up live.
    """
    app = await get_app(session, item.tenant_id, item.app_id, for_update=True)
    still_objected = await objected_items(session, item.tenant_id, item.app_id, excluding=item.id)
    if FREEZE_REASON in (app.freeze_reasons or []) and not still_objected:
        await set_frozen(
            ctx,
            session,
            app,
            frozen=False,
            actor_sub=None,
            reason=FREEZE_REASON,
            lifts=[FREEZE_REASON],
        )
    if still_objected:
        return
    own = await _release(session, item)
    await continue_held(ctx, session, own, now)
    later = (
        (
            await session.execute(
                select(Release)
                .join(WcFeedItem, WcFeedItem.release_id == Release.id)
                .where(
                    WcFeedItem.tenant_id == item.tenant_id,
                    WcFeedItem.app_id == item.app_id,
                    Release.number > own.number,
                )
                .order_by(Release.number)
            )
        )
        .scalars()
        .all()
    )
    for release in later:
        await continue_held(ctx, session, release, now)


async def object_to(
    ctx: AppContext, session: AsyncSession, actor: Actor, item_id: uuid.UUID, reason: str
) -> WcFeedItem:
    """Raise an objection before the deadline (role ``works_council``)."""
    actor.require_role(Role.WORKS_COUNCIL)
    item = await get_item(session, actor.tenant, item_id, for_update=True)
    now = ctx.clock()
    if item.status not in {"open", "objected"}:
        raise conflict("objection_period_over", "This item is no longer open for objections.")
    if item.objection_deadline is None or now > item.objection_deadline:
        raise conflict("objection_period_over", "The objection period has ended.")
    session.add(
        WcObjection(
            tenant_id=item.tenant_id,
            item_id=item.id,
            raised_by=actor.sub,
            reason=reason,
            raised_at=now,
        )
    )
    item.status = "objected"
    app = await get_app(session, item.tenant_id, item.app_id, for_update=True)
    release = await _release(session, item)
    if app.current_release_id == item.release_id or (
        app.current_release_id is not None and release.promoted_at is not None
    ):
        # live_during_period: the app went live, the objection freezes it. This
        # also holds when a later release has replaced the objected one since:
        # the objection is against the app's processing (RT-03).
        await set_frozen(ctx, session, app, frozen=True, actor_sub=actor.sub, reason=FREEZE_REASON)
    await session.flush()
    await _trail(ctx, session, item, TrailEventType.WC_OBJECTION_RAISED, actor.sub)
    # Owners learn about it without the objecting person's name.
    for sub in sorted(set((await owner_subs(session, app)).values())):
        await notify(
            session,
            item.tenant_id,
            sub,
            "wc.objection_raised",
            app_id=app.id,
            data={"item_id": str(item.id)},
        )
    return item


async def withdraw_objection(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    item_id: uuid.UUID,
    note: str,
    resolution_ref: str | None = None,
) -> WcFeedItem:
    """Withdraw an objection: open again before the deadline, else deemed consent.

    A member withdraws only their own objection; the item stays objected while
    a colleague's objection stands (RT-16, third review round). Withdrawing
    every objection at once is a decision of the works-council body and needs
    the reference of that resolution (``resolution_ref``), which goes into the
    trail.
    """
    actor.require_role(Role.WORKS_COUNCIL)
    item = await get_item(session, actor.tenant, item_id, for_update=True)
    if item.status != "objected":
        raise conflict("no_objection", "There is no objection to withdraw.")
    now = ctx.clock()
    standing = list(
        (
            await session.execute(
                select(WcObjection).where(
                    WcObjection.item_id == item.id, WcObjection.withdrawn_at.is_(None)
                )
            )
        ).scalars()
    )
    chosen = (
        standing
        if resolution_ref is not None
        else [o for o in standing if o.raised_by == actor.sub]
    )
    if not chosen:
        raise conflict(
            "objection_not_own",
            "Only your own objection can be withdrawn; withdrawing all objections needs the "
            "reference of the works-council resolution.",
        )
    for objection in chosen:
        objection.withdrawn_at = now
        objection.withdrawn_by = actor.sub
    remaining = len(standing) - len(chosen)
    if remaining == 0:
        if item.objection_deadline is not None and now <= item.objection_deadline:
            item.status = "open"
        else:
            item.status = "deemed_consented"
            item.decided_at = now
    await session.flush()
    data: dict[str, object] = {"note": note, "status": item.status, "withdrawn": len(chosen)}
    if resolution_ref is not None:
        data["resolution_ref"] = resolution_ref
    await _trail(ctx, session, item, TrailEventType.WC_OBJECTION_WITHDRAWN, actor.sub, data)
    if remaining == 0 and (
        item.status == "deemed_consented"
        or (item.summary or {}).get("feed_mode") == "live_during_period"
    ):
        await _lift(ctx, session, item, now)
    return item


async def record_agreement(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    item_id: uuid.UUID,
    agreement_ref: str,
    note: str,
) -> WcFeedItem:
    """Record a works agreement; lifts any hold or freeze."""
    actor.require_role(Role.WORKS_COUNCIL)
    item = await get_item(session, actor.tenant, item_id, for_update=True)
    if item.status == "agreed":
        raise conflict("already_decided", "An agreement is already recorded.")
    now = ctx.clock()
    item.status = "agreed"
    item.agreement_ref = agreement_ref
    item.decided_at = now
    await session.flush()
    await _trail(
        ctx,
        session,
        item,
        TrailEventType.WC_AGREEMENT_RECORDED,
        actor.sub,
        {"agreement_ref": agreement_ref, "note": note},
    )
    await _lift(ctx, session, item, now)
    return item


async def run_deadlines(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Job: deemed consent after the deadline, and a reminder two days before it."""
    # The apps first, before an item or the trail; what changed meanwhile is asked again.
    soon = select(WcFeedItem.app_id).where(
        WcFeedItem.status == "open", WcFeedItem.objection_deadline <= now + _NEAR
    )
    apps = (await session.execute(soon)).scalars().all()
    await lock_apps(session, apps)
    near = (
        (
            await session.execute(
                select(WcFeedItem).where(
                    WcFeedItem.status == "open",
                    WcFeedItem.deadline_notified_at.is_(None),
                    WcFeedItem.objection_deadline <= now + _NEAR,
                    WcFeedItem.objection_deadline > now,
                    ~waits_for_nobody(),
                )
            )
        )
        .scalars()
        .all()
    )
    for item in near:
        item.deadline_notified_at = now
        await notify_role(
            session,
            item.tenant_id,
            Role.WORKS_COUNCIL,
            "wc.deadline_near",
            app_id=item.app_id,
            data={
                "item_id": str(item.id),
                "deadline": item.objection_deadline.isoformat()
                if item.objection_deadline
                else None,
            },
        )
    past = (
        WcFeedItem.status == "open",
        WcFeedItem.objection_deadline < now,
        ~waits_for_nobody(),
    )
    due = (
        (
            await session.execute(
                select(WcFeedItem)
                .where(*past, WcFeedItem.app_id.in_(apps))
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    for item in due:
        item.status = "deemed_consented"
        item.decided_at = now
        await _trail(ctx, session, item, TrailEventType.WC_DEEMED_CONSENT, None)
        await notify_role(
            session,
            item.tenant_id,
            Role.WORKS_COUNCIL,
            "wc.deemed_consent",
            app_id=item.app_id,
            data={"item_id": str(item.id)},
        )
        await _lift(ctx, session, item, now)
    await session.flush()
    return len(due)
