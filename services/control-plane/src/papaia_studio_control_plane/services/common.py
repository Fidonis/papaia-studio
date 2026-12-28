"""Shared helpers for domain services."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.errors import denied, not_found
from papaia_studio_control_plane.models import App, AppOwner
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import Reach
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.qualification import (
    AuthorAction,
    AuthorActionKind,
    QualificationLevel,
    authorize_author_action,
    required_level,
)
from papaia_studio_core.risk import RiskTier

__all__ = [
    "OwnerRole",
    "add_working_days",
    "app_owner_level",
    "authorize",
    "get_app",
    "lock_apps",
    "owner_subs",
    "recert_interval",
]

_SATURDAY = 5


class OwnerRole:
    """Owner roles of an app."""

    ACCOUNTABLE = "accountable"
    DEPUTY = "deputy"


def add_working_days(start: datetime, days: int) -> datetime:
    """Add Monday-to-Friday days (public holidays are not modelled)."""
    current = start
    remaining = days
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < _SATURDAY:
            remaining -= 1
    return current


def recert_interval(tier: RiskTier) -> int:
    """Recertification cycle in months: G/T yearly, H/K half-yearly (spec 6.4)."""
    return 12 if tier in {RiskTier.G, RiskTier.T} else 6


def authorize(principal: Principal, action: AuthorAction, preset: Preset, now: datetime) -> None:
    """Raise a 403 problem carrying the core reason code unless the action is allowed."""
    decision = authorize_author_action(principal, action, preset.author_context(now))
    if not decision.allow:
        raise denied(decision.reason_code)


def app_owner_level(app: App) -> QualificationLevel:
    """Level an owner of ``app`` needs: what publishing it at its reach and class needs."""
    data_class = parse_data_class(app.data_class) if app.data_class else DataClass.PUBLIC
    return required_level(
        AuthorAction(
            AuthorActionKind.REQUEST_PUBLISH, data_class=data_class, reach=Reach(app.reach)
        )
    )


async def get_app(
    session: AsyncSession, tenant: str, app_id: uuid.UUID, *, for_update: bool = False
) -> App:
    """App of ``tenant`` or 404 (never reveals apps of other tenants)."""
    query = select(App).where(App.tenant_id == tenant, App.id == app_id)
    if for_update:
        # What was read before waiting for the lock may be out of date.
        query = query.with_for_update().execution_options(populate_existing=True)
    app = (await session.execute(query)).scalar_one_or_none()
    if app is None:
        raise not_found("app")
    return app


async def lock_apps(session: AsyncSession, app_ids: Iterable[uuid.UUID]) -> None:
    """Lock several apps in one order, before anything of theirs or the trail is touched.

    Everything that decides about versions locks the app first, then its
    release and its review, so that no two of them wait for each other.
    """
    wanted = set(app_ids)
    if wanted:
        await session.execute(
            select(App.id).where(App.id.in_(wanted)).order_by(App.id).with_for_update()
        )


async def owner_subs(session: AsyncSession, app: App) -> dict[str, str]:
    """``{role: sub}`` of the app's owners."""
    rows = await session.execute(
        select(AppOwner.role, AppOwner.sub).where(
            AppOwner.tenant_id == app.tenant_id, AppOwner.app_id == app.id
        )
    )
    return dict(rows.all())
