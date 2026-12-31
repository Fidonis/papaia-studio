"""``/api/v1/admin``: dashboard, RBAC overview, access simulator, data flows, security events,
tenant settings and user administration (ADR-0023).

Who may read what:

* platform administrators see everything here;
* inventory administrators and compliance readers (works council reader,
  DPO reader, auditor) see the dashboard, RBAC overview, data flows and
  security events, because these answer "can data leave through apps?";
* the access simulator needs the platform administrator, helpdesk or
  inventory administrator role, and every simulation is trailed: it reveals
  what a named person may do;
* qualification management needs ``qualification_admin``.

No route here shows personal figures below k (spec 7): role holders and
qualification levels are counts, suppressed below ``metrics_k_min``.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Query, Response, status
from sqlalchemy import func, select

from papaia_studio_control_plane.api.schemas import PolicyOut
from papaia_studio_control_plane.api.schemas_admin import (
    AccessSimulationIn,
    AccessSimulationOut,
    AppAccessOut,
    AppFlowsOut,
    ClassCountOut,
    DashboardOut,
    EvidenceAdminOut,
    FlowSinkOut,
    FlowSourceOut,
    GrantQualificationIn,
    GroupAppOut,
    GroupSimulationIn,
    GroupSimulationOut,
    ObservedOut,
    PresetSelectIn,
    RbacOverviewOut,
    RevokeIn,
    RoleHoldersOut,
    RoleMappingOut,
    ScopeDecisionOut,
    SecurityAckIn,
    SecurityBulkAckIn,
    SecurityBulkAckOut,
    SecurityEventOut,
    SinkCheckOut,
    TenantSettingsOut,
    UserDetailOut,
    UserOut,
)
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    ConfigChange,
    Connector,
    ConnectorTool,
    KillSwitch,
    PolicyVersion,
    PrincipalRecord,
    ProblemReport,
    QualificationEvidence,
    Release,
    Review,
    SecurityEvent,
)
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import access, configdocs, flows, policies
from papaia_studio_control_plane.services import qualifications as quals
from papaia_studio_control_plane.services import security_events as events
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.common import get_app, owner_subs
from papaia_studio_control_plane.services.killswitches import active_set
from papaia_studio_control_plane.services.tenant_settings import (
    SETTINGS_COLLECTION,
    SETTINGS_NAME,
    TenantSettings,
    weakens_protection,
)
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.presets import list_builtin_presets, load_preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.qualification import EvidenceSource, QualificationLevel
from papaia_studio_core.scopes import (
    ScopeError,
    ScopeKind,
    format_scope,
    parse_scope,
    scopes_from_manifest,
)

router = APIRouter(prefix="/admin", tags=["admin"])

_READERS = (Role.PLATFORM_ADMIN, Role.INVENTORY_ADMIN, *COMPLIANCE_READERS)
_SIMULATORS = (Role.PLATFORM_ADMIN, Role.HELPDESK, Role.INVENTORY_ADMIN)
_INACTIVE_DAYS = 90


def _k(value: int, k: int) -> int | None:
    return value if value >= k else None


# -- dashboard ---------------------------------------------------------------------------------


async def _count(session: SessionDep, query: Any) -> int:
    return int((await session.execute(query)).scalar_one() or 0)


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> DashboardOut:
    """Key figures: apps by tier and state, reviews, frozen/killed/inactive apps, events."""
    actor.require_role(*_READERS)
    tenant = actor.tenant
    now = ctx.clock()
    apps = (await session.execute(select(App).where(App.tenant_id == tenant))).scalars().all()
    tiers = Counter(a.tier or "-" for a in apps if a.current_release_id)
    states = Counter(a.state for a in apps)
    classes = Counter(a.data_class for a in apps if a.data_class)
    cutoff = now - timedelta(days=_INACTIVE_DAYS)
    inactive = sum(
        1
        for a in apps
        if a.state == "released" and (a.last_used_at or a.created_at) < cutoff and not a.seasonal
    )
    expiring = await _count(
        session,
        select(func.count(func.distinct(QualificationEvidence.sub))).where(
            QualificationEvidence.tenant_id == tenant,
            QualificationEvidence.revoked_at.is_(None),
            QualificationEvidence.valid_until.is_not(None),
            QualificationEvidence.valid_until > now,
            QualificationEvidence.valid_until <= now + timedelta(days=30),
        ),
    )
    return DashboardOut(
        generated_at=now,
        apps_total=len(apps),
        apps_by_tier=dict(sorted(tiers.items())),
        apps_by_state=dict(sorted(states.items())),
        pending_reviews=await _count(
            session,
            select(func.count()).where(Review.tenant_id == tenant, Review.status == "open"),
        ),
        overdue_reviews=await _count(
            session,
            select(func.count()).where(
                Review.tenant_id == tenant, Review.status == "open", Review.due_at < now
            ),
        ),
        frozen_apps=sum(1 for a in apps if a.frozen_at is not None),
        killed_apps=states.get("killed", 0),
        inactive_apps=inactive,
        expiring_qualifications=_k(expiring, ctx.settings.metrics_k_min),
        top_data_classes=[ClassCountOut(data_class=c, apps=n) for c, n in classes.most_common(5)],
        open_security_events=await _count(
            session,
            select(func.count()).where(
                SecurityEvent.tenant_id == tenant, SecurityEvent.acknowledged_at.is_(None)
            ),
        ),
        unacknowledged_high=await _count(
            session,
            select(func.count()).where(
                SecurityEvent.tenant_id == tenant,
                SecurityEvent.acknowledged_at.is_(None),
                SecurityEvent.severity.in_(["high", "critical"]),
            ),
        ),
        active_kill_switches=await _count(
            session,
            select(func.count()).where(KillSwitch.tenant_id == tenant, KillSwitch.active.is_(True)),
        ),
        unconfirmed_kill_switches=await _count(
            session,
            select(func.count()).where(
                KillSwitch.tenant_id == tenant,
                KillSwitch.active.is_(True),
                KillSwitch.confirmed_at.is_(None),
            ),
        ),
        pending_config_changes=await _count(
            session,
            select(func.count()).where(
                ConfigChange.tenant_id == tenant, ConfigChange.status == "pending"
            ),
        ),
        pending_policies=await _count(
            session,
            select(func.count()).where(
                PolicyVersion.tenant_id == tenant, PolicyVersion.status == "proposed"
            ),
        ),
        drifted_tools=await _count(
            session,
            select(func.count()).where(
                ConnectorTool.tenant_id == tenant, ConnectorTool.drift.is_(True)
            ),
        ),
        open_problem_reports=await _count(
            session,
            select(func.count()).where(
                ProblemReport.tenant_id == tenant, ProblemReport.status == "open"
            ),
        ),
    )


# -- RBAC overview -----------------------------------------------------------------------------


@router.get("/rbac", response_model=RbacOverviewOut)
async def rbac_overview(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> RbacOverviewOut:
    """How IdP groups become roles, how qualification is spread, and who reaches each app."""
    actor.require_role(*_READERS)
    tenant = actor.tenant
    k = ctx.settings.metrics_k_min
    mappings = [
        RoleMappingOut(
            name=d.name,
            idp_groups=list(d.spec.get("idp_groups", [])),
            roles=list(d.spec.get("roles", [])),
            qualification=d.spec.get("qualification"),
        )
        for d in await configdocs.list_documents(session, tenant, "role-mappings")
    ]
    records = (
        (
            await session.execute(
                select(PrincipalRecord).where(
                    PrincipalRecord.tenant_id == tenant, PrincipalRecord.active.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    holders = Counter(str(r) for rec in records for r in rec.roles)
    roles = [
        RoleHoldersOut(
            role=role.value,
            holders=holders.get(role.value, 0),
            via_mappings=sorted(m.name for m in mappings if role.value in m.roles),
        )
        for role in Role
    ]
    levels = Counter(
        int(level)
        for (level,) in (
            await session.execute(
                select(func.max(QualificationEvidence.level))
                .where(
                    QualificationEvidence.tenant_id == tenant,
                    QualificationEvidence.revoked_at.is_(None),
                )
                .group_by(QualificationEvidence.sub)
            )
        ).all()
    )
    catalog = await load_catalog(session, tenant)
    apps: list[AppAccessOut] = []
    rows = (
        await session.execute(
            select(App, Release)
            .join(Release, Release.id == App.current_release_id)
            .where(App.tenant_id == tenant)
            .order_by(App.slug)
        )
    ).all()
    for app, release in rows:
        manifest = manifest_from_mapping(release.manifest)
        required: dict[str, list[str]] = {}
        sources = []
        declared = sorted(scopes_from_manifest(manifest))
        for scope in declared:
            if scope.kind is ScopeKind.TOOL:
                entry = catalog.tool(scope)
                groups = sorted(entry.required_groups) if entry is not None else ["<unknown>"]
            elif scope.kind is ScopeKind.VIEW:
                view = catalog.views.get(scope.resource)
                groups = sorted(view.required_groups) if view is not None else ["<unknown>"]
            else:
                continue
            sources.append(catalog.class_of(scope, manifest))
            required[format_scope(scope)] = groups
        visibility = manifest.spec.visibility
        apps.append(
            AppAccessOut(
                app_id=app.id,
                slug=app.slug,
                name=app.name,
                team=app.team,
                reach=visibility.reach.value,
                groups=sorted(visibility.groups),
                testgroup_size=len(visibility.users),
                data_class=release.data_class,
                tier=release.tier,
                required_groups=required,
                label_ceiling=max(sources).value if sources else "public",
                author_level=_author_level(release.author_snapshot),
                scopes=[format_scope(scope) for scope in declared],
            )
        )
    return RbacOverviewOut(
        mappings=mappings,
        roles=roles,
        qualification_by_level={
            QualificationLevel(level).name: _k(n, k) for level, n in sorted(levels.items())
        },
        apps=apps,
        k_min=k,
    )


def _author_level(snapshot: dict[str, Any]) -> str | None:
    levels = [int(q.get("level", 0)) for q in snapshot.get("qualifications") or []]
    return QualificationLevel(max(levels)).name if levels else None


# -- access simulator --------------------------------------------------------------------------


@router.post("/access-simulations", response_model=AccessSimulationOut)
async def simulate_access(
    body: AccessSimulationIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AccessSimulationOut:
    """Per-scope decisions with reason codes and rule traces, plus sink checks (trailed)."""
    actor.require_role(*_SIMULATORS)
    tenant = actor.tenant
    cached = await access.cached_principal(session, ctx.signer, tenant, body.sub)
    if cached is None:
        raise not_found("principal")
    principal, record = cached
    principal = ctx.groups.enrich(principal)
    app = await get_app(session, tenant, body.app_id)
    facts = await access.load_release_facts(session, app, body.release_id)
    if facts is None:
        raise not_found("release")
    wanted = None
    if body.scopes is not None:
        try:
            wanted = [parse_scope(s) for s in body.scopes]
        except ScopeError as exc:
            raise unprocessable("invalid_scope", str(exc)) from exc
    now = ctx.clock()
    preset = await policies.active_preset(ctx, session, tenant)
    catalog = await load_catalog(session, tenant)
    kills = await active_set(session, tenant)
    drifted = frozenset(
        f"{c}/{t}"
        for c, t in (
            await session.execute(
                select(Connector.name, ConnectorTool.name)
                .join(Connector, Connector.id == ConnectorTool.connector_id)
                .where(ConnectorTool.tenant_id == tenant, ConnectorTool.drift.is_(True))
            )
        ).all()
    )
    verdicts = access.decide_scopes(
        principal,
        facts,
        catalog,
        preset,
        kills,
        now,
        scopes=wanted,
        arguments=body.arguments,
        drifted=drifted,
    )
    visible, reason = await access.principal_sees(
        session, principal, app, facts.manifest, facts.owners
    )
    ceiling = access.session_label_ceiling(verdicts)
    sinks: list[SinkCheckOut] = []
    models = dict(catalog.llm_models)
    for v in verdicts:
        if v.scope.kind not in {ScopeKind.LLM, ScopeKind.EXPORT, ScopeKind.EGRESS}:
            continue
        policy = flows.sink_policy(v.scope, ceiling, preset, models)
        sinks.append(
            SinkCheckOut(
                sink=v.scope.kind.value,
                target=v.scope.resource,
                scope=format_scope(v.scope),
                label=ceiling.value,
                allowed=policy.allowed,
                reason_code=policy.reason_code,
                obligations=list(policy.obligations),
            )
        )
    status = principal.qualification(
        now, baseline=preset.baseline_level, grace_days=preset.qualification.grace_days
    )
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.ACCESS_SIMULATED,
        actor_sub=actor.sub,
        now=now,
        subject={
            "app_id": str(app.id),
            "release_id": str(facts.release.id),
            "target": await ctx.trail.pseudonymize(session, tenant, body.sub),
        },
        data={"scopes": len(verdicts)},
    )
    return AccessSimulationOut(
        sub=body.sub,
        display_name=record.display_name,
        app_id=app.id,
        release_id=facts.release.id,
        visible=visible,
        visibility_reason=reason,
        qualification=status.level.name,
        groups=sorted(principal.groups),
        roles=sorted(principal.roles),
        session_label_ceiling=ceiling.value,
        decisions=[
            ScopeDecisionOut(
                scope=format_scope(v.scope),
                kind=v.scope.kind.value,
                data_class=v.data_class.value,
                outcome=v.outcome,  # type: ignore[arg-type]
                allow=v.decision.allow,
                reason_code=v.decision.reason_code.value,
                obligations=[str(o) for o in v.decision.obligations],
                trace=[{"rule": r, "result": res} for r, res in v.trace],
            )
            for v in verdicts
        ],
        sinks=sinks,
        notes=[
            "qualification_from_signed_store_only",
            "row_level_labels_applied_by_gateway",
        ],
    )


def _decision_out(v: access.ScopeVerdict) -> ScopeDecisionOut:
    return ScopeDecisionOut(
        scope=format_scope(v.scope),
        kind=v.scope.kind.value,
        data_class=v.data_class.value,
        outcome=v.outcome,  # type: ignore[arg-type]
        allow=v.decision.allow,
        reason_code=v.decision.reason_code.value,
        obligations=[str(o) for o in v.decision.obligations],
        trace=[{"rule": r, "result": res} for r, res in v.trace],
    )


#: Stands for "a member of these groups"; never a real account (subjects need no ``|``).
_GROUP_SUBJECT = "simulation:group-member"


@router.post("/group-simulations", response_model=GroupSimulationOut)
async def simulate_group(
    body: GroupSimulationIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> GroupSimulationOut:
    """What a member of these groups and roles may do in every live app, and why (no names).

    The same evaluation as the person simulation, for a synthetic principal
    holding exactly these groups and roles and no qualification evidence. It
    reveals nobody's rights, so it is not trailed; the person mode is.
    """
    actor.require_role(*_SIMULATORS)
    if not body.groups and not body.roles:
        raise unprocessable("simulation_subject_missing", "Name at least one group or role.")
    tenant = actor.tenant
    principal = ctx.groups.enrich(
        Principal(
            sub=_GROUP_SUBJECT,
            tenant=tenant,
            groups=frozenset(body.groups),
            roles=frozenset(body.roles),
        )
    )
    query = select(App).where(App.tenant_id == tenant, App.current_release_id.is_not(None))
    if body.app_ids is not None:
        query = query.where(App.id.in_(body.app_ids))
    apps = (await session.execute(query.order_by(App.name, App.slug))).scalars().all()
    now = ctx.clock()
    preset = await policies.active_preset(ctx, session, tenant)
    catalog = await load_catalog(session, tenant)
    kills = await active_set(session, tenant)
    out: list[GroupAppOut] = []
    for app in apps:
        facts = await access.load_release_facts(session, app)
        if facts is None:
            continue
        verdicts = access.decide_scopes(principal, facts, catalog, preset, kills, now)
        visible, reason = await access.principal_sees(
            session, principal, app, facts.manifest, facts.owners, teams=frozenset()
        )
        granted = sum(1 for v in verdicts if v.decision.allow)
        out.append(
            GroupAppOut(
                app_id=app.id,
                slug=app.slug,
                name=app.name,
                release_id=facts.release.id,
                visible=visible,
                visibility_reason=reason,
                granted=granted,
                denied=len(verdicts) - granted,
                session_label_ceiling=access.session_label_ceiling(verdicts).value,
                decisions=[_decision_out(v) for v in verdicts],
            )
        )
    return GroupSimulationOut(
        groups=sorted(principal.groups),
        roles=sorted(principal.roles),
        apps=out,
        notes=[
            "group_member_without_qualification",
            "team_membership_by_scim_not_simulated",
            "row_level_labels_applied_by_gateway",
        ],
    )


# -- data flows --------------------------------------------------------------------------------


def _flows_out(item: flows.AppFlows) -> AppFlowsOut:
    return AppFlowsOut(
        app_id=item.app.id,
        slug=item.app.slug,
        name=item.app.name,
        release_id=item.release.id if item.release is not None else None,
        label_ceiling=item.label_ceiling.value,
        sources=[
            FlowSourceOut(
                scope=s.scope,
                kind=s.kind,
                data_class=s.data_class.value,
                auth_mode=s.auth_mode,
                downstream_identity=s.downstream_identity,  # type: ignore[arg-type]
            )
            for s in item.sources
        ],
        sinks=[
            FlowSinkOut(
                sink=s.sink,
                target=s.target,
                scope=s.scope,
                max_class_in=s.max_class_in.value,
                allowed=s.policy.allowed,
                reason_code=s.policy.reason_code,
                obligations=list(s.policy.obligations),
                observed=ObservedOut(
                    allowed=s.observed.allowed,
                    denied=s.observed.denied,
                    max_class=s.observed.max_class.value if s.observed.max_class else None,
                    last_day=s.observed.last_day,
                ),
                status=s.status,  # type: ignore[arg-type]
                note=s.note,
            )
            for s in item.sinks
        ],
        warnings=list(item.warnings),
    )


@router.get("/data-flows", response_model=list[AppFlowsOut])
async def data_flows(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    only_issues: bool = Query(False, description="Only apps with blocked or violating sinks"),
) -> list[AppFlowsOut]:
    """Register of information flows over all released apps (spec 7, ADR-0020)."""
    actor.require_role(*_READERS)
    preset = await policies.active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    result = await flows.app_flows(session, actor.tenant, catalog, preset, ctx.clock())
    if only_issues:
        result = [r for r in result if any(s.status != "ok" for s in r.sinks)]
    return [_flows_out(r) for r in result]


app_router = APIRouter(prefix="/apps", tags=["admin"])


@app_router.get("/{app_id}/data-flows", response_model=AppFlowsOut)
async def app_data_flows(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppFlowsOut:
    """Information flows of one app (owners, administrators and compliance readers)."""
    app = await get_app(session, actor.tenant, app_id)
    if actor.sub not in (await owner_subs(session, app)).values():
        actor.require_role(*_READERS)
    preset = await policies.active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    result = await flows.app_flows(
        session, actor.tenant, catalog, preset, ctx.clock(), app_ids=[app.id]
    )
    if not result:
        raise not_found("release")
    return _flows_out(result[0])


# -- security events ---------------------------------------------------------------------------


@router.get("/security-events", response_model=Page[SecurityEventOut])
async def security_events(  # noqa: PLR0913 - filters
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    kind: Annotated[str | None, Query(max_length=64)] = None,
    severity: Annotated[str | None, Query(pattern=r"^(info|warn|high|critical)$")] = None,
    app_id: uuid.UUID | None = None,
    acknowledged: bool | None = None,
    since: datetime | None = None,
) -> Page[SecurityEventOut]:
    """Events with filters (``kind`` may end in ``*`` for a prefix, e.g. ``anomaly.*``)."""
    actor.require_role(*_READERS, Role.KILLSWITCH)
    query = select(SecurityEvent).where(SecurityEvent.tenant_id == actor.tenant)
    if kind:
        query = query.where(
            SecurityEvent.kind.startswith(kind[:-1])
            if kind.endswith("*")
            else SecurityEvent.kind == kind
        )
    if severity:
        query = query.where(SecurityEvent.severity == severity)
    if app_id:
        query = query.where(SecurityEvent.app_id == app_id)
    if acknowledged is not None:
        query = query.where(
            SecurityEvent.acknowledged_at.is_not(None)
            if acknowledged
            else SecurityEvent.acknowledged_at.is_(None)
        )
    if since:
        query = query.where(SecurityEvent.occurred_at >= since)
    rows, token = await paginate(session, query, SecurityEvent.created_at, SecurityEvent.id, page)
    return Page[SecurityEventOut](
        items=[SecurityEventOut.model_validate(r) for r in rows], next_page_token=token
    )


@router.get("/anomalies", response_model=Page[SecurityEventOut])
async def anomalies(session: SessionDep, actor: ActorDep, page: PageDep) -> Page[SecurityEventOut]:
    """Anomaly events (volume spikes, unusual hours, denial bursts) and their responses."""
    actor.require_role(*_READERS, Role.KILLSWITCH)
    query = select(SecurityEvent).where(
        SecurityEvent.tenant_id == actor.tenant, SecurityEvent.kind.startswith("anomaly.")
    )
    rows, token = await paginate(session, query, SecurityEvent.created_at, SecurityEvent.id, page)
    return Page[SecurityEventOut](
        items=[SecurityEventOut.model_validate(r) for r in rows], next_page_token=token
    )


@router.post("/security-events:acknowledge", response_model=SecurityBulkAckOut)
async def acknowledge_events(
    body: SecurityBulkAckIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SecurityBulkAckOut:
    """Mark several events as handled with one note; each is recorded on its own."""
    actor.require_role(Role.PLATFORM_ADMIN, Role.KILLSWITCH)
    done = await events.acknowledge_many(
        ctx, session, actor, list(dict.fromkeys(body.ids)), body.note
    )
    return SecurityBulkAckOut(acknowledged=done, skipped=len(set(body.ids)) - len(done))


@router.post("/security-events/{event_id}:acknowledge", response_model=SecurityEventOut)
async def acknowledge_event(
    event_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    body: SecurityAckIn | None = None,
) -> SecurityEventOut:
    """Mark an event as handled (platform administrators and the kill-switch role)."""
    actor.require_role(Role.PLATFORM_ADMIN, Role.KILLSWITCH)
    note = body.note if body is not None else None
    return SecurityEventOut.model_validate(
        await events.acknowledge(ctx, session, actor, event_id, note)
    )


# -- tenant settings and preset selection ------------------------------------------------------


async def _settings_out(ctx: ContextDep, session: SessionDep, actor: Actor) -> TenantSettingsOut:
    row = await configdocs.get_document(session, actor.tenant, SETTINGS_COLLECTION, SETTINGS_NAME)
    current = TenantSettings.model_validate(row.spec if row is not None else {})
    preset = await policies.active_preset(ctx, session, actor.tenant)
    version = await policies.active_preset_version(session, actor.tenant)
    return TenantSettingsOut(
        settings=current.model_dump(mode="json"),
        version=row.version if row is not None else None,
        active_preset=preset.name,
        active_preset_version=version.version if version is not None else None,
        builtin_presets=list(list_builtin_presets()),
    )


@router.get("/settings", response_model=TenantSettingsOut)
async def get_settings(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> TenantSettingsOut:
    """Tenant settings and the active preset."""
    actor.require_role(*_READERS)
    return await _settings_out(ctx, session, actor)


@router.put("/settings", response_model=TenantSettingsOut)
async def put_settings(
    body: TenantSettings, response: Response, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> TenantSettingsOut:
    """Replace the tenant settings (trailed; same path as ``config/tenant-settings/default``)."""
    actor.require_role(Role.PLATFORM_ADMIN)
    spec = body.model_dump(mode="json", exclude_defaults=True)
    row = await configdocs.get_document(session, actor.tenant, SETTINGS_COLLECTION, SETTINGS_NAME)
    if row is not None and configdocs.canonical_hash(spec) == row.content_hash:
        return await _settings_out(ctx, session, actor)
    current = TenantSettings.model_validate(row.spec if row is not None else {})
    if weakens_protection(current, body):
        # New link hosts, looser budgets or a softer anomaly response wait for
        # an approval; what is in force stays (HTTP 202, ADR-0030).
        diff = configdocs.unified_diff(
            SETTINGS_COLLECTION, SETTINGS_NAME, row.spec if row is not None else None, spec
        )
        change = await configdocs.propose_change(
            ctx, session, actor, SETTINGS_COLLECTION, SETTINGS_NAME, spec, diff
        )
        response.status_code = status.HTTP_202_ACCEPTED
        out = await _settings_out(ctx, session, actor)
        return out.model_copy(update={"pending_change_id": change.id})
    await configdocs.store_document(
        ctx, session, actor.tenant, SETTINGS_COLLECTION, SETTINGS_NAME, spec, actor.sub
    )
    return await _settings_out(ctx, session, actor)


@router.post("/settings/preset", response_model=PolicyOut, status_code=201)
async def select_preset(
    body: PresetSelectIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> PolicyOut:
    """Propose a built-in preset; an administrator approves it under ``/policies``."""
    if body.preset not in list_builtin_presets():
        raise unprocessable("unknown_preset", "This preset does not exist.")
    content = yaml.safe_dump(
        load_preset(body.preset).model_dump(mode="json"), sort_keys=True, allow_unicode=True
    )
    row = await policies.propose(ctx, session, actor, content)
    # The caller proposed it, so it is her own while it waits.
    fields = {name: getattr(row, name) for name in PolicyOut.model_fields if name != "is_own"}
    return PolicyOut(**fields, is_own=True)


# -- users and qualification -------------------------------------------------------------------


@router.get("/users", response_model=Page[UserOut])
async def users(
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    active: bool | None = None,
    role: Annotated[
        str | None, Query(pattern=r"^[a-z][a-z_]{0,63}$", description="Holders of this role")
    ] = None,
) -> Page[UserOut]:
    """Accounts from the principal cache (administrators, helpdesk, qualification admins)."""
    actor.require_role(Role.PLATFORM_ADMIN, Role.HELPDESK, Role.QUALIFICATION_ADMIN)
    query = select(PrincipalRecord).where(PrincipalRecord.tenant_id == actor.tenant)
    if q:
        like = f"%{q.lower()}%"
        query = query.where(
            func.lower(func.coalesce(PrincipalRecord.display_name, "")).like(like)
            | func.lower(PrincipalRecord.sub).like(like)
        )
    if active is not None:
        query = query.where(PrincipalRecord.active.is_(active))
    if role:
        query = query.where(PrincipalRecord.roles.contains([role]))
    rows, token = await paginate(
        session, query, PrincipalRecord.created_at, PrincipalRecord.id, page
    )
    return Page[UserOut](items=[_user(r) for r in rows], next_page_token=token)


def _user(row: PrincipalRecord) -> UserOut:
    return UserOut(
        sub=row.sub,
        display_name=row.display_name,
        department=row.department,
        account_type=row.account_type,
        active=row.active,
        roles=sorted(str(r) for r in row.roles),
        groups=sorted(str(g) for g in row.groups),
        last_seen_at=row.last_seen_at,
    )


@router.get("/users/{sub}", response_model=UserDetailOut)
async def user_detail(
    sub: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> UserDetailOut:
    """Account, qualification evidence and the apps the person can open (with label ceiling)."""
    actor.require_role(Role.PLATFORM_ADMIN, Role.HELPDESK, Role.QUALIFICATION_ADMIN)
    cached = await access.cached_principal(session, ctx.signer, actor.tenant, sub)
    if cached is None:
        raise not_found("principal")
    principal, record = cached
    principal = ctx.groups.enrich(principal)
    now = ctx.clock()
    preset = await policies.active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    kills = await active_set(session, actor.tenant)
    rows = (
        (
            await session.execute(
                select(QualificationEvidence)
                .where(
                    QualificationEvidence.tenant_id == actor.tenant,
                    QualificationEvidence.sub == sub,
                )
                .order_by(QualificationEvidence.achieved_at.desc())
            )
        )
        .scalars()
        .all()
    )
    apps: list[dict[str, Any]] = []
    released = (
        (
            await session.execute(
                select(App)
                .where(App.tenant_id == actor.tenant, App.current_release_id.is_not(None))
                .order_by(App.slug)
            )
        )
        .scalars()
        .all()
    )
    for app in released:
        facts = await access.load_release_facts(session, app)
        if facts is None:
            continue
        visible, reason = await access.principal_sees(
            session, principal, app, facts.manifest, facts.owners
        )
        if not visible:
            continue
        verdicts = access.decide_scopes(principal, facts, catalog, preset, kills, now)
        apps.append(
            {
                "app_id": str(app.id),
                "slug": app.slug,
                "name": app.name,
                "via": reason,
                "granted": sum(1 for v in verdicts if v.granted),
                "denied": sum(1 for v in verdicts if not v.granted),
                "label_ceiling": access.session_label_ceiling(verdicts).value,
            }
        )
    status = principal.qualification(
        now, baseline=preset.baseline_level, grace_days=preset.qualification.grace_days
    )
    base = _user(record)
    return UserDetailOut(
        **base.model_dump(),
        qualification=status.level.name,
        qualification_state=status.state.value,
        evidence=[
            EvidenceAdminOut(
                id=r.id,
                level=QualificationLevel(r.level).name,
                source=r.source,
                achieved_at=r.achieved_at,
                valid_until=r.valid_until,
                module_version=r.module_version,
                revoked_at=r.revoked_at,
                signature_valid=ctx.signer.verify(quals.row_fields(r), r.signature),
            )
            for r in rows
        ],
        apps=apps,
    )


@router.post("/users/{sub}/qualifications", response_model=UserDetailOut, status_code=201)
async def grant_qualification(
    sub: str, body: GrantQualificationIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> UserDetailOut:
    """Record administrator evidence (same rules as the import: Q4 only via IdP groups)."""
    actor.require_role(Role.QUALIFICATION_ADMIN)
    record = quals.ImportRecord(
        sub=sub,
        level=QualificationLevel.parse(body.level),
        source=EvidenceSource.ADMIN_IMPORT,
        achieved_at=ctx.clock(),
        valid_until=body.valid_until,
        module_version=None,
    )
    preset = await policies.active_preset(ctx, session, actor.tenant)
    await quals.import_records(ctx, session, actor, [record], preset)
    return await user_detail(sub, ctx, session, actor)


@router.post("/users/{sub}/qualifications/{evidence_id}:revoke", response_model=UserDetailOut)
async def revoke_qualification(  # noqa: PLR0913 - path and body
    sub: str,
    evidence_id: uuid.UUID,
    body: RevokeIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> UserDetailOut:
    """Revoke one evidence record (trailed; the person's level drops immediately)."""
    actor.require_role(Role.QUALIFICATION_ADMIN)
    row = (
        await session.execute(
            select(QualificationEvidence)
            .where(
                QualificationEvidence.tenant_id == actor.tenant,
                QualificationEvidence.sub == sub,
                QualificationEvidence.id == evidence_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("qualification evidence")
    if row.revoked_at is not None:
        raise conflict("already_revoked", "The evidence is already revoked.")
    now = ctx.clock()
    row.revoked_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.QUALIFICATION_REVOKED,
        actor_sub=actor.sub,
        now=now,
        subject={"target": await ctx.trail.pseudonymize(session, actor.tenant, sub)},
        data={"level": QualificationLevel(row.level).name, "reason": body.reason},
    )
    await session.flush()
    return await user_detail(sub, ctx, session, actor)
