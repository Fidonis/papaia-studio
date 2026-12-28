"""Works-council information feed with objection period (M8, ADR-0040).

Release 0.1 only listed apps with a computed deadline; nothing happened at the
deadline or on objection. Now every release of an app in an ``allowed``
purpose category publishes a feed item, and the item *controls* promotion:

* ``hold_until_deadline``: the release is not promoted before the deadline,
  even when reviews are done; afterwards silence counts as consent;
* ``live_during_period``: the release may go live, an objection freezes it;
* an objection holds (or freezes) until the works council withdraws it or
  records an agreement - nobody else can lift it;
* ``case_by_case`` purposes need the ``works_council`` approver in the review;
  the item only mirrors that decision.

The summary shown to the works council contains no personal data: classes,
reach, audience size (the users of the app), source names, the app's stated
purpose and whether only aggregates are read. A new release only needs a new
decision when it touches employee or personal data, the reach or the purpose
category; otherwise the earlier consent carries over (``carried_from``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, Release, WcFeedItem
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import Manifest
from papaia_studio_core.presets import Preset
from papaia_studio_core.risk import WorksCouncilRoute
from papaia_studio_core.scopes import ScopeKind, scopes_from_manifest

__all__ = [
    "DECIDED",
    "ENDED_RELEASE",
    "HOLDING",
    "FREEZE_REASON",
    "build_summary",
    "deadline_for",
    "hold_code",
    "objected_items",
    "publish_for_release",
    "waits_for_nobody",
]

#: Freeze reason set by an objection against a live app.
FREEZE_REASON = "works_council_objection"
#: Statuses after which the item no longer holds anything.
DECIDED = frozenset({"deemed_consented", "agreed"})
#: Statuses that can block promotion (``open`` only in hold mode).
HOLDING = frozenset({"open", "objected"})
#: A version with one of these statuses never goes live: its item asks for nothing any
#: more, and silence on it must not count as consent that a later version inherits.
ENDED_RELEASE = ("rejected", "returned", "withdrawn")
_SENSITIVE = {DataClass.EMPLOYEE.value, DataClass.PERSONAL.value}


def deadline_for(published: datetime, days: int, tz: Any = UTC) -> datetime:
    """End of the calendar day ``days`` after ``published`` in the tenant time zone."""
    local = published.astimezone(tz).date() + timedelta(days=days)
    return datetime.combine(local, time(23, 59, 59), tzinfo=tz).astimezone(UTC)


def build_summary(
    manifest: Manifest,
    catalog: CatalogView,
    *,
    audience_size: int | None,
    feed_mode: str,
) -> dict[str, Any]:
    """What the works council sees (no personal data, no SQL, no addresses)."""
    scopes = scopes_from_manifest(manifest)
    classes: set[str] = set()
    sources: set[str] = set()
    aggregating_only = True
    k_values: list[int] = []
    for scope in scopes:
        if scope.kind not in {ScopeKind.VIEW, ScopeKind.TOOL}:
            continue
        classes.add(catalog.class_of(scope, manifest).value)
        if scope.kind is ScopeKind.VIEW:
            view = catalog.views.get(scope.resource)
            sources.add(scope.resource)
            if view is None or not view.aggregating:
                aggregating_only = False
            elif view.k_min is not None:
                k_values.append(view.k_min)
        else:
            sources.add(scope.resource.split("/", 1)[0])
            aggregating_only = False
    return {
        "classes": sorted(classes),
        "reach": manifest.spec.visibility.reach.value,
        "audience_size": audience_size,
        "sources": sorted(sources),
        "aggregating_only": aggregating_only and bool(sources),
        "k_min": min(k_values) if k_values else None,
        "feed_mode": feed_mode,
        # The stated purpose of processing as the author wrote it (UI-08).
        "purpose": manifest.metadata.purpose or manifest.metadata.description or "",
    }


def _needs_new_decision(previous: WcFeedItem, summary: dict[str, Any], purpose: str) -> bool:
    before = previous.summary or {}
    sensitive_before = set(before.get("classes") or []) & _SENSITIVE
    sensitive_after = set(summary["classes"]) & _SENSITIVE
    return (
        sensitive_before != sensitive_after
        or before.get("reach") != summary["reach"]
        or previous.purpose_category != purpose
    )


async def publish_for_release(  # noqa: PLR0913 - release facts
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    manifest: Manifest,
    catalog: CatalogView,
    preset: Preset,
    route: WorksCouncilRoute,
    now: datetime,
) -> WcFeedItem | None:
    """Create the feed item for a requested release (``None`` when none is needed)."""
    policy = preset.works_council
    if not policy.enabled or route not in {WorksCouncilRoute.INFO, WorksCouncilRoute.APPROVAL}:
        return None
    purpose = manifest.metadata.purpose_category or ""
    summary = build_summary(
        manifest,
        catalog,
        audience_size=(release.risk or {}).get("audience_size"),
        feed_mode=policy.feed_mode,
    )
    previous = (
        await session.execute(
            select(WcFeedItem)
            .where(WcFeedItem.tenant_id == app.tenant_id, WcFeedItem.app_id == app.id)
            .order_by(WcFeedItem.published_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    item = WcFeedItem(
        id=uuid.uuid4(),
        tenant_id=app.tenant_id,
        app_id=app.id,
        release_id=release.id,
        category="allowed" if route is WorksCouncilRoute.INFO else "case_by_case",
        purpose_category=purpose[:64],
        summary=summary,
        published_at=now,
    )
    carried = (
        route is WorksCouncilRoute.INFO
        and previous is not None
        and previous.status in DECIDED
        and not _needs_new_decision(previous, summary, purpose)
    )
    if carried:
        assert previous is not None  # noqa: S101 - checked above
        item.status = previous.status
        item.carried_from = previous.id
        item.decided_at = now
        item.agreement_ref = previous.agreement_ref
    elif route is WorksCouncilRoute.APPROVAL:
        item.status = "awaiting_decision"
    else:
        item.status = "open"
        item.objection_deadline = deadline_for(now, policy.objection_period_days)
    session.add(item)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.WC_ITEM_PUBLISHED,
        actor_sub=None,
        now=now,
        subject={"app_id": str(app.id), "release_id": str(release.id), "item_id": str(item.id)},
        data={"status": item.status, "carried": carried},
    )
    if not carried:
        for role in (Role.WORKS_COUNCIL, Role.WORKS_COUNCIL_READER):
            await notify_role(
                session,
                app.tenant_id,
                role,
                "wc.item_published",
                app_id=app.id,
                data={
                    "item_id": str(item.id),
                    "deadline": item.objection_deadline.isoformat()
                    if item.objection_deadline
                    else None,
                },
            )
    return item


def waits_for_nobody() -> ColumnElement[bool]:
    """Condition on ``WcFeedItem``: its version was rejected, returned or withdrawn."""
    return WcFeedItem.release_id.in_(
        select(Release.id).where(Release.status.in_(ENDED_RELEASE)).scalar_subquery()
    )


async def objected_items(
    session: AsyncSession,
    tenant: str,
    app_id: uuid.UUID,
    *,
    excluding: uuid.UUID | None = None,
) -> list[WcFeedItem]:
    """Items of the app that the works council currently objects to.

    Only the works council clears these (withdrawal or agreement); until then
    they hold every release of the app and keep its freeze in place.
    """
    query = select(WcFeedItem).where(
        WcFeedItem.tenant_id == tenant,
        WcFeedItem.app_id == app_id,
        WcFeedItem.status == "objected",
    )
    if excluding is not None:
        query = query.where(WcFeedItem.id != excluding)
    return list((await session.execute(query)).scalars())


async def item_for_release(session: AsyncSession, release: Release) -> WcFeedItem | None:
    """The feed item of ``release`` (at most one)."""
    return (
        await session.execute(
            select(WcFeedItem).where(
                WcFeedItem.tenant_id == release.tenant_id, WcFeedItem.release_id == release.id
            )
        )
    ).scalar_one_or_none()


async def mirror_review_approval(session: AsyncSession, release: Release, now: datetime) -> None:
    """A ``case_by_case`` item follows the review that the works council approved."""
    item = await item_for_release(session, release)
    if item is not None and item.status == "awaiting_decision":
        item.status = "agreed"
        item.decided_at = now


async def hold_code(session: AsyncSession, release: Release) -> str | None:
    """Why ``release`` may not be promoted yet, or ``None``.

    ``works_council_objection`` while an objection stands;
    ``works_council_pending`` while an item in hold mode waits for its deadline.
    """
    item = await item_for_release(session, release)
    # An objection is against the app's processing, not against one version:
    # while any item of the app stands objected, no release of the app goes
    # live, so republishing cannot reset the objection to silence-means-consent
    # (RT-03, third review round).
    if await objected_items(session, release.tenant_id, release.app_id):
        return "works_council_objection"
    if item is None:
        return None
    if item.status == "open" and (item.summary or {}).get("feed_mode") != "live_during_period":
        return "works_council_pending"
    return None
