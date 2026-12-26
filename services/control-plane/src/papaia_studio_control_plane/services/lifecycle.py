"""Lifecycle after release (spec 6.4, docs/governance/lifecycle.md).

Handover (joiner-mover-leaver), recertification, inactivity, qualification
lapse and review SLAs. Everything here is idempotent and takes ``now`` as a
parameter: the scheduler calls these functions periodically, tests call them
with a fixed clock.

Notifications are app-related ("App X needs a new owner") and never state
the personal reason (leaver, mover, lapsed qualification) - the reason is
kept on the task for audit only and is not written into the trail.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, forbidden, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    HandoverTask,
    LegacyTool,
    PersonalApp,
    PrincipalRecord,
    QualificationEvidence,
    Recertification,
    Release,
    Review,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import approval_debt, approval_rules, shares
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_control_plane.services.approval_debt import POST_REVIEW_ACTOR
from papaia_studio_control_plane.services.common import (
    app_owner_level,
    get_app,
    lock_apps,
    owner_subs,
    recert_interval,
)
from papaia_studio_control_plane.services.notifications import (
    notify,
    notify_approvers,
    notify_role,
)
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.principals import is_team_member, principal_from_cache
from papaia_studio_control_plane.services.tenant_settings import load_tenant_settings
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.qualification import add_months, qualification_status
from papaia_studio_core.risk import RiskTier, class_tier

__all__ = [
    "complete_handover",
    "confirm_recertification",
    "expire_handovers",
    "handle_leaver",
    "handle_mover",
    "mark_keep",
    "mark_seasonal",
    "open_handover",
    "run_inactivity",
    "run_qualification_lapse",
    "run_recertifications",
    "run_review_sla",
]

RECERT_QUESTIONS = ("purpose", "audience", "scopes", "retention", "criticality")
_ACTIVE_APP_STATES = ("released", "in_review", "frozen")


async def _app_owner_subs(session: AsyncSession, app: App) -> list[str]:
    rows = await session.execute(
        select(AppOwner.sub).where(AppOwner.tenant_id == app.tenant_id, AppOwner.app_id == app.id)
    )
    return sorted(set(rows.scalars()))


async def open_handover(  # noqa: PLR0913 - task facts
    ctx: AppContext,
    session: AsyncSession,
    *,
    tenant: str,
    from_sub: str,
    trigger: str,
    now: datetime,
    app: App | None = None,
    legacy_tool: LegacyTool | None = None,
) -> HandoverTask | None:
    """Create a handover task unless one is already open for the item."""
    query = select(HandoverTask.id).where(
        HandoverTask.tenant_id == tenant, HandoverTask.status == "open"
    )
    if app is not None:
        query = query.where(HandoverTask.app_id == app.id)
        team = app.team
    elif legacy_tool is not None:
        query = query.where(HandoverTask.legacy_tool_id == legacy_tool.id)
        team = legacy_tool.team
    else:  # pragma: no cover - programming error
        raise ValueError("handover needs an app or a legacy tool")
    if (await session.execute(query)).first() is not None:
        return None
    task = HandoverTask(
        tenant_id=tenant,
        app_id=app.id if app is not None else None,
        legacy_tool_id=legacy_tool.id if legacy_tool is not None else None,
        from_sub=from_sub,
        team=team,
        trigger=trigger,
        deadline=now + timedelta(days=ctx.settings.handover_deadline_days),
        status="open",
    )
    session.add(task)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.HANDOVER_CREATED,
        actor_sub=None,
        now=now,
        subject={
            "task_id": str(task.id),
            "app_id": str(app.id) if app else None,
            "legacy_tool_id": str(legacy_tool.id) if legacy_tool else None,
        },
        data={"deadline": task.deadline},
    )
    recipients: Iterable[str]
    if app is not None:
        recipients = [s for s in await _app_owner_subs(session, app) if s != from_sub]
    else:
        assert legacy_tool is not None  # noqa: S101 - narrowed above
        recipients = [s for s in [legacy_tool.deputy_sub] if s and s != from_sub]
    for sub in recipients:
        await notify(
            session,
            tenant,
            sub,
            "handover.required",
            app_id=app.id if app else None,
            data={"task_id": str(task.id), "deadline": task.deadline.isoformat()},
        )
    await notify_role(
        session,
        tenant,
        Role.INVENTORY_ADMIN,
        "handover.required",
        app_id=app.id if app else None,
        data={"task_id": str(task.id), "deadline": task.deadline.isoformat()},
    )
    return task


async def _owned(
    session: AsyncSession, tenant: str, sub: str
) -> tuple[list[App], list[LegacyTool]]:
    app_ids = (
        (
            await session.execute(
                select(AppOwner.app_id).where(AppOwner.tenant_id == tenant, AppOwner.sub == sub)
            )
        )
        .scalars()
        .all()
    )
    apps = (
        (
            await session.execute(
                select(App).where(
                    App.tenant_id == tenant,
                    App.id.in_(app_ids),
                    App.state != "archived",
                )
            )
        )
        .scalars()
        .all()
    )
    tools = (
        (
            await session.execute(
                select(LegacyTool).where(
                    LegacyTool.tenant_id == tenant,
                    LegacyTool.status != "decommissioned",
                    or_(LegacyTool.accountable_sub == sub, LegacyTool.deputy_sub == sub),
                )
            )
        )
        .scalars()
        .all()
    )
    return list(apps), list(tools)


async def handle_leaver(
    ctx: AppContext, session: AsyncSession, tenant: str, sub: str, now: datetime
) -> int:
    """Deactivate a principal and open handover tasks for everything they own."""
    record = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()
    if record is not None:
        if not record.active:
            return 0
        record.active = False
        record.deactivated_at = now
    # Favourites and recently used apps are the person's own convenience (ADR-0063).
    await session.execute(
        delete(PersonalApp).where(PersonalApp.tenant_id == tenant, PersonalApp.sub == sub)
    )
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.PRINCIPAL_DEACTIVATED,
        actor_sub=None,
        now=now,
        subject={"principal": await ctx.trail.pseudonymize(session, tenant, sub)},
    )
    apps, tools = await _owned(session, tenant, sub)
    created = 0
    for app in apps:
        if await open_handover(
            ctx, session, tenant=tenant, from_sub=sub, trigger="leaver", now=now, app=app
        ):
            created += 1
    for tool in tools:
        if await open_handover(
            ctx, session, tenant=tenant, from_sub=sub, trigger="leaver", now=now, legacy_tool=tool
        ):
            created += 1
    return created


async def handle_mover(
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    sub: str,
    left_teams: set[str],
    now: datetime,
) -> int:
    """Open handover tasks for items of teams the principal left."""
    if not left_teams:
        return 0
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.PRINCIPAL_MOVED,
        actor_sub=None,
        now=now,
        subject={"principal": await ctx.trail.pseudonymize(session, tenant, sub)},
    )
    apps, tools = await _owned(session, tenant, sub)
    created = 0
    for app in apps:
        if app.team in left_teams and await open_handover(
            ctx, session, tenant=tenant, from_sub=sub, trigger="mover", now=now, app=app
        ):
            created += 1
    for tool in tools:
        if tool.team in left_teams and await open_handover(
            ctx, session, tenant=tenant, from_sub=sub, trigger="mover", now=now, legacy_tool=tool
        ):
            created += 1
    return created


async def complete_handover(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    task_id: uuid.UUID,
    accountable: str,
    deputy: str | None,
) -> HandoverTask:
    """Hand over to new owners (team members, remaining owners or inventory admins)."""
    task = (
        await session.execute(
            select(HandoverTask)
            .where(HandoverTask.tenant_id == actor.tenant, HandoverTask.id == task_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if task is None:
        raise not_found("handover task")
    if task.status != "open":
        raise conflict("task_closed", "The handover task is already closed.")
    allowed = actor.has_role(Role.INVENTORY_ADMIN) or await is_team_member(
        session, actor.tenant, task.team, actor.principal
    )
    if not allowed:
        raise forbidden("handover_not_allowed", "Only the team can take over this item.")
    now = ctx.clock()
    if task.app_id is not None:
        await app_service.set_owners(
            ctx, session, actor, task.app_id, accountable, deputy, authorized=True
        )
    else:
        tool = await session.get(LegacyTool, task.legacy_tool_id)
        if tool is None:  # pragma: no cover - foreign key
            raise not_found("legacy tool")
        if await principal_from_cache(session, ctx.signer, actor.tenant, accountable) is None:
            raise unprocessable("owner_unknown", "Owners must be active, known accounts.")
        tool.accountable_sub = accountable
        tool.deputy_sub = deputy
        tool.updated_at = now
    task.status = "completed"
    task.completed_by = actor.sub
    task.completed_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.HANDOVER_COMPLETED,
        actor_sub=actor.sub,
        now=now,
        subject={"task_id": str(task.id)},
    )
    await session.flush()
    return task


async def expire_handovers(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """After the deadline: freeze shared apps, archive private apps (all tenants)."""
    tasks = (
        (
            await session.execute(
                select(HandoverTask).where(
                    HandoverTask.status == "open", HandoverTask.deadline < now
                )
            )
        )
        .scalars()
        .all()
    )
    for task in tasks:
        task.status = "expired"
        if task.app_id is None:
            await notify_role(
                session,
                task.tenant_id,
                Role.INVENTORY_ADMIN,
                "handover.expired",
                data={"task_id": str(task.id)},
            )
            continue
        app = await session.get(App, task.app_id)
        if app is None:  # pragma: no cover - foreign key
            continue
        if app.reach == "private":
            await app_service.set_archived(ctx, session, app, archived=True, actor_sub=None)
        else:
            await app_service.set_frozen(
                ctx, session, app, frozen=True, actor_sub=None, reason="handover_expired"
            )
    return len(tasks)


# ---------------------------------------------------------------------------
# recertification
# ---------------------------------------------------------------------------


def _tool_interval(tool: LegacyTool) -> int:
    return recert_interval(class_tier(parse_data_class(tool.data_class)))


async def run_recertifications(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Create due recertifications, escalate overdue ones, freeze after the grace period."""
    horizon = now + timedelta(days=30)
    grace = timedelta(days=ctx.settings.recertification_grace_days)
    changes = 0
    apps = (
        (
            await session.execute(
                select(App).where(
                    App.state.in_(_ACTIVE_APP_STATES),
                    App.next_recert_due_at.is_not(None),
                    App.next_recert_due_at <= horizon,
                )
            )
        )
        .scalars()
        .all()
    )
    for app in apps:
        assert app.next_recert_due_at is not None  # noqa: S101 - filtered in SQL
        exists = (
            await session.execute(
                select(Recertification.id).where(
                    Recertification.tenant_id == app.tenant_id,
                    Recertification.app_id == app.id,
                    Recertification.status.in_(("open", "escalated")),
                )
            )
        ).first()
        if exists is None:
            session.add(
                Recertification(
                    tenant_id=app.tenant_id, app_id=app.id, due_at=app.next_recert_due_at
                )
            )
            for sub in await _app_owner_subs(session, app):
                await notify(
                    session,
                    app.tenant_id,
                    sub,
                    "recertification.due",
                    app_id=app.id,
                    data={"due_at": app.next_recert_due_at.isoformat()},
                )
            changes += 1
    tools = (
        (
            await session.execute(
                select(LegacyTool).where(
                    LegacyTool.status != "decommissioned",
                    LegacyTool.next_recert_due_at.is_not(None),
                    LegacyTool.next_recert_due_at <= horizon,
                )
            )
        )
        .scalars()
        .all()
    )
    for tool in tools:
        assert tool.next_recert_due_at is not None  # noqa: S101
        exists = (
            await session.execute(
                select(Recertification.id).where(
                    Recertification.tenant_id == tool.tenant_id,
                    Recertification.legacy_tool_id == tool.id,
                    Recertification.status.in_(("open", "escalated")),
                )
            )
        ).first()
        if exists is None:
            session.add(
                Recertification(
                    tenant_id=tool.tenant_id, legacy_tool_id=tool.id, due_at=tool.next_recert_due_at
                )
            )
            await notify(
                session,
                tool.tenant_id,
                tool.accountable_sub,
                "recertification.due",
                data={"legacy_tool_id": str(tool.id)},
            )
            changes += 1
    await session.flush()
    overdue = (
        (
            await session.execute(
                select(Recertification).where(
                    Recertification.status.in_(("open", "escalated")), Recertification.due_at < now
                )
            )
        )
        .scalars()
        .all()
    )
    for recert in overdue:
        if recert.status == "open":
            recert.status = "escalated"
            recert.escalated_at = now
            await notify_role(
                session,
                recert.tenant_id,
                Role.INVENTORY_ADMIN,
                "recertification.overdue",
                app_id=recert.app_id,
                data={"recertification_id": str(recert.id)},
            )
            changes += 1
        elif recert.due_at + grace < now:
            recert.status = "expired"
            if recert.app_id is not None:
                frozen_app = await session.get(App, recert.app_id)
                if frozen_app is not None:
                    await app_service.set_frozen(
                        ctx,
                        session,
                        frozen_app,
                        frozen=True,
                        actor_sub=None,
                        reason="recertification",
                    )
            changes += 1
    return changes


async def confirm_recertification(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    recert_id: uuid.UUID,
    answers: dict[str, bool],
) -> Recertification:
    """Owner confirms purpose, audience, scopes, retention and criticality."""
    recert = (
        await session.execute(
            select(Recertification)
            .where(Recertification.tenant_id == actor.tenant, Recertification.id == recert_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if recert is None:
        raise not_found("recertification")
    if recert.status not in {"open", "escalated", "expired"}:
        raise conflict("recertification_closed", "The recertification is already closed.")
    if set(answers) != set(RECERT_QUESTIONS) or not all(answers.values()):
        raise unprocessable(
            "recertification_incomplete",
            "Confirm every item; if something changed, publish a new version instead.",
            required=list(RECERT_QUESTIONS),
        )
    now = ctx.clock()
    if recert.app_id is not None:
        app = await session.get(App, recert.app_id)
        if app is None or actor.sub not in await _app_owner_subs(session, app):
            raise not_found("recertification")
        app.next_recert_due_at = add_months(now, recert_interval(RiskTier(app.tier or "G")))
        if app.state == "frozen":
            open_task = (
                await session.execute(
                    select(HandoverTask.id).where(
                        HandoverTask.tenant_id == app.tenant_id,
                        HandoverTask.app_id == app.id,
                        HandoverTask.status.in_(("open", "expired")),
                    )
                )
            ).first()
            if open_task is None:
                await app_service.set_frozen(
                    ctx,
                    session,
                    app,
                    frozen=False,
                    actor_sub=actor.sub,
                    reason="recertified",
                    lifts={"recertification"},
                )
    else:
        tool = await session.get(LegacyTool, recert.legacy_tool_id)
        if tool is None or actor.sub not in {tool.accountable_sub, tool.deputy_sub}:
            raise not_found("recertification")
        tool.next_recert_due_at = add_months(now, _tool_interval(tool))
    recert.status = "confirmed"
    recert.answers = dict(answers)
    recert.confirmed_by = actor.sub
    recert.confirmed_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.RECERT_CONFIRMED,
        actor_sub=actor.sub,
        now=now,
        subject={
            "recertification_id": str(recert.id),
            "app_id": str(recert.app_id) if recert.app_id else None,
            "legacy_tool_id": str(recert.legacy_tool_id) if recert.legacy_tool_id else None,
        },
    )
    await session.flush()
    return recert


# ---------------------------------------------------------------------------
# inactivity
# ---------------------------------------------------------------------------


async def run_inactivity(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """90 days without use: reminder, second reminder, then archive (all tenants)."""
    second = timedelta(days=ctx.settings.inactivity_second_reminder_days)
    apps = (await session.execute(select(App).where(App.state == "released"))).scalars().all()
    changes = 0
    for app in apps:
        threshold = timedelta(days=365 if app.seasonal else ctx.settings.inactivity_days)
        last = app.last_used_at or app.created_at
        if now - last < threshold:
            continue
        reminded = app.inactivity_reminded_at
        if app.inactivity_reminders == 0 or (
            app.inactivity_reminders == 1 and reminded is not None and now - reminded >= second
        ):
            app.inactivity_reminders += 1
            app.inactivity_reminded_at = now
            for sub in await _app_owner_subs(session, app):
                await notify(
                    session,
                    app.tenant_id,
                    sub,
                    "app.inactive",
                    app_id=app.id,
                    data={"options": ["keep", "seasonal", "archive"]},
                )
            changes += 1
        elif app.inactivity_reminders >= 2 and reminded is not None and now - reminded >= second:  # noqa: PLR2004
            await app_service.set_archived(ctx, session, app, archived=True, actor_sub=None)
            changes += 1
    return changes


async def mark_keep(ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> App:
    """Owner keeps the app: resets the inactivity timer."""
    app = await _owned_app(session, actor, app_id)
    app.last_used_at = ctx.clock()
    app.inactivity_reminders = 0
    app.inactivity_reminded_at = None
    return app


async def mark_seasonal(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID
) -> App:
    """Owner marks the app as seasonal: checked yearly instead of after 90 days."""
    app = await mark_keep(ctx, session, actor, app_id)
    app.seasonal = True
    return app


async def _owned_app(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> App:
    app = (
        await session.execute(select(App).where(App.tenant_id == actor.tenant, App.id == app_id))
    ).scalar_one_or_none()
    if app is None or actor.sub not in await _app_owner_subs(session, app):
        raise not_found("app")
    return app


# ---------------------------------------------------------------------------
# qualification lapse, review SLA
# ---------------------------------------------------------------------------


async def run_qualification_lapse(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Reminders before expiry; after grace, handover for apps the owner no longer qualifies for."""
    changes = 0
    rows = (
        (
            await session.execute(
                select(QualificationEvidence).where(
                    QualificationEvidence.revoked_at.is_(None),
                    QualificationEvidence.valid_until.is_not(None),
                    QualificationEvidence.valid_until > now - timedelta(days=400),
                )
            )
        )
        .scalars()
        .all()
    )
    subjects: set[tuple[str, str]] = set()
    for row in rows:
        assert row.valid_until is not None  # noqa: S101 - filtered in SQL
        preset = await active_preset(ctx, session, row.tenant_id)
        remaining = row.valid_until - now
        due = [
            d for d in sorted(preset.qualification.reminder_days) if remaining <= timedelta(days=d)
        ]
        if (
            due
            and remaining > timedelta(0)
            and (row.reminded_days is None or due[0] < row.reminded_days)
        ):
            row.reminded_days = due[0]
            await notify(
                session,
                row.tenant_id,
                row.sub,
                "qualification.expiring",
                data={"days": due[0], "level": f"Q{row.level}"},
            )
            changes += 1
        grace_end = row.valid_until + timedelta(days=preset.qualification.grace_days)
        if now >= grace_end:
            subjects.add((row.tenant_id, row.sub))
    for tenant, sub in sorted(subjects):
        principal = await principal_from_cache(session, ctx.signer, tenant, sub)
        if principal is None:
            continue
        preset = await active_preset(ctx, session, tenant)
        status = qualification_status(
            principal.qualifications,
            now,
            baseline=preset.baseline_level,
            grace_days=preset.qualification.grace_days,
        )
        apps, _ = await _owned(session, tenant, sub)
        for app in apps:
            if (
                app.reach != "private"
                and status.maintenance_level < app_owner_level(app)
                and await open_handover(
                    ctx,
                    session,
                    tenant=tenant,
                    from_sub=sub,
                    trigger="qualification",
                    now=now,
                    app=app,
                )
            ):
                changes += 1
    return changes


async def run_review_sla(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Notify approver roles once when a review passes its target SLA."""
    rows = (
        (
            await session.execute(
                select(Review).where(
                    Review.status == "open",
                    Review.due_at < now,
                    Review.overdue_notified_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for review in rows:
        review.overdue_notified_at = now
        preset = await active_preset(ctx, session, review.tenant_id)
        await notify_approvers(
            session,
            review.tenant_id,
            approval_rules.entries_of(review),
            preset.review_fallback.notify_roles,
            "review.overdue",
            app_id=review.app_id,
            data={"review_id": str(review.id)},
        )
    return len(rows)


def legacy_recert_due(now: datetime, data_class: DataClass) -> datetime:
    """First recertification date of a newly registered legacy tool."""
    return add_months(now, recert_interval(class_tier(data_class)))


async def _owing_release(session: AsyncSession, app: App, reviewed: Release) -> Release | None:
    """The live version that owes the review of ``reviewed``, if any."""
    if app.current_release_id is None or app.current_release_id == reviewed.id:
        return reviewed if app.current_release_id is not None else None
    current = await session.get(Release, app.current_release_id)
    if current is None or current.number < reviewed.number:
        return None  # rolled back to an earlier version
    return None if await approval_debt.met_requirement(session, current) else current


async def run_post_review_revert(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Turn releases with an overdue post-review back to private (M9, ADR-0037).

    Small organisations let T and H releases go live before the review
    (``post_review``). When nobody reviews in time and the preset says
    ``on_overdue: revert_private``, the job writes a system release with the
    same bundle and digest but reach ``private`` and promotes it, so only the
    owners keep using the app; the owners and the tenant's escalation contact
    are told. The open review stays open: approving it lets the owners
    request the wider reach again. Presets with ``notify`` keep the 0.1
    behaviour (``run_review_sla``).

    The version that is live now is turned back, also when it is a successor
    of the one the review names (versions of earlier Studio releases did not
    take the open review along).
    """
    overdue = (Review.kind == "post", Review.status == "open", Review.due_at < now)
    # The apps first, before a review or the trail; what changed meanwhile is asked again.
    apps = (await session.execute(select(Review.app_id).where(*overdue))).scalars().all()
    await lock_apps(session, apps)
    rows = (
        await session.execute(
            select(Review, Release)
            .join(Release, Release.id == Review.release_id)
            .where(*overdue, Review.app_id.in_(apps))
            .with_for_update(of=Review)
            .execution_options(populate_existing=True)
        )
    ).all()
    reverted = 0
    for review, reviewed in rows:
        preset = await active_preset(ctx, session, review.tenant_id)
        if (review.on_overdue or preset.post_review.on_overdue) != "revert_private":
            continue
        app = await get_app(session, review.tenant_id, review.app_id, for_update=True)
        release = await _owing_release(session, app, reviewed)
        if release is None:
            continue
        manifest = dict(release.manifest or {})
        spec = dict(manifest.get("spec") or {})
        if (spec.get("visibility") or {}).get("reach") == "private" and not await shares.is_shared(
            session, app
        ):
            continue
        spec["visibility"] = {"reach": "private"}
        manifest["spec"] = spec
        number = (
            await session.execute(
                select(func.max(Release.number)).where(
                    Release.tenant_id == app.tenant_id, Release.app_id == app.id
                )
            )
        ).scalar_one()
        private = Release(
            tenant_id=release.tenant_id,
            app_id=release.app_id,
            number=int(number or 0) + 1,
            commit_sha=release.commit_sha,
            digest=release.digest,
            bundle_digest=release.bundle_digest,
            manifest=manifest,
            sbom=release.sbom,
            check_report=release.check_report,
            risk=release.risk,
            diff=[],
            tier=release.tier,
            data_class=release.data_class,
            approved_scopes=release.approved_scopes,
            tool_pins=release.tool_pins,
            prompt_digests=release.prompt_digests,
            dependencies=release.dependencies,
            author_snapshot=release.author_snapshot,
            reviewed=False,
            sampled=release.sampled,
            promote_on_approval=False,
            status=release.status,
            requested_by=POST_REVIEW_ACTOR,
            previous_release_id=release.id,
            promoted_at=now,
        )
        session.add(private)
        await session.flush()
        suspended = await app_service.turn_private(ctx, session, app, private, now)
        await ctx.trail.append(
            session,
            tenant=app.tenant_id,
            event_type=TrailEventType.RELEASE_POST_REVIEW_REVERTED,
            actor_sub=POST_REVIEW_ACTOR,
            now=now,
            subject={"app_id": str(app.id), "release_id": str(release.id)},
            data={
                "private_release_id": str(private.id),
                "review_id": str(review.id),
                "shares_waiting": suspended,
            },
        )
        owners = await owner_subs(session, app)
        for sub in sorted(set(owners.values())):
            await notify(
                session,
                app.tenant_id,
                sub,
                "release.post_review_reverted",
                app_id=app.id,
                data={"release_id": str(release.id)},
            )
        contact = (await load_tenant_settings(session, app.tenant_id)).escalation_contact
        if contact and contact in Role._value2member_map_:
            await notify_role(
                session,
                app.tenant_id,
                Role(contact),
                "release.post_review_reverted",
                app_id=app.id,
                data={"release_id": str(release.id)},
            )
        reverted += 1
    return reverted
