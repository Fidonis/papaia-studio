"""Inventory, records of processing (VVT), trail export and aggregated metrics.

Exports are open formats (spec principle 9): JSON and CSV. CSV cells that a
spreadsheet would interpret as a formula (``= + - @``, tab, carriage return)
are prefixed with an apostrophe (OWASP CSV injection guidance), because these
files are opened by auditors in spreadsheet tools.

Metrics follow the works-council rule "aggregated usage only, k >= 5": any
figure that describes fewer than k people is suppressed (``null``), and usage
calls are only shown when the distinct-user count reaches k, so an app used
by one person does not reveal that person's activity.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    AppUsageDaily,
    LegacyTool,
    LlmModel,
    PrincipalRecord,
    Recertification,
    Release,
    Review,
)
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.qualifications import load_valid_evidence
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import MediaCapture, manifest_from_mapping
from papaia_studio_core.qualification import qualification_status
from papaia_studio_core.scopes import ScopeKind, parse_scope

__all__ = [
    "INVENTORY_COLUMNS",
    "InventoryFilter",
    "VVT_COLUMNS",
    "display_names",
    "filter_inventory",
    "inventory_rows",
    "metrics_report",
    "to_csv",
    "vvt_records",
]


@dataclass(frozen=True, slots=True)
class InventoryFilter:
    """Filters of the inventory page, applied to the export as well (F9)."""

    q: str | None = None
    kind: str | None = None
    team: str | None = None
    state: str | None = None
    tier: str | None = None
    data_class: str | None = None
    #: Only entries whose next recertification is due before this moment.
    recert_due_before: datetime | None = None


def _recert_due(row: dict[str, Any], before: datetime) -> bool:
    due = row.get("next_recertification")
    if not isinstance(due, str):
        return False
    try:
        return datetime.fromisoformat(due) < before
    except ValueError:
        return False


def filter_inventory(rows: list[dict[str, Any]], f: InventoryFilter) -> list[dict[str, Any]]:
    """The rows matching every given filter; text search ignores case."""
    needle = (f.q or "").strip().casefold()
    exact = {
        "kind": f.kind,
        "team": f.team,
        "state": f.state,
        "tier": f.tier,
        "data_class": f.data_class,
    }
    return [
        row
        for row in rows
        if all(value in (None, "") or row.get(key) == value for key, value in exact.items())
        and (
            not needle
            or any(
                needle in str(row.get(key) or "").casefold()
                for key in ("name", "slug", "team", "accountable")
            )
        )
        and (f.recert_due_before is None or _recert_due(row, f.recert_due_before))
    ]


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

INVENTORY_COLUMNS = (
    "kind",
    "id",
    "name",
    "slug",
    "team",
    "state",
    "tier",
    "data_class",
    "reach",
    "criticality",
    "accountable",
    "deputy",
    "location",
    "legacy_kind",
    "target_date",
    "next_recertification",
    "forked_from",
)

VVT_COLUMNS = (
    "record_id",
    "kind",
    "name",
    "purpose",
    "controller_unit",
    "accountable",
    "data_class",
    "data_subject_categories",
    "personal_data_categories",
    "data_sources",
    "recipients",
    "processors_and_locations",
    "third_country_transfer",
    "retention_days",
    "technical_measures",
    "legal_basis",
)

_SUBJECT_CATEGORIES = {
    DataClass.PARTNER_CONTACT: "business partner contacts",
    DataClass.PERSONAL: "customers and other natural persons",
    DataClass.EMPLOYEE: "employees",
    DataClass.CONFIDENTIAL: "natural persons (confidential context)",
    DataClass.SPECIAL: "natural persons (special categories, GDPR Art. 9)",
    DataClass.PROFESSIONAL_SECRET: "clients (professional secrecy)",
}


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list | tuple):
        value = "; ".join(str(v) for v in value)
    text = str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def to_csv(columns: Sequence[str], rows: Iterable[dict[str, Any]]) -> str:
    """CSV with a header row and formula-safe cells."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(column)) for column in columns])
    return buffer.getvalue()


async def display_names(session: AsyncSession, tenant: str, subs: Iterable[str]) -> dict[str, str]:
    wanted = sorted({s for s in subs if s})
    if not wanted:
        return {}
    rows = await session.execute(
        select(PrincipalRecord.sub, PrincipalRecord.display_name).where(
            PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub.in_(wanted)
        )
    )
    return {sub: name or sub for sub, name in rows.all()}


async def inventory_rows(session: AsyncSession, tenant: str) -> list[dict[str, Any]]:
    """Apps and legacy tools in one list."""
    apps = (
        (await session.execute(select(App).where(App.tenant_id == tenant).order_by(App.slug)))
        .scalars()
        .all()
    )
    owners: dict[Any, dict[str, str]] = {}
    for app_id, role, sub in (
        await session.execute(
            select(AppOwner.app_id, AppOwner.role, AppOwner.sub).where(AppOwner.tenant_id == tenant)
        )
    ).all():
        owners.setdefault(app_id, {})[role] = sub
    tools = (
        (
            await session.execute(
                select(LegacyTool).where(LegacyTool.tenant_id == tenant).order_by(LegacyTool.name)
            )
        )
        .scalars()
        .all()
    )
    names = await display_names(
        session,
        tenant,
        [s for o in owners.values() for s in o.values()]
        + [t.accountable_sub for t in tools]
        + [t.deputy_sub or "" for t in tools],
    )
    rows: list[dict[str, Any]] = []
    for app in apps:
        own = owners.get(app.id, {})
        rows.append(
            {
                "kind": "app",
                "id": str(app.id),
                "name": app.name,
                "slug": app.slug,
                "team": app.team,
                "state": app.state,
                "tier": app.tier,
                "data_class": app.data_class,
                "reach": app.reach,
                "criticality": app.criticality,
                "accountable": names.get(own.get("accountable", "")),
                "deputy": names.get(own.get("deputy", "")),
                "location": None,
                "legacy_kind": None,
                "target_date": None,
                "next_recertification": app.next_recert_due_at.isoformat()
                if app.next_recert_due_at
                else None,
                "forked_from": str(app.forked_from_app_id) if app.forked_from_app_id else None,
            }
        )
    for tool in tools:
        rows.append(
            {
                "kind": "legacy_tool",
                "id": str(tool.id),
                "name": tool.name,
                "slug": None,
                "team": tool.team,
                "state": tool.status,
                "tier": None,
                "data_class": tool.data_class,
                "reach": None,
                "criticality": tool.criticality,
                "accountable": names.get(tool.accountable_sub),
                "deputy": names.get(tool.deputy_sub or ""),
                "location": tool.location,
                "legacy_kind": tool.kind,
                "target_date": tool.target_date.isoformat() if tool.target_date else None,
                "next_recertification": tool.next_recert_due_at.isoformat()
                if tool.next_recert_due_at
                else None,
                "forked_from": None,
            }
        )
    return rows


async def vvt_records(ctx: AppContext, session: AsyncSession, tenant: str) -> list[dict[str, Any]]:
    """Records of processing activities (GDPR Art. 30) for apps and legacy tools with personal data.

    Fields papaia Studio cannot know (legal basis) are left for the DPO to complete
    and marked as such rather than guessed.
    """
    preset = await active_preset(ctx, session, tenant)
    models = {
        m.alias: m
        for m in (await session.execute(select(LlmModel).where(LlmModel.tenant_id == tenant)))
        .scalars()
        .all()
    }
    apps = (
        await session.execute(
            select(App, Release)
            .join(Release, Release.id == App.current_release_id)
            .where(App.tenant_id == tenant)
            .order_by(App.slug)
        )
    ).all()
    owners: dict[Any, str] = {}
    for app_id, sub in (
        await session.execute(
            select(AppOwner.app_id, AppOwner.sub).where(
                AppOwner.tenant_id == tenant, AppOwner.role == "accountable"
            )
        )
    ).all():
        owners[app_id] = sub
    tools = (
        (
            await session.execute(
                select(LegacyTool).where(
                    LegacyTool.tenant_id == tenant, LegacyTool.status != "decommissioned"
                )
            )
        )
        .scalars()
        .all()
    )
    names = await display_names(
        session, tenant, list(owners.values()) + [t.accountable_sub for t in tools]
    )
    records: list[dict[str, Any]] = []
    for app, release in apps:
        data_class = parse_data_class(release.data_class)
        manifest = manifest_from_mapping(release.manifest)
        personal_columns = sorted(
            f"{table.name}.{column.name}"
            for table in manifest.spec.store.tables
            for column in table.columns
            if column.personal or column.type.value == "principal"
        )
        sources: list[str] = []
        processors: list[str] = []
        third_country = False
        speech = False
        for text in release.approved_scopes:
            scope = parse_scope(str(text))
            if scope.kind in {ScopeKind.TOOL, ScopeKind.VIEW}:
                sources.append(str(text))
            elif scope.kind is ScopeKind.LLM:
                model = models.get(scope.resource)
                location = model.location if model is not None else "unknown"
                processors.append(f"llm {scope.resource} ({location})")
                third_country = third_country or location == "third_country"
            elif scope.kind is ScopeKind.EGRESS:
                processors.append(f"egress {scope.resource}")
            elif scope.kind is ScopeKind.MEDIA and scope.resource == MediaCapture.SPEECH.value:
                # The alias is a setting of the gateway, and which backend gets a
                # recording depends on its class: only the operator can name it.
                processors.append("speech recognition (backend to be completed by the DPO)")
                speech = True
        if speech:
            # A voice belongs to a person, whatever is said.
            personal_columns.append("voice recording (not stored)")
        if data_class < DataClass.PARTNER_CONTACT and not personal_columns:
            continue
        visibility = manifest.spec.visibility
        records.append(
            {
                "record_id": f"app:{app.slug}",
                "kind": "app",
                "name": app.name,
                "purpose": manifest.metadata.purpose or "",
                "controller_unit": app.team,
                "accountable": names.get(owners.get(app.id, "")),
                "data_class": data_class.value,
                "data_subject_categories": [
                    _SUBJECT_CATEGORIES[c]
                    for c in DataClass.ordered()
                    if c in _SUBJECT_CATEGORIES
                    and c <= data_class
                    and c >= DataClass.PARTNER_CONTACT
                ][-1:],
                "personal_data_categories": personal_columns,
                "data_sources": sorted(sources),
                "recipients": [f"reach:{visibility.reach.value}", *sorted(visibility.groups)],
                "processors_and_locations": sorted(processors),
                "third_country_transfer": (
                    "yes" if third_country else "to be completed by the DPO" if speech else "no"
                ),
                "retention_days": manifest.metadata.retention_days,
                "technical_measures": "see TOMs (docs/compliance/toms-template.md); "
                f"llm routing for {data_class.value}: "
                + ",".join(sorted(loc.value for loc in preset.allowed_llm_locations(data_class))),
                "legal_basis": "to be completed by the DPO",
            }
        )
    for tool in tools:
        data_class = parse_data_class(tool.data_class)
        if data_class < DataClass.PARTNER_CONTACT:
            continue
        records.append(
            {
                "record_id": f"legacy:{tool.id}",
                "kind": "legacy_tool",
                "name": tool.name,
                "purpose": tool.purpose,
                "controller_unit": tool.team,
                "accountable": names.get(tool.accountable_sub),
                "data_class": data_class.value,
                "data_subject_categories": [_SUBJECT_CATEGORIES[data_class]],
                "personal_data_categories": [],
                "data_sources": [tool.location],
                "recipients": [],
                "processors_and_locations": [],
                "third_country_transfer": "unknown",
                "retention_days": None,
                "technical_measures": "not hosted on papaia Studio",
                "legal_basis": "to be completed by the DPO",
            }
        )
    return records


def _k(value: int, k: int) -> int | None:
    return value if value >= k else None


async def metrics_report(ctx: AppContext, session: AsyncSession, tenant: str) -> dict[str, Any]:
    """Aggregated metrics (k-anonymous where people are counted)."""
    now = ctx.clock()
    k = max(ctx.settings.metrics_k_min, (await active_preset(ctx, session, tenant)).k_min)
    states = Counter(
        dict(
            (
                await session.execute(
                    select(App.state, func.count())
                    .where(App.tenant_id == tenant)
                    .group_by(App.state)
                )
            ).all()
        )
    )
    tiers = Counter(
        dict(
            (
                await session.execute(
                    select(App.tier, func.count())
                    .where(App.tenant_id == tenant, App.tier.is_not(None))
                    .group_by(App.tier)
                )
            ).all()
        )
    )
    open_reviews = (
        await session.execute(
            select(func.count())
            .select_from(Review)
            .where(Review.tenant_id == tenant, Review.status == "open")
        )
    ).scalar_one()
    overdue_reviews = (
        await session.execute(
            select(func.count())
            .select_from(Review)
            .where(Review.tenant_id == tenant, Review.status == "open", Review.due_at < now)
        )
    ).scalar_one()
    closed = (
        await session.execute(
            select(Review.created_at, Review.closed_at, Review.due_at).where(
                Review.tenant_id == tenant,
                Review.closed_at.is_not(None),
                Review.closed_at >= now - timedelta(days=365),
            )
        )
    ).all()
    within_sla = sum(
        1 for _, closed_at, due in closed if closed_at is not None and closed_at <= due
    )
    recerts = (
        await session.execute(
            select(
                Recertification.status, Recertification.confirmed_at, Recertification.due_at
            ).where(
                Recertification.tenant_id == tenant,
                Recertification.due_at >= now - timedelta(days=365),
                Recertification.due_at <= now,
            )
        )
    ).all()
    on_time = sum(
        1
        for status, confirmed, due in recerts
        if status == "confirmed" and confirmed and confirmed <= due
    )
    principals = (
        (
            await session.execute(
                select(PrincipalRecord.sub).where(
                    PrincipalRecord.tenant_id == tenant, PrincipalRecord.active.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    preset = await active_preset(ctx, session, tenant)
    levels: Counter[str] = Counter()
    for sub in principals:
        evidence = await load_valid_evidence(session, ctx.signer, tenant, sub)
        status = qualification_status(
            evidence,
            now,
            baseline=preset.baseline_level,
            grace_days=preset.qualification.grace_days,
        )
        levels[status.level.name] += 1
    since = now.date() - timedelta(days=30)
    usage_rows = (
        await session.execute(
            select(
                AppUsageDaily.app_id,
                func.sum(AppUsageDaily.calls),
                func.max(AppUsageDaily.distinct_users),
            )
            .where(AppUsageDaily.tenant_id == tenant, AppUsageDaily.day >= since)
            .group_by(AppUsageDaily.app_id)
        )
    ).all()
    app_names = dict(
        (await session.execute(select(App.id, App.slug).where(App.tenant_id == tenant))).all()
    )
    usage = [
        {
            "app": app_names.get(app_id),
            "max_daily_users": _k(int(users or 0), k),
            "calls": int(calls or 0) if int(users or 0) >= k else None,
        }
        for app_id, calls, users in usage_rows
    ]
    legacy = Counter(
        dict(
            (
                await session.execute(
                    select(LegacyTool.status, func.count())
                    .where(LegacyTool.tenant_id == tenant)
                    .group_by(LegacyTool.status)
                )
            ).all()
        )
    )
    return {
        "generated_at": now.isoformat(),
        "k_min": k,
        "apps": {"by_state": dict(states), "by_tier": dict(tiers), "total": sum(states.values())},
        "reviews": {
            "open": int(open_reviews),
            "overdue": int(overdue_reviews),
            "closed_last_year": len(closed),
            "closed_within_sla_percent": _percent(within_sla, len(closed)),
        },
        "recertification": {
            "due_last_year": len(recerts),
            "on_time_percent": _percent(on_time, len(recerts)),
        },
        "qualification": {
            "principals_by_level": {lvl: _k(n, k) for lvl, n in sorted(levels.items())}
        },
        "usage_last_30_days": sorted(usage, key=lambda u: str(u["app"])),
        "legacy_tools": {"by_status": dict(legacy), "total": sum(legacy.values())},
    }


def _percent(part: int, total: int) -> str | None:
    if total == 0:
        return None
    return f"{100 * part / total:.1f}"


def isoformat(value: datetime | None) -> str | None:
    """ISO 8601 or ``None``."""
    return value.isoformat() if value else None
