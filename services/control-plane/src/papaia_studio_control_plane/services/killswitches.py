"""Kill switches (spec 6.5, docs/governance/lifecycle.md).

Triggering needs only the ``killswitch`` role (speed matters); it must be
confirmed within 48 hours, otherwise the switch is escalated. Lifting takes
two steps (spec S-06 no. 1, KE-15): one call requests it with a reason, a
second call completes it; until then the switch stays active. Whether the
person who triggered the switch or asked for lifting may confirm or complete
it herself follows the platform four-eyes setting (Fidonis/papaia#808): on,
a different person must; off, she may, flagged ``selbstfreigabe: true``.
Every change increments the
tenant's version counter in ``kill_switch_state`` with an upsert whose row
lock is held until commit, so versions become visible in commit order.

The gateway polls ``/internal/v1/killswitch/version`` (the sum of all tenant
versions, which is monotonic) every second and refetches the set when it
changes. The set endpoint reads the version *before* the switches: if a
change commits in between, the gateway sees the new switches with the old
version and simply refetches on the next poll, so it can never keep a stale
set under a current version.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType, lock_tenant_state
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    AppUsageDaily,
    Connector,
    KillSwitch,
    KillSwitchState,
    Release,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import four_eyes
from papaia_studio_control_plane.services.notifications import notify, notify_role
from papaia_studio_control_plane.services.principals import identity_links
from papaia_studio_core.platform_services import is_source_target, origin_matches
from papaia_studio_core.policy import KillLevel, KillSwitchSet
from papaia_studio_core.policy import KillSwitch as CoreKillSwitch

__all__ = [
    "SYSTEM_CREATOR",
    "Impact",
    "activate",
    "active_set",
    "affected_apps",
    "confirm",
    "escalate_unconfirmed",
    "lift",
    "preview",
    "total_version",
    "trigger",
]


def _scope_matches(pattern: str, scope_text: str) -> bool:
    """Same prefix semantics as the gateway (``papaia_studio_core.policy.KillSwitch``)."""
    return (
        scope_text == pattern
        or scope_text.startswith(pattern + ":")
        or scope_text.startswith(pattern + "/")
    )


async def _bump(session: AsyncSession, tenant: str) -> int:
    await lock_tenant_state(session, tenant)  # lock order: trail, then the row
    stmt = (
        insert(KillSwitchState)
        .values(tenant_id=tenant, version=1, policy_version=0)
        .on_conflict_do_update(
            index_elements=["tenant_id"], set_={"version": KillSwitchState.version + 1}
        )
        .returning(KillSwitchState.version)
    )
    return int((await session.execute(stmt)).scalar_one())


async def bump_version(session: AsyncSession, tenant: str) -> int:
    """Bump the tenant's kill version so pollers re-read (revocations, M6)."""
    return await _bump(session, tenant)


async def total_version(session: AsyncSession, tenant: str | None = None) -> int:
    """Monotonic version (all tenants, or one tenant)."""
    query = select(func.coalesce(func.sum(KillSwitchState.version), 0))
    if tenant is not None:
        query = query.where(KillSwitchState.tenant_id == tenant)
    return int((await session.execute(query)).scalar_one())


async def total_policy_version(session: AsyncSession, tenant: str | None = None) -> int:
    """Monotonic policy version (all tenants, or one tenant)."""
    query = select(func.coalesce(func.sum(KillSwitchState.policy_version), 0))
    if tenant is not None:
        query = query.where(KillSwitchState.tenant_id == tenant)
    return int((await session.execute(query)).scalar_one())


async def active_set(session: AsyncSession, tenant: str | None = None) -> KillSwitchSet:
    """Active switches as a core set (version read first, see module docstring)."""
    version = await total_version(session, tenant)
    query = select(KillSwitch).where(KillSwitch.active.is_(True))
    if tenant is not None:
        query = query.where(KillSwitch.tenant_id == tenant)
    rows = (await session.execute(query)).scalars().all()
    return KillSwitchSet.of(
        (CoreKillSwitch(row.tenant_id, KillLevel(row.level), row.target) for row in rows),
        version=version,
    )


@dataclass(frozen=True, slots=True)
class Impact:
    """Aggregated impact preview. Users below k are reported as ``None``."""

    apps: int
    users: int | None
    high_criticality_apps: list[str]


async def affected_apps(
    session: AsyncSession, tenant: str, level: KillLevel, target: str
) -> list[App]:
    apps = (await session.execute(select(App).where(App.tenant_id == tenant))).scalars().all()
    if level is KillLevel.TENANT:
        return list(apps) if target == tenant else []
    if level is KillLevel.APP:
        return [a for a in apps if str(a.id) == target]
    if level is KillLevel.OWNER:
        owned = set(
            (
                await session.execute(
                    select(AppOwner.app_id).where(
                        AppOwner.tenant_id == tenant, AppOwner.sub == target
                    )
                )
            ).scalars()
        )
        return [a for a in apps if a.id in owned]
    sourced: set[str] = set()
    if level is KillLevel.SOURCE:
        origins = await session.execute(
            select(Connector.name, Connector.origin).where(
                Connector.tenant_id == tenant, Connector.origin.is_not(None)
            )
        )
        sourced = {name for name, origin in origins if origin_matches(target, origin)}
    releases = {
        r.id: r
        for r in (
            await session.execute(
                select(Release).where(
                    Release.tenant_id == tenant,
                    Release.id.in_([a.current_release_id for a in apps if a.current_release_id]),
                )
            )
        ).scalars()
    }
    result: list[App] = []
    for app in apps:
        release = releases.get(app.current_release_id) if app.current_release_id else None
        if release is None:
            continue
        scopes = [str(s) for s in release.approved_scopes]
        if (
            (level is KillLevel.RELEASE and str(release.id) == target)
            or (
                level is KillLevel.CONNECTOR
                and any(s.startswith(f"tool:{target}/") for s in scopes)
            )
            or (
                level is KillLevel.SOURCE
                and any(s.startswith(f"tool:{name}/") for name in sourced for s in scopes)
            )
            or (level is KillLevel.VIEW and f"view:{target}" in scopes)
            or (level is KillLevel.SCOPE and any(_scope_matches(target, s) for s in scopes))
        ):
            result.append(app)
    return result


async def preview(
    ctx: AppContext, session: AsyncSession, actor: Actor, level: KillLevel, target: str
) -> Impact:
    """Impact preview: number of apps and (aggregated) users, high-criticality apps by name."""
    actor.require_role(Role.KILLSWITCH)
    apps = await affected_apps(session, actor.tenant, level, target)
    since = ctx.clock().date() - timedelta(days=30)
    users = 0
    if apps:
        users = int(
            (
                await session.execute(
                    select(func.coalesce(func.max(AppUsageDaily.distinct_users), 0)).where(
                        AppUsageDaily.tenant_id == actor.tenant,
                        AppUsageDaily.app_id.in_([a.id for a in apps]),
                        AppUsageDaily.day >= since,
                    )
                )
            ).scalar_one()
        )
    k = ctx.settings.metrics_k_min
    return Impact(
        apps=len(apps),
        users=users if users >= k else None,
        high_criticality_apps=sorted(a.name for a in apps if a.criticality == "high"),
    )


async def trigger(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    level: KillLevel,
    target: str,
    reason: str,
) -> KillSwitch:
    """Activate a kill switch (no four eyes; confirmation follows)."""
    actor.require_role(Role.KILLSWITCH)
    if level is KillLevel.TENANT and target != actor.tenant:
        raise unprocessable("invalid_target", "A tenant switch must target your tenant.")
    if level is KillLevel.SOURCE and not is_source_target(target):
        raise unprocessable(
            "invalid_target", "A source switch targets platform:<add-on> or platform:<add-on>/<id>."
        )
    return await activate(
        ctx, session, actor.tenant, level, target, reason, created_by=actor.sub, actor_sub=actor.sub
    )


#: ``created_by`` of switches the platform raises itself (anomaly response).
SYSTEM_CREATOR = "system:anomaly"


async def activate(  # noqa: PLR0913 - switch facts
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    level: KillLevel,
    target: str,
    reason: str,
    *,
    created_by: str,
    actor_sub: str | None,
) -> KillSwitch:
    """Write an active switch, bump the version, stop affected apps and notify.

    Used by people with the ``killswitch`` role and by the automatic anomaly
    response (``created_by`` :data:`SYSTEM_CREATOR`, no actor). Either way a
    person holding the role must confirm within the deadline.
    """
    try:
        CoreKillSwitch(tenant, level, target)
    except ValueError as exc:
        raise unprocessable("invalid_target", str(exc)) from exc
    now = ctx.clock()
    row = KillSwitch(
        tenant_id=tenant,
        level=level.value,
        target=target,
        reason=reason,
        active=True,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    version = await _bump(session, tenant)
    affected = await affected_apps(session, tenant, level, target)
    if level is KillLevel.APP:
        for app in affected:
            app.state = "killed"
            app.updated_at = now
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.KILL_TRIGGERED,
        actor_sub=actor_sub,
        now=now,
        # An owner-level target is a user's subject id: the trail is immutable
        # and must stay pseudonymous (spec section 7), so it records the
        # re-identifiable pseudonym instead (break-glass mapping stored).
        subject={
            "killswitch_id": str(row.id),
            "level": level.value,
            "target": (
                await ctx.trail.pseudonymize(session, tenant, target)
                if level is KillLevel.OWNER
                else target
            ),
        },
        data={
            "version": version,
            "affected_apps": len(affected),
            **({"automatic": True} if actor_sub is None else {}),
        },
    )
    await notify_role(
        session,
        tenant,
        Role.KILLSWITCH,
        "killswitch.confirmation_required",
        data={"killswitch_id": str(row.id)},
    )
    for app in affected:
        owners = (
            await session.execute(
                select(AppOwner.sub).where(AppOwner.tenant_id == tenant, AppOwner.app_id == app.id)
            )
        ).scalars()
        for sub in sorted(set(owners)):
            await notify(session, tenant, sub, "app.stopped", app_id=app.id)
    return row


async def _get(session: AsyncSession, actor: Actor, switch_id: uuid.UUID) -> KillSwitch:
    row = (
        await session.execute(
            select(KillSwitch)
            .where(KillSwitch.tenant_id == actor.tenant, KillSwitch.id == switch_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("kill switch")
    return row


async def confirm(
    ctx: AppContext, session: AsyncSession, actor: Actor, switch_id: uuid.UUID
) -> KillSwitch:
    """Confirmation (second person; the one who set it while four eyes are off)."""
    actor.require_role(Role.KILLSWITCH)
    row = await _get(session, actor, switch_id)
    if row.confirmed_at is not None:
        raise conflict("already_confirmed", "The kill switch is already confirmed.")
    flag = four_eyes.decide_own(
        ctx.settings,
        own=await _same_person(session, actor, row.created_by),
        detail="A second person must confirm the kill switch.",
    )
    now = ctx.clock()
    row.confirmed_by = actor.sub
    row.confirmed_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.KILL_CONFIRMED,
        actor_sub=actor.sub,
        now=now,
        subject={"killswitch_id": str(row.id)},
        data=dict(flag),
    )
    return row


async def _same_person(session: AsyncSession, actor: Actor, sub: str) -> bool:
    """Whether ``sub`` is the actor, also under another account of the same person."""
    if sub == actor.sub:
        return True
    links = await identity_links(session, actor.tenant, [sub])
    other = links.get(sub)
    return (f"person:{other}" if other else f"sub:{sub}") == actor.principal.identity_key


async def lift(
    ctx: AppContext, session: AsyncSession, actor: Actor, switch_id: uuid.UUID, reason: str
) -> KillSwitch:
    """Request or complete lifting an active kill switch (reason required, KE-15).

    Setting a switch needs nobody else (speed matters in an incident), lifting
    it takes two calls: the first records the request and leaves the switch
    active, the second completes it. While the platform four-eyes setting is
    on, neither the person who asked nor the person who set the switch
    completes it, under any of her accounts (S-06 Nr. 1), and every refusal is
    on the record (``kill.lift_denied``). While it is off, she may complete it
    herself, flagged ``selbstfreigabe: true`` (Fidonis/papaia#808).
    """
    actor.require_role(Role.KILLSWITCH)
    row = await _get(session, actor, switch_id)
    if not row.active:
        raise conflict("not_active", "The kill switch is not active.")
    now = ctx.clock()
    if row.lift_requested_by is None:
        row.lift_requested_by = actor.sub
        row.lift_requested_at = now
        row.lift_request_reason = reason
        await ctx.trail.append(
            session,
            tenant=actor.tenant,
            event_type=TrailEventType.KILL_LIFT_REQUESTED,
            actor_sub=actor.sub,
            now=now,
            subject={"killswitch_id": str(row.id)},
        )
        await notify_role(
            session,
            actor.tenant,
            Role.KILLSWITCH,
            "killswitch.lift_requested",
            data={"killswitch_id": str(row.id)},
        )
        return row
    own = await _same_person(session, actor, row.lift_requested_by) or await _same_person(
        session, actor, row.created_by
    )
    try:
        flag = four_eyes.decide_own(
            ctx.settings, own=own, detail="A second person must complete lifting the switch."
        )
    except ProblemError as error:
        error.audit.append(
            {
                "tenant": actor.tenant,
                "event_type": TrailEventType.KILL_LIFT_DENIED,
                "actor_sub": actor.sub,
                "now": now,
                "subject": {"killswitch_id": str(row.id)},
                "data": {"reason": "same_person"},
            }
        )
        raise
    row.active = False
    row.lifted_by = actor.sub
    row.lifted_at = now
    row.lift_reason = reason
    await session.flush()
    version = await _bump(session, actor.tenant)
    if row.level == KillLevel.APP.value:
        still_killed = (
            await session.execute(
                select(KillSwitch.id).where(
                    KillSwitch.tenant_id == actor.tenant,
                    KillSwitch.level == KillLevel.APP.value,
                    KillSwitch.target == row.target,
                    KillSwitch.active.is_(True),
                )
            )
        ).first()
        app = (
            await session.execute(
                select(App).where(App.tenant_id == actor.tenant, App.id == _uuid(row.target))
            )
        ).scalar_one_or_none()
        if app is not None and app.state == "killed" and still_killed is None:
            app.state = "released" if app.current_release_id else "draft"
            app.updated_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.KILL_LIFTED,
        actor_sub=actor.sub,
        now=now,
        subject={"killswitch_id": str(row.id)},
        data={"version": version, **flag},
    )
    return row


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def escalate_unconfirmed(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Escalate active switches that stayed unconfirmed past the deadline (all tenants)."""
    deadline = now - timedelta(hours=ctx.settings.killswitch_confirm_hours)
    rows = (
        (
            await session.execute(
                select(KillSwitch).where(
                    KillSwitch.active.is_(True),
                    KillSwitch.confirmed_at.is_(None),
                    KillSwitch.escalated_at.is_(None),
                    KillSwitch.created_at < deadline,
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.escalated_at = now
        await ctx.trail.append(
            session,
            tenant=row.tenant_id,
            event_type=TrailEventType.KILL_ESCALATED,
            actor_sub=None,
            now=now,
            subject={"killswitch_id": str(row.id)},
        )
        await notify_role(
            session,
            row.tenant_id,
            Role.PLATFORM_ADMIN,
            "killswitch.unconfirmed",
            data={"killswitch_id": str(row.id)},
        )
    return len(rows)
