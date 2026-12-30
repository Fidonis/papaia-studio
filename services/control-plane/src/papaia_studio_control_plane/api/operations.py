"""Console operations: quotas, works council, subject requests, trail check, quiz answers,
qualification self view, kill impact and tool re-pinning (ADR-0018 gap table, ADR-0023).
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.api.governance import module_audit_read
from papaia_studio_control_plane.api.schemas import ToolOut, TrailVerifyOut
from papaia_studio_control_plane.api.schemas_console import (
    KillImpactAppOut,
    KillImpactOut,
    KillTargetIn,
    KillTargetOut,
    KillTargetsOut,
    QualificationModuleOut,
    QualificationSelfOut,
    QuizAnswerResultOut,
    QuizAnswersIn,
    QuotaIn,
    QuotaOut,
    SubjectMatchOut,
    SubjectRequestRejectIn,
    SubjectRequestSummaryOut,
    WorksCouncilItemOut,
)
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppUsageDaily,
    Connector,
    ConnectorTool,
    QualificationEvidence,
    Release,
    SubjectRequest,
    TrailAnchor,
)
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import kill_targets, killswitches, quotas, subjects
from papaia_studio_control_plane.services import qualifications as quals
from papaia_studio_control_plane.services.catalog import schema_hash
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.policy import KillLevel

router = APIRouter()

_TRAIL_READERS = (Role.AUDITOR, Role.DPO_READER, Role.ISO_BREAKGLASS, Role.PLATFORM_ADMIN)


# -- quotas ------------------------------------------------------------------------------------


def _quota_out(view: quotas.QuotaView) -> QuotaOut:
    return QuotaOut(
        id=view.id,
        scope=view.scope,  # type: ignore[arg-type]
        target=view.target,
        kind=view.kind,  # type: ignore[arg-type]
        limit=view.limit,
        effective_limit=view.effective,
        used=view.used,
        period=view.period,  # type: ignore[arg-type]
        enforced_by="gateway",
    )


@router.get("/quotas", response_model=list[QuotaOut], tags=["quotas"])
async def list_quotas(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> list[QuotaOut]:
    """LLM token budgets this month and storage budgets with what each app keeps."""
    actor.require_role(Role.PLATFORM_ADMIN, Role.INVENTORY_ADMIN, *COMPLIANCE_READERS)
    return [_quota_out(v) for v in await quotas.list_quotas(session, actor.tenant, ctx.clock())]


@router.put("/quotas/{quota_id}", response_model=QuotaOut, tags=["quotas"])
async def put_quota(
    quota_id: str, body: QuotaIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> QuotaOut:
    """Set a budget (``null`` removes it).

    Ids ``default_app``, ``app:<id>``, ``team:<name>`` (LLM tokens) and
    ``store_rows:default_app``, ``store_rows:app:<id>``, ``file_bytes:…`` (ADR-0118).
    """
    return _quota_out(await quotas.set_quota(ctx, session, actor, quota_id, body.limit))


@router.delete("/quotas/{quota_id}", status_code=204, tags=["quotas"])
async def delete_quota(
    quota_id: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> None:
    """Remove a budget: a storage budget returns to the default, an LLM budget to none.

    Removing a budget that is not set is no error (ADR-0118).
    """
    await quotas.remove_quota(ctx, session, actor, quota_id)


# -- works council -----------------------------------------------------------------------------

_CATEGORY = {"info": "allowed", "approval": "case_by_case", "forbidden": "forbidden"}


async def _active_users(
    session: AsyncSession, tenant: str, app_ids: list[uuid.UUID], since: Any, k: int
) -> dict[uuid.UUID, int | None]:
    if not app_ids:
        return {}
    rows = await session.execute(
        select(AppUsageDaily.app_id, func.max(AppUsageDaily.distinct_users))
        .where(
            AppUsageDaily.tenant_id == tenant,
            AppUsageDaily.app_id.in_(app_ids),
            AppUsageDaily.day >= since,
        )
        .group_by(AppUsageDaily.app_id)
    )
    return {app_id: (int(n) if int(n or 0) >= k else None) for app_id, n in rows.all()}


@router.get(
    "/compliance/works-council",
    response_model=list[WorksCouncilItemOut],
    tags=["compliance"],
    deprecated=True,
)
async def works_council(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[WorksCouncilItemOut]:
    """Apps whose latest release involves the works council (aggregated, no person data).

    Usage is the highest number of distinct daily users in the last 30 days,
    suppressed below k; the view never contains per-person figures (spec 6.2).
    """
    actor.require_role(Role.WORKS_COUNCIL_READER, Role.WORKS_COUNCIL, Role.DPO_READER)
    preset = await active_preset(ctx, session, actor.tenant)
    rows = (
        await session.execute(
            select(App, Release)
            .join(Release, Release.app_id == App.id)
            .where(App.tenant_id == actor.tenant, Release.tenant_id == actor.tenant)
            .order_by(App.id, Release.number.desc())
        )
    ).all()
    latest: dict[uuid.UUID, tuple[App, Release]] = {}
    for app, release in rows:
        if app.id not in latest and (release.risk or {}).get("works_council") in _CATEGORY:
            latest[app.id] = (app, release)
    now = ctx.clock()
    users = await _active_users(
        session,
        actor.tenant,
        list(latest),
        now.date() - timedelta(days=30),
        ctx.settings.metrics_k_min,
    )
    items: list[WorksCouncilItemOut] = []
    for app, release in sorted(latest.values(), key=lambda t: t[1].created_at, reverse=True):
        route = str(release.risk["works_council"])
        deadline = None
        if route == "info":
            deadline = release.created_at + timedelta(
                days=preset.works_council.objection_period_days
            )
            state = "information"
        elif route == "forbidden":
            state = "blocked"
        else:
            state = "pending" if release.status == "pending_review" else "approved"
        manifest = release.manifest or {}
        meta = manifest.get("metadata", {})
        items.append(
            WorksCouncilItemOut(
                id=release.id,
                app={"id": str(app.id), "slug": app.slug, "name": app.name},
                release_number=release.number,
                category=_CATEGORY[route],  # type: ignore[arg-type]
                state=state,  # type: ignore[arg-type]
                objection_deadline=deadline,
                data_classes=[release.data_class],  # type: ignore[list-item]
                purpose=meta.get("purpose"),
                reach=str(manifest.get("spec", {}).get("visibility", {}).get("reach", "private")),
                active_users=users.get(app.id),
                created_at=release.created_at,
            )
        )
    return items


# -- data subject requests ---------------------------------------------------------------------


def _state(row: SubjectRequest) -> str:
    return {
        "searched": "awaiting_second_person",
        "erasure_pending": "awaiting_second_person",
        "export_approved": "approved",
        "erased": "completed",
        "rejected": "rejected",
    }.get(row.status, "searching")


def _summary(row: SubjectRequest, actor: Actor) -> SubjectRequestSummaryOut:
    return SubjectRequestSummaryOut(
        id=row.id,
        reference=row.reference,
        kind="erasure" if row.kind == "erasure" else "access",
        status=row.status,
        state=_state(row),  # type: ignore[arg-type]
        created_at=row.created_at,
        completed_at=row.completed_at,
        is_own=actor.sub in {row.created_by, row.erasure_requested_by},
        matches=[
            SubjectMatchOut(
                app_id=uuid.UUID(str(r["app_id"])),
                app=str(r["app"]),
                table=str(r["table"]),
                rows=len(r.get("row_keys") or []),
                data_class=r.get("data_class"),
                written=bool(r.get("written")),
            )
            for r in row.results
        ],
    )


@router.get("/subjects/requests", response_model=list[SubjectRequestSummaryOut], tags=["subjects"])
async def subject_requests(session: SessionDep, actor: ActorDep) -> list[SubjectRequestSummaryOut]:
    """Requests of the tenant, newest first (no identifiers)."""
    return [_summary(r, actor) for r in await subjects.list_requests(session, actor)]


@router.post(
    "/subjects/requests/{request_id}:approve",
    response_model=SubjectRequestSummaryOut,
    tags=["subjects"],
)
async def approve_subject_request(
    request_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SubjectRequestSummaryOut:
    """Approve the pending export or erasure (platform four-eyes setting decides who)."""
    return _summary(await subjects.approve(ctx, session, actor, request_id), actor)


@router.post(
    "/subjects/requests/{request_id}:reject",
    response_model=SubjectRequestSummaryOut,
    tags=["subjects"],
)
async def reject_subject_request(
    request_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    body: SubjectRequestRejectIn | None = None,
) -> SubjectRequestSummaryOut:
    """Reject; nothing is read or deleted (platform four-eyes setting decides who)."""
    reason = body.reason if body is not None else None
    return _summary(await subjects.reject(ctx, session, actor, request_id, reason), actor)


# -- trail -------------------------------------------------------------------------------------


@router.get(
    "/trail/verify",
    response_model=TrailVerifyOut,
    tags=["trail"],
    dependencies=[Depends(module_audit_read)],
)
async def verify_trail_path(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    from_anchor: bool = Query(False, description="Start from the latest stored daily anchor"),
) -> TrailVerifyOut:
    """Recompute the hash chain (same as ``/trail:verify``; path form used by the console)."""
    actor.require_role(*_TRAIL_READERS)
    anchor = None
    if from_anchor:
        anchor = (
            await session.execute(
                select(TrailAnchor)
                .where(TrailAnchor.tenant_id == actor.tenant)
                .order_by(TrailAnchor.day.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    result = await ctx.trail.verify(session, actor.tenant, from_anchor=anchor)
    return TrailVerifyOut(
        ok=result.ok,
        checked=result.checked,
        first_invalid_seq=result.first_invalid_seq,
        last_seq=result.last_seq,
        last_hash=result.last_hash,
        anchor_day=anchor.day if anchor is not None else None,
    )


# -- qualification -----------------------------------------------------------------------------


async def _refreshed(ctx: ContextDep, session: SessionDep, actor: Actor) -> Actor:
    evidence = await quals.load_valid_evidence(session, ctx.signer, actor.tenant, actor.sub)
    claimed = tuple(e for e in actor.principal.qualifications if e.source.value == "idp_claim")
    return Actor(
        principal=dataclasses.replace(actor.principal, qualifications=evidence + claimed),
        claims=actor.claims,
    )


@router.get("/qualifications/self", response_model=QualificationSelfOut, tags=["qualifications"])
async def qualification_self(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> QualificationSelfOut:
    """The caller's level, validity, source and the modules on offer (with completion)."""
    preset = await active_preset(ctx, session, actor.tenant)
    status = quals.status_for(actor, preset, ctx.clock())
    rows = (
        (
            await session.execute(
                select(QualificationEvidence)
                .where(
                    QualificationEvidence.tenant_id == actor.tenant,
                    QualificationEvidence.sub == actor.sub,
                    QualificationEvidence.revoked_at.is_(None),
                )
                .order_by(QualificationEvidence.achieved_at.desc())
            )
        )
        .scalars()
        .all()
    )
    best = next((r for r in rows if r.level == int(status.level)), None)
    completed = {str(r.module_version): r.achieved_at for r in rows if r.module_version}
    modules = await quals.tenant_quiz_modules(session, actor.tenant)
    return QualificationSelfOut(
        level=int(status.level),
        level_name=status.level.name,
        maintenance_level=status.maintenance_level.name,
        state=status.state.value,
        achieved_at=best.achieved_at if best is not None else None,
        valid_until=status.valid_until,
        grace_until=status.grace_until,
        reminder_days=status.reminder_days,
        source=best.source if best is not None else None,
        modules=[
            QualificationModuleOut(
                id=m.id,
                title=m.title.get("de" if actor.claims.attributes.get("locale") == "de" else "en")
                or m.title["en"],
                level=int(m.granted_level),
                duration_minutes=max(5, 2 * len(m.questions)),
                completed_at=completed.get(m.module_version),
                has_quiz=True,
                version=m.version,
            )
            for m in modules.values()
        ],
    )


@router.post(
    "/quiz/{module_id}/answers", response_model=QuizAnswerResultOut, tags=["qualifications"]
)
async def quiz_answers(
    module_id: str, body: QuizAnswersIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> QuizAnswerResultOut:
    """Grade answers (console form); answers and scores are not stored."""
    module = await quals.tenant_quiz_module(session, actor.tenant, module_id)
    preset = await active_preset(ctx, session, actor.tenant)
    passed, _ = await quals.submit_quiz(
        ctx, session, actor, module, body.version or module.version, body.answers, preset
    )
    status = quals.status_for(await _refreshed(ctx, session, actor), preset, ctx.clock())
    return QuizAnswerResultOut(
        passed=passed,
        level=int(status.level),
        level_name=status.level.name,
        state=status.state.value,
    )


# -- kill switches -----------------------------------------------------------------------------


@router.post("/killswitches:preview", response_model=KillImpactOut, tags=["killswitches"])
async def kill_impact(
    body: KillTargetIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> KillImpactOut:
    """Impact preview with the affected apps (users aggregated, suppressed below k)."""
    actor.require_role(Role.KILLSWITCH)
    level = KillLevel(body.level)
    apps = await killswitches.affected_apps(session, actor.tenant, level, body.target)
    impact = await killswitches.preview(ctx, session, actor, level, body.target)
    users = await _active_users(
        session,
        actor.tenant,
        [a.id for a in apps],
        ctx.clock().date() - timedelta(days=30),
        ctx.settings.metrics_k_min,
    )
    return KillImpactOut(
        apps=[
            KillImpactAppOut(
                id=a.id,
                name=a.name,
                slug=a.slug,
                criticality=a.criticality,
                tier=a.tier,
                active_users=users.get(a.id),
                emergency_contact=a.emergency_contact,
            )
            for a in sorted(apps, key=lambda a: (a.criticality != "high", a.name))
        ],
        total_apps=impact.apps,
        high_criticality=len(impact.high_criticality_apps),
        users=impact.users,
    )


@router.get("/killswitches:targets", response_model=KillTargetsOut, tags=["killswitches"])
async def find_kill_targets(
    session: SessionDep,
    actor: ActorDep,
    level: Annotated[kill_targets.ListedLevel, Query()],
    q: Annotated[str, Query(max_length=300, description="Words of the name, or the exact id")] = "",
) -> KillTargetsOut:
    """What a switch of ``level`` can stop: names and ids only (role ``killswitch``)."""
    found, more = await kill_targets.find(session, actor, level, q)
    return KillTargetsOut(
        items=[
            KillTargetOut(id=t.id, name=t.name, slug=t.slug, release_number=t.release_number)
            for t in found
        ],
        more=more,
    )


# -- tools -------------------------------------------------------------------------------------


@router.post("/connectors/{name}/tools/{tool}:pin", response_model=ToolOut, tags=["catalog"])
async def pin_observed_tool(
    name: str, tool: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ToolOut:
    """Accept the drifted tool's observed definition as the new pin.

    Only the definition (description, input and output schema) is taken
    over; class, access and required groups stay as the administrator set
    them. The gateway must have reported the observed definition with the
    drift report; a definition that does not hash to the observed pin is
    refused, so a pin always matches what the connector serves.
    """
    actor.require_role(Role.CONNECTOR_ADMIN, Role.PLATFORM_ADMIN)
    connector = (
        await session.execute(
            select(Connector).where(Connector.tenant_id == actor.tenant, Connector.name == name)
        )
    ).scalar_one_or_none()
    if connector is None:
        raise not_found("connector")
    row = (
        await session.execute(
            select(ConnectorTool)
            .where(
                ConnectorTool.tenant_id == actor.tenant,
                ConnectorTool.connector_id == connector.id,
                ConnectorTool.name == tool,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("tool")
    if not row.drift or row.missing:
        raise conflict("not_drifted", "The tool has no observed definition to pin.")
    observed = row.observed_definition
    if not observed:
        raise conflict(
            "definition_not_observed",
            "The gateway has not reported the new definition yet; pin the tool explicitly.",
        )
    digest = schema_hash(
        tool,
        observed.get("inputSchema"),
        description=observed.get("description"),
        output_schema=observed.get("outputSchema"),
    )
    if digest != row.observed_schema_hash:
        raise unprocessable("definition_mismatch", "The observed definition does not match.")
    previous = row.schema_hash
    now = ctx.clock()
    row.input_schema = dict(observed.get("inputSchema") or {})
    row.description = observed.get("description")
    row.output_schema = observed.get("outputSchema")
    row.schema_hash = digest
    row.pinned_by = actor.sub
    row.pinned_at = now
    row.drift = False
    row.observed_definition = None
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.TOOL_PINNED,
        actor_sub=actor.sub,
        now=now,
        subject={"connector": name, "tool": tool},
        data={"from": previous, "to": digest, "via": "observed"},
    )
    await session.flush()
    return ToolOut.model_validate(row)
