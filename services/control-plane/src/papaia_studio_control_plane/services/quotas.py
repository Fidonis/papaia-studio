"""LLM token budgets (quotas) per app and team, enforced by the gateway (ADR-0023).

The gateway enforces monthly token budgets from the policy bundle
(``budgets``: defaults for apps and teams plus per-app and per-team
overrides). This module stores them, reports use from the daily usage the
gateway sends (``llm_tokens``) and builds the bundle section. ``None`` means
unlimited, ``0`` means "no LLM use at all", which administrators use to stop
one app's spending without a kill switch.

Quota ids are stable strings: ``default_app``, ``default_team``,
``app:<app id>`` and ``team:<team name>``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, AppUsageDaily, Quota
from papaia_studio_control_plane.roles import Role

__all__ = ["QuotaView", "budgets_document", "list_quotas", "set_quota"]

_KIND = "llm_tokens"
_PERIOD = "month"
_DEFAULTS = {"default_app": "app", "default_team": "team"}


@dataclass(frozen=True, slots=True)
class QuotaView:
    """A quota with its use in the current month."""

    id: str
    scope: str
    target: str
    limit: int | None
    used: int


def _month_start(now: datetime) -> date:
    return date(now.year, now.month, 1)


def _parse_id(quota_id: str) -> tuple[str, str]:
    if quota_id in _DEFAULTS:
        return quota_id, "*"
    scope, _, target = quota_id.partition(":")
    if scope not in {"app", "team"} or not target:
        raise not_found("quota")
    return scope, target


async def _rows(session: AsyncSession, tenant: str) -> list[Quota]:
    return list(
        (
            await session.execute(
                select(Quota)
                .where(Quota.tenant_id == tenant, Quota.kind == _KIND)
                .order_by(Quota.scope, Quota.target)
            )
        ).scalars()
    )


async def _usage(session: AsyncSession, tenant: str, since: date) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(AppUsageDaily.app_id, func.sum(AppUsageDaily.llm_tokens))
        .where(AppUsageDaily.tenant_id == tenant, AppUsageDaily.day >= since)
        .group_by(AppUsageDaily.app_id)
    )
    return {app_id: int(total or 0) for app_id, total in rows.all()}


async def list_quotas(session: AsyncSession, tenant: str, now: datetime) -> list[QuotaView]:
    """Defaults first, then every app and team that has an override or used tokens."""
    rows = {(q.scope, q.target): q.limit_value for q in await _rows(session, tenant)}
    usage = await _usage(session, tenant, _month_start(now))
    apps = {
        a.id: a
        for a in (await session.execute(select(App).where(App.tenant_id == tenant))).scalars()
    }
    team_use: dict[str, int] = {}
    for app_id, used in usage.items():
        app = apps.get(app_id)
        if app is not None:
            team_use[app.team] = team_use.get(app.team, 0) + used
    views = [
        QuotaView("default_app", "default_app", "*", rows.get(("default_app", "*")), 0),
        QuotaView("default_team", "default_team", "*", rows.get(("default_team", "*")), 0),
    ]
    app_ids = {uuid.UUID(t) for (s, t) in rows if s == "app"} | set(usage)
    for app_id in sorted(app_ids, key=lambda i: apps[i].slug if i in apps else str(i)):
        if app_id not in apps:
            continue
        views.append(
            QuotaView(
                f"app:{app_id}",
                "app",
                apps[app_id].slug,
                rows.get(("app", str(app_id))),
                usage.get(app_id, 0),
            )
        )
    teams = {t for (s, t) in rows if s == "team"} | set(team_use)
    views.extend(
        QuotaView(f"team:{t}", "team", t, rows.get(("team", t)), team_use.get(t, 0))
        for t in sorted(teams)
    )
    return views


async def set_quota(
    ctx: AppContext, session: AsyncSession, actor: Actor, quota_id: str, limit: int | None
) -> QuotaView:
    """Create, change or remove (``None``) a budget; platform administrators only."""
    actor.require_role(Role.PLATFORM_ADMIN)
    scope, target = _parse_id(quota_id)
    stored_target = target
    if scope == "app":
        try:
            app_id = uuid.UUID(target)
        except ValueError as exc:
            raise not_found("quota") from exc
        app = (
            await session.execute(
                select(App).where(App.tenant_id == actor.tenant, App.id == app_id)
            )
        ).scalar_one_or_none()
        if app is None:
            raise not_found("quota")
    elif scope == "team" and len(target) > 255:  # noqa: PLR2004 - column size
        raise unprocessable("invalid_target", "Team names have at most 255 characters.")
    now = ctx.clock()
    row = (
        await session.execute(
            select(Quota)
            .where(
                Quota.tenant_id == actor.tenant,
                Quota.scope == scope,
                Quota.target == stored_target,
                Quota.kind == _KIND,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    before = row.limit_value if row is not None else None
    if row is None:
        row = Quota(
            tenant_id=actor.tenant,
            scope=scope,
            target=stored_target,
            kind=_KIND,
            limit_value=limit,
            period=_PERIOD,
            updated_by=actor.sub,
            updated_at=now,
        )
        session.add(row)
    else:
        row.limit_value = limit
        row.updated_by = actor.sub
        row.updated_at = now
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.QUOTA_CHANGED,
        actor_sub=actor.sub,
        now=now,
        subject={"quota_id": quota_id},
        data={"before": before, "after": limit, "kind": _KIND},
    )
    for view in await list_quotas(session, actor.tenant, now):
        if view.id == quota_id:
            return view
    return QuotaView(quota_id, scope, stored_target, limit, 0)


async def budgets_document(session: AsyncSession, tenant: str) -> dict[str, object]:
    """The ``budgets`` section of the policy bundle (gateway ``Budgets`` model)."""
    apps: dict[str, int] = {}
    teams: dict[str, int] = {}
    defaults: dict[str, int | None] = {"default_app": None, "default_team": None}
    for row in await _rows(session, tenant):
        if row.limit_value is None:
            continue
        if row.scope in defaults:
            defaults[row.scope] = row.limit_value
        elif row.scope == "app":
            apps[row.target] = row.limit_value
        elif row.scope == "team":
            teams[row.target] = row.limit_value
    return {
        "app_monthly_tokens": defaults["default_app"],
        "team_monthly_tokens": defaults["default_team"],
        "apps": apps,
        "teams": teams,
    }
