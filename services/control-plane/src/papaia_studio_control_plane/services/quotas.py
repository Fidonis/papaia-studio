"""LLM token budgets and storage budgets (quotas), enforced by the gateway (ADR-0023, ADR-0118).

The gateway enforces monthly token budgets from the policy bundle
(``budgets``: defaults for apps and teams plus per-app and per-team
overrides). This module stores them, reports use from the daily usage the
gateway sends (``llm_tokens``) and builds the bundle section. ``None`` means
unlimited, ``0`` means "no LLM use at all", which administrators use to stop
one app's spending without a kill switch.

Quota ids are stable strings: ``default_app``, ``default_team``,
``app:<app id>`` and ``team:<team name>``.

Storage budgets (ADR-0118) bound what one app keeps: ``store_rows`` (entries in
its tables) and ``file_bytes`` (photos and files). Their ids carry the kind:
``store_rows:default_app``, ``store_rows:app:<app id>`` and the same for
``file_bytes``. Without a row the platform default applies (1,000,000 rows,
1 GiB); removing a default returns to it, removing an app's limit returns the
app to the default. Use comes from the gateway's absolute report
(``app_storage_usage``). The bundle names storage limits only where they differ
from the platform default, so an unchanged installation sends the gateway the
same bundle as before.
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
from papaia_studio_control_plane.models import App, AppStorageUsage, AppUsageDaily, Quota
from papaia_studio_control_plane.roles import Role

__all__ = [
    "STORAGE_DEFAULTS",
    "QuotaView",
    "budgets_document",
    "list_quotas",
    "set_quota",
]

_KIND = "llm_tokens"
_PERIOD = "month"
_DEFAULTS = {"default_app": "app", "default_team": "team"}
#: Platform defaults of the storage budgets per app (ADR-0118); the gateway knows them too.
STORAGE_DEFAULTS: dict[str, int] = {"store_rows": 1_000_000, "file_bytes": 1 << 30}


@dataclass(frozen=True, slots=True)
class QuotaView:
    """A quota with its use in the current month."""

    id: str
    scope: str
    target: str
    limit: int | None
    used: int
    kind: str = _KIND
    period: str = _PERIOD
    #: The limit that applies (the default when the app has none of its own).
    effective: int | None = None


def _month_start(now: datetime) -> date:
    return date(now.year, now.month, 1)


def _parse_id(quota_id: str) -> tuple[str, str, str]:
    """``(kind, scope, target)`` of a quota id."""
    kind = _KIND
    head, sep, rest = quota_id.partition(":")
    if sep and head in STORAGE_DEFAULTS:
        kind, quota_id = head, rest
    if quota_id in _DEFAULTS:
        if kind != _KIND and quota_id != "default_app":
            raise not_found("quota")
        return kind, quota_id, "*"
    scope, _, target = quota_id.partition(":")
    allowed = {"app", "team"} if kind == _KIND else {"app"}
    if scope not in allowed or not target:
        raise not_found("quota")
    return kind, scope, target


async def _rows(session: AsyncSession, tenant: str, kind: str = _KIND) -> list[Quota]:
    return list(
        (
            await session.execute(
                select(Quota)
                .where(Quota.tenant_id == tenant, Quota.kind == kind)
                .order_by(Quota.scope, Quota.target)
            )
        ).scalars()
    )


async def _storage_views(
    session: AsyncSession, tenant: str, apps: dict[uuid.UUID, App]
) -> list[QuotaView]:
    """The default and every app with a limit of its own or reported use, per kind."""
    usage = {
        u.app_id: u
        for u in (
            await session.execute(
                select(AppStorageUsage).where(AppStorageUsage.tenant_id == tenant)
            )
        ).scalars()
    }
    views: list[QuotaView] = []
    for kind, platform in STORAGE_DEFAULTS.items():
        rows = {(q.scope, q.target): q.limit_value for q in await _rows(session, tenant, kind)}
        default = rows.get(("default_app", "*"))
        effective_default = platform if default is None else default
        views.append(
            QuotaView(
                f"{kind}:default_app",
                "default_app",
                "*",
                default,
                0,
                kind=kind,
                period="total",
                effective=effective_default,
            )
        )
        app_ids = {uuid.UUID(t) for (s, t) in rows if s == "app"} | set(usage)
        for app_id in sorted(app_ids, key=lambda i: apps[i].slug if i in apps else str(i)):
            if app_id not in apps:
                continue
            own = rows.get(("app", str(app_id)))
            reported = usage.get(app_id)
            used = 0 if reported is None else int(getattr(reported, kind))
            views.append(
                QuotaView(
                    f"{kind}:app:{app_id}",
                    "app",
                    apps[app_id].slug,
                    own,
                    used,
                    kind=kind,
                    period="total",
                    effective=effective_default if own is None else own,
                )
            )
    return views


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
    default_app = rows.get(("default_app", "*"))
    default_team = rows.get(("default_team", "*"))
    views = [
        QuotaView("default_app", "default_app", "*", default_app, 0, effective=default_app),
        QuotaView("default_team", "default_team", "*", default_team, 0, effective=default_team),
    ]
    app_ids = {uuid.UUID(t) for (s, t) in rows if s == "app"} | set(usage)
    for app_id in sorted(app_ids, key=lambda i: apps[i].slug if i in apps else str(i)):
        if app_id not in apps:
            continue
        own = rows.get(("app", str(app_id)))
        views.append(
            QuotaView(
                f"app:{app_id}",
                "app",
                apps[app_id].slug,
                own,
                usage.get(app_id, 0),
                effective=default_app if own is None else own,
            )
        )
    teams = {t for (s, t) in rows if s == "team"} | set(team_use)
    for team in sorted(teams):
        own = rows.get(("team", team))
        views.append(
            QuotaView(
                f"team:{team}",
                "team",
                team,
                own,
                team_use.get(team, 0),
                effective=default_team if own is None else own,
            )
        )
    views.extend(await _storage_views(session, tenant, apps))
    return views


async def set_quota(
    ctx: AppContext, session: AsyncSession, actor: Actor, quota_id: str, limit: int | None
) -> QuotaView:
    """Create, change or remove (``None``) a budget; platform administrators only."""
    actor.require_role(Role.PLATFORM_ADMIN)
    kind, scope, target = _parse_id(quota_id)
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
                Quota.kind == kind,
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
            kind=kind,
            limit_value=limit,
            period=_PERIOD if kind == _KIND else "total",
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
        data={"before": before, "after": limit, "kind": kind},
    )
    for view in await list_quotas(session, actor.tenant, now):
        if view.id == quota_id:
            return view
    return QuotaView(quota_id, scope, stored_target, limit, 0, kind=kind)


async def remove_quota(ctx: AppContext, session: AsyncSession, actor: Actor, quota_id: str) -> None:
    """Remove a budget: LLM tokens become unlimited, storage returns to the default (ADR-0118)."""
    actor.require_role(Role.PLATFORM_ADMIN)
    kind, scope, target = _parse_id(quota_id)
    row = (
        await session.execute(
            select(Quota)
            .where(
                Quota.tenant_id == actor.tenant,
                Quota.scope == scope,
                Quota.target == target,
                Quota.kind == kind,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return
    before = row.limit_value
    await session.delete(row)
    await session.flush()
    now = ctx.clock()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.QUOTA_CHANGED,
        actor_sub=actor.sub,
        now=now,
        subject={"quota_id": quota_id},
        data={"before": before, "after": None, "kind": kind, "removed": True},
    )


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
    document: dict[str, object] = {
        "app_monthly_tokens": defaults["default_app"],
        "team_monthly_tokens": defaults["default_team"],
        "apps": apps,
        "teams": teams,
    }
    # Storage budgets only where they differ from the platform default (ADR-0118).
    for kind, platform in STORAGE_DEFAULTS.items():
        per_app: dict[str, int] = {}
        for row in await _rows(session, tenant, kind):
            if row.limit_value is None:
                continue
            if row.scope == "default_app" and row.limit_value != platform:
                document[f"app_{kind}"] = row.limit_value
            elif row.scope == "app":
                per_app[row.target] = row.limit_value
        if per_app:
            document[kind] = per_app
    return document
