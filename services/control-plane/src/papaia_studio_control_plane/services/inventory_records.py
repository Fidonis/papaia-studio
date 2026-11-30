"""Studio's part of the platform inventory, ``papaia.inventory/1`` (GV-16, GV-17, S-14 Nr. 4).

One item per app, read from the registry on every request (no copy):

* ``version`` is the number of the live release, else of the newest release,
  else ``0`` (never submitted);
* ``catalog_entries``, ``shared_with`` and ``max_data_class`` come from the
  manifest of that release; an app never submitted has no entries and the
  class ``public``;
* ``approver_sub`` / ``approved_at`` are the last approving decision on the
  live release, absent when it went live without a review;
* ``confirmed_at`` is the last confirmed recertification;
* flags follow GV-20: confirmation due after 12 months, unused after 180
  days, deputy missing, owner no longer active.

Names the kit's vocabulary cannot carry (upper case, blanks, longer than 64
characters) are written in lower case when that fits the pattern and left
out otherwise; the kit schema check would refuse the whole document.
Titles are the only text; there are no rows, code or free text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    PrincipalRecord,
    Recertification,
    Release,
    Review,
    ReviewDecision,
)
from papaia_studio_control_plane.services.common import OwnerRole
from papaia_studio_core.inventory import (
    catalog_entries,
    inventory_document,
    inventory_flags,
    inventory_state,
)
from papaia_studio_core.manifest import ManifestError, manifest_from_mapping

__all__ = ["inventory"]

_KIT_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def _kit_name(value: str) -> str | None:
    lowered = value.lower()
    return lowered if _KIT_NAME.fullmatch(lowered) else None


def _day(value: datetime | None) -> str | None:
    return value.date().isoformat() if value is not None else None


def _entries(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for entry in entries:
        key = _kit_name(entry["catalog_id"])
        if key is None:
            continue
        merged[key] = {**entry, "catalog_id": key}
    return [merged[k] for k in sorted(merged)]


async def _latest_releases(session: AsyncSession, tenant: str) -> dict[Any, Release]:
    newest = (
        select(Release.app_id, func.max(Release.number).label("number"))
        .where(Release.tenant_id == tenant)
        .group_by(Release.app_id)
        .subquery()
    )
    rows = (
        (
            await session.execute(
                select(Release).join(
                    newest,
                    (Release.app_id == newest.c.app_id) & (Release.number == newest.c.number),
                )
            )
        )
        .scalars()
        .all()
    )
    return {r.app_id: r for r in rows}


async def _approvals(session: AsyncSession, release_ids: list[Any]) -> dict[Any, tuple[str, str]]:
    if not release_ids:
        return {}
    rows = await session.execute(
        select(Review.release_id, ReviewDecision.approver_sub, ReviewDecision.created_at)
        .join(ReviewDecision, ReviewDecision.review_id == Review.id)
        .where(Review.release_id.in_(release_ids), ReviewDecision.decision == "approve")
        .order_by(ReviewDecision.created_at)
    )
    return {rid: (sub, at.date().isoformat()) for rid, sub, at in rows.all()}


async def _confirmations(session: AsyncSession, tenant: str) -> dict[Any, datetime]:
    rows = await session.execute(
        select(Recertification.app_id, Recertification.confirmed_at).where(
            Recertification.tenant_id == tenant,
            Recertification.app_id.is_not(None),
            Recertification.confirmed_at.is_not(None),
        )
    )
    latest: dict[Any, datetime] = {}
    for app_id, at in rows.all():
        if at is not None and (app_id not in latest or at > latest[app_id]):
            latest[app_id] = at
    return latest


async def inventory(session: AsyncSession, tenant: str, today: date) -> dict[str, Any]:  # noqa: PLR0914 - one record per app
    """The validated ``papaia.inventory/1`` document of ``tenant``."""
    apps = (await session.execute(select(App).where(App.tenant_id == tenant))).scalars().all()
    owners: dict[Any, dict[str, str]] = {}
    for app_id, role, sub in (
        await session.execute(
            select(AppOwner.app_id, AppOwner.role, AppOwner.sub).where(AppOwner.tenant_id == tenant)
        )
    ).all():
        owners.setdefault(app_id, {})[role] = sub
    active = set(
        (
            await session.execute(
                select(PrincipalRecord.sub).where(
                    PrincipalRecord.tenant_id == tenant, PrincipalRecord.active.is_(True)
                )
            )
        ).scalars()
    )
    latest = await _latest_releases(session, tenant)
    current = {
        a.id: await session.get(Release, a.current_release_id) if a.current_release_id else None
        for a in apps
    }
    approvals = await _approvals(session, [r.id for r in current.values() if r is not None])
    confirmed = await _confirmations(session, tenant)
    items = []
    for app in apps:
        release = current[app.id] or latest.get(app.id)
        own = owners.get(app.id, {})
        owner = own.get(OwnerRole.ACCOUNTABLE, app.created_by)
        deputy = own.get(OwnerRole.DEPUTY)
        entries: list[dict[str, Any]] = []
        groups: list[str] = []
        persons = 0
        if release is not None:
            try:
                manifest = manifest_from_mapping(release.manifest)
            except ManifestError:  # pragma: no cover - releases hold checked manifests
                manifest = None
            if manifest is not None:
                entries = _entries(catalog_entries(manifest))
                visibility = manifest.spec.visibility
                groups = sorted({n for g in visibility.groups if (n := _kit_name(g))})
                persons = len(visibility.users)
        item: dict[str, Any] = {
            "id": f"studio:app:{app.id}",
            "kind": "app",
            "module": "studio",
            "title": app.name,
            "version": str(release.number) if release is not None else "0",
            "state": inventory_state(
                app.state, app.reach, released=app.current_release_id is not None
            ),
            "owner_sub": owner,
            "shared_with": {"groups": groups, "persons": persons},
            "catalog_entries": entries,
            "max_data_class": app.data_class
            or (release.data_class if release is not None else "public"),
            "service_accounts": [],
            "created_at": app.created_at.date().isoformat(),
            "flags": inventory_flags(
                today=today,
                owner_active=owner in active,
                deputy_sub=deputy,
                last_used=app.last_used_at.date() if app.last_used_at else None,
                created=app.created_at.date(),
                confirmed=confirmed[app.id].date() if app.id in confirmed else None,
            ),
        }
        if deputy:
            item["deputy_sub"] = deputy
        if (approval := approvals.get(app.current_release_id)) is not None:
            item["approver_sub"], item["approved_at"] = approval
        if (used := _day(app.last_used_at)) is not None:
            item["last_used_at"] = used
        if app.id in confirmed:
            item["confirmed_at"] = confirmed[app.id].date().isoformat()
        items.append(item)
    return inventory_document(items, generated_on=today)
