"""Information-flow register: where labelled data can go, and where it went (ADR-0020).

The gateway labels every connector and view result with its data class and
tracks a session label per running app instance (labels only rise). Every
*sink* checks that label: the app store, LLM calls, exports, egress channels
and sharing through the store with other users. This module answers, per app
and for the whole tenant:

* **declared flows**: sources (tools, views, store tables with their classes)
  and sinks (store tables, LLM models, export formats, egress targets) from
  the manifest of the current release, joined with the catalog;
* **policy per sink**: whether the most sensitive label the app can hold may
  reach the sink under the active preset (LLM location and ``max_class``,
  export rule, egress ceiling) - the same rules the gateway enforces;
* **observed flows**: daily counts the gateway reports per sink and label
  (``flow_observations``), allowed and denied.

A sink whose policy denies the app's highest label is not a leak (the
gateway refuses those calls with a reason code and a security event); the
register shows it so that owners and administrators see which calls will
fail and why. A sink whose *observed* label exceeds what the policy allows
would be a leak and is flagged ``violation``; with a correct gateway it can
only appear when the policy was tightened after the observation.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.models import App, FlowObservation, Release
from papaia_studio_core.catalog import AuthMode, CatalogView, LlmModelEntry
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import Manifest, manifest_from_mapping
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import ExportRule, Preset
from papaia_studio_core.scopes import Scope, ScopeKind, format_scope, scopes_from_manifest

__all__ = [
    "SINKS",
    "AppFlows",
    "FlowSink",
    "FlowSource",
    "ObservationIn",
    "app_flows",
    "downstream_identity",
    "record_observations",
    "sink_policy",
]

#: Sink kinds of the information-flow contract (ADR-0020).
SINKS = ("store", "llm", "export", "egress", "share")


@dataclass(frozen=True, slots=True)
class SinkPolicy:
    """Whether data of a class may reach a sink, and what the gateway must do."""

    allowed: bool
    reason_code: str
    obligations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FlowSource:
    """A declared source of data.

    ``auth_mode`` and ``downstream_identity`` say whom the downstream system
    sees: ``user`` (the person running the app, through a gateway token, an
    exchanged IdP token or the passed-through IdP token) or ``service`` (the
    platform's own credential; only data views, ``service_view``). App
    storage is the platform itself and has neither.
    """

    scope: str
    kind: str
    data_class: DataClass
    auth_mode: str | None = None
    downstream_identity: str | None = None


@dataclass(frozen=True, slots=True)
class Observed:
    """Observed counts of one sink (last 30 days)."""

    allowed: int = 0
    denied: int = 0
    max_class: DataClass | None = None
    last_day: date | None = None


@dataclass(frozen=True, slots=True)
class FlowSink:
    """A declared sink with the policy for the app's highest label."""

    sink: str
    target: str
    scope: str | None
    max_class_in: DataClass
    policy: SinkPolicy
    observed: Observed
    #: ``ok``, ``blocked_by_policy`` (calls will be refused) or ``violation``.
    status: str
    note: str | None = None


@dataclass(frozen=True, slots=True)
class AppFlows:
    """Flows of one app's current release."""

    app: App
    release: Release | None
    sources: tuple[FlowSource, ...]
    sinks: tuple[FlowSink, ...]
    label_ceiling: DataClass
    warnings: tuple[str, ...] = field(default_factory=tuple)


def sink_policy(  # noqa: PLR0911 - one return per sink rule
    scope: Scope, label: DataClass, preset: Preset, models: dict[str, LlmModelEntry]
) -> SinkPolicy:
    """Policy for data labelled ``label`` reaching the sink ``scope``.

    Mirrors rule 6 of :func:`papaia_studio_core.policy.evaluate` for a given
    label, so the register shows what the gateway will decide.
    """
    if scope.kind is ScopeKind.LLM:
        if not scope.with_data:
            # Prompts without data: the gateway refuses any labelled context.
            if label > DataClass.PUBLIC:
                return SinkPolicy(False, "class_policy", ("no_data_permission",))
            return SinkPolicy(True, "ok")
        entry = models.get(scope.resource)
        route = route_llm([entry] if entry is not None else [], label, preset)
        if route.model is None:
            return SinkPolicy(False, "class_policy")
        return SinkPolicy(True, "ok", tuple(str(o) for o in route.obligations))
    if scope.kind is ScopeKind.EXPORT:
        rule = preset.export_rule(label)
        if rule is ExportRule.DENY:
            return SinkPolicy(False, "class_policy")
        obligations = ["watermark"]
        if rule is ExportRule.AGGREGATE_ONLY:
            obligations.append(f"aggregate_min_k={preset.k_min}")
        return SinkPolicy(True, "ok", tuple(obligations))
    if scope.kind is ScopeKind.EGRESS:
        if label > preset.egress_max_class:
            return SinkPolicy(False, "class_policy")
        return SinkPolicy(True, "ok", ("log_detail",))
    if scope.kind is ScopeKind.STORE:
        # Rows keep the writer's label; readers need clearance and group
        # membership (row-level filtering in the gateway).
        return SinkPolicy(True, "ok", ("row_label", "reader_filter"))
    return SinkPolicy(True, "ok")


@dataclass(frozen=True, slots=True)
class ObservationIn:
    """One reported observation (validated by the API model)."""

    app_id: uuid.UUID
    release_id: str | None
    day: date
    source_class: DataClass
    sink: str
    target: str
    allowed: int
    denied: int


async def record_observations(
    session: AsyncSession, tenant: str, items: Sequence[ObservationIn], now: datetime
) -> int:
    """Upsert daily observations (the latest report for a key wins, like usage)."""
    known = set((await session.execute(select(App.id).where(App.tenant_id == tenant))).scalars())
    accepted = 0
    for item in items:
        if item.app_id not in known:
            continue
        await session.execute(
            insert(FlowObservation)
            .values(
                id=uuid.uuid4(),
                tenant_id=tenant,
                app_id=item.app_id,
                release_id=item.release_id,
                day=item.day,
                source_class=item.source_class.value,
                sink=item.sink,
                target=item.target,
                allowed=item.allowed,
                denied=item.denied,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=["tenant_id", "app_id", "day", "sink", "target", "source_class"],
                set_={
                    "allowed": item.allowed,
                    "denied": item.denied,
                    "release_id": item.release_id,
                    "updated_at": now,
                },
            )
        )
        accepted += 1
    return accepted


def downstream_identity(scope: Scope, catalog: CatalogView) -> tuple[str | None, str | None]:
    """``(auth_mode, identity)`` the downstream system sees for a source scope.

    Views always run with the data source's service credential. Tools use
    their connector's mode; every mode usable for tools carries the person
    (spec section 4). Unknown connectors and app storage give ``(None, None)``.
    """
    if scope.kind is ScopeKind.VIEW:
        return AuthMode.SERVICE_VIEW.value, "service"
    if scope.kind is ScopeKind.TOOL:
        connector = catalog.connectors.get(scope.connector or "")
        if connector is None:
            return None, None
        mode = connector.auth_mode
        return mode.value, "service" if mode is AuthMode.SERVICE_VIEW else "user"
    return None, None


def _sink_of(scope: Scope) -> tuple[str, str] | None:
    if scope.kind is ScopeKind.LLM:
        return "llm", scope.resource
    if scope.kind is ScopeKind.EXPORT:
        return "export", scope.resource
    if scope.kind is ScopeKind.EGRESS:
        return "egress", scope.resource
    if scope.kind is ScopeKind.STORE:
        return "store", scope.resource
    return None


async def _observed(
    session: AsyncSession, tenant: str, app_ids: Sequence[uuid.UUID], since: date
) -> dict[tuple[uuid.UUID, str, str], Observed]:
    if not app_ids:
        return {}
    rows = (
        await session.execute(
            select(
                FlowObservation.app_id,
                FlowObservation.sink,
                FlowObservation.target,
                FlowObservation.source_class,
                func.sum(FlowObservation.allowed),
                func.sum(FlowObservation.denied),
                func.max(FlowObservation.day),
            )
            .where(
                FlowObservation.tenant_id == tenant,
                FlowObservation.app_id.in_(list(app_ids)),
                FlowObservation.day >= since,
            )
            .group_by(
                FlowObservation.app_id,
                FlowObservation.sink,
                FlowObservation.target,
                FlowObservation.source_class,
            )
        )
    ).all()
    merged: dict[tuple[uuid.UUID, str, str], Observed] = defaultdict(Observed)
    for app_id, sink, target, cls, allowed, denied, last in rows:
        key = (app_id, str(sink), str(target))
        old = merged[key]
        label = parse_data_class(str(cls))
        merged[key] = Observed(
            allowed=old.allowed + int(allowed or 0),
            denied=old.denied + int(denied or 0),
            max_class=(
                label
                if int(allowed or 0) > 0 and (old.max_class is None or label > old.max_class)
                else old.max_class
            ),
            last_day=max(d for d in (old.last_day, last) if d is not None),
        )
    return dict(merged)


def _flows_for(
    app: App,
    release: Release,
    manifest: Manifest,
    catalog: CatalogView,
    preset: Preset,
    models: dict[str, LlmModelEntry],
    observed: dict[tuple[uuid.UUID, str, str], Observed],
) -> AppFlows:
    scopes = sorted(scopes_from_manifest(manifest))
    sources = tuple(
        FlowSource(
            format_scope(s),
            s.kind.value,
            catalog.class_of(s, manifest),
            *downstream_identity(s, catalog),
        )
        for s in scopes
        if s.kind in {ScopeKind.TOOL, ScopeKind.VIEW, ScopeKind.STORE}
    )
    ceiling = max((s.data_class for s in sources), default=DataClass.PUBLIC)
    sinks: list[FlowSink] = []
    warnings: list[str] = []
    for scope in scopes:
        sink = _sink_of(scope)
        if sink is None:
            continue
        kind, target = sink
        label_in = (
            max(ceiling, catalog.class_of(scope, manifest))
            if scope.kind is ScopeKind.STORE
            else ceiling
        )
        policy = sink_policy(scope, label_in, preset, models)
        seen = observed.get((app.id, kind, target), Observed())
        status = "ok" if policy.allowed else "blocked_by_policy"
        observed_policy = (
            sink_policy(scope, seen.max_class, preset, models)
            if seen.max_class is not None
            else None
        )
        if observed_policy is not None and not observed_policy.allowed:
            status = "violation"
            warnings.append(f"{kind}:{target}:observed_above_policy")
        note = None
        shared = manifest.spec.visibility.reach.value != "private"
        if kind == "store" and shared and label_in > DataClass.INTERNAL:
            note = "shared_rows_filtered_by_label"
        sinks.append(
            FlowSink(
                sink=kind,
                target=target,
                scope=format_scope(scope),
                max_class_in=label_in,
                policy=policy,
                observed=seen,
                status=status,
                note=note,
            )
        )
    if manifest.spec.visibility.reach.value != "private":
        sinks.append(
            FlowSink(
                sink="share",
                target=manifest.spec.visibility.reach.value,
                scope=None,
                max_class_in=ceiling,
                policy=SinkPolicy(True, "ok", ("viewer_rights_only",)),
                observed=observed.get((app.id, "share", ""), Observed()),
                status="ok",
                note="each viewer sees only data their own rights allow",
            )
        )
    return AppFlows(app, release, sources, tuple(sinks), ceiling, tuple(warnings))


async def app_flows(
    session: AsyncSession,
    tenant: str,
    catalog: CatalogView,
    preset: Preset,
    now: datetime,
    *,
    app_ids: Sequence[uuid.UUID] | None = None,
) -> list[AppFlows]:
    """Flows of the current release of every app (or of ``app_ids``)."""
    query = (
        select(App, Release)
        .join(Release, Release.id == App.current_release_id)
        .where(App.tenant_id == tenant, Release.tenant_id == tenant)
        .order_by(App.slug)
    )
    if app_ids is not None:
        query = query.where(App.id.in_(list(app_ids)))
    rows = (await session.execute(query)).all()
    models = dict(catalog.llm_models)
    observed = await _observed(
        session, tenant, [app.id for app, _ in rows], now.date() - timedelta(days=30)
    )
    return [
        _flows_for(
            app,
            release,
            manifest_from_mapping(release.manifest),
            catalog,
            preset,
            models,
            observed,
        )
        for app, release in rows
    ]
