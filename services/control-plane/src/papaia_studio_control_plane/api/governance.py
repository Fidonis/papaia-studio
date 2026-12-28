"""``/api/v1``: kill switches, presets and policies, trail, exports, reports, subjects."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import String, and_, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.api.schemas import (
    ImpactOut,
    KillSwitchIn,
    KillSwitchOut,
    LiftIn,
    PolicyDetailOut,
    PolicyIn,
    PolicyOut,
    PolicyRejectIn,
    PresetFieldOut,
    PresetsOut,
    ReidentifyIn,
    SubjectEraseIn,
    SubjectRequestCloseIn,
    SubjectRequestOut,
    SubjectSearchIn,
    TrailEventOut,
    TrailPage,
    TrailVerifyOut,
)
from papaia_studio_control_plane.api.schemas_admin import (
    JournalReapplyOut,
    MetricsOut,
    SubjectExportTableOut,
)
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    KillSwitch,
    PolicyVersion,
    Release,
    Review,
    SubjectRequest,
    TrailAnchor,
    TrailEvent,
)
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import killswitches, policies, reporting, subjects
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_core.policy import KillLevel
from papaia_studio_core.presets import field_metadata, list_builtin_presets, load_preset

router = APIRouter()

_TRAIL_READERS = (*COMPLIANCE_READERS, Role.PLATFORM_ADMIN, Role.ISO_BREAKGLASS)
_REPORT_READERS = (*COMPLIANCE_READERS, Role.PLATFORM_ADMIN, Role.INVENTORY_ADMIN)
#: The data protection officer completes and keeps the records of processing.
_VVT_READERS = (*_REPORT_READERS, Role.DPO)


# -- kill switches -----------------------------------------------------------------


async def _kill_outs(
    session: AsyncSession, actor: Actor, rows: Sequence[KillSwitch]
) -> list[KillSwitchOut]:
    """Kill switches with their target named (app, release or person), in three queries."""
    ids = {
        parsed
        for row in rows
        if row.level in {KillLevel.APP.value, KillLevel.RELEASE.value}
        and (parsed := _as_uuid(row.target)) is not None
    }
    releases: dict[uuid.UUID, tuple[uuid.UUID, int]] = {}
    if ids:
        releases = {
            rid: (app_id, number)
            for rid, app_id, number in (
                await session.execute(
                    select(Release.id, Release.app_id, Release.number).where(
                        Release.tenant_id == actor.tenant, Release.id.in_(ids)
                    )
                )
            ).all()
        }
    app_ids = ids | {app_id for app_id, _ in releases.values()}
    apps: dict[uuid.UUID, str] = {}
    if app_ids:
        apps = {
            app_id: name
            for app_id, name in (
                await session.execute(
                    select(App.id, App.name).where(
                        App.tenant_id == actor.tenant, App.id.in_(app_ids)
                    )
                )
            ).all()
        }
    people = await reporting.display_names(
        session, actor.tenant, [r.target for r in rows if r.level == KillLevel.OWNER.value]
    )
    out: list[KillSwitchOut] = []
    for row in rows:
        out.append(_kill_out(row, actor))
        target = _as_uuid(row.target)
        if row.level == KillLevel.APP.value and target in apps:
            out[-1].target_name = apps[target]
            out[-1].target_app_id = target
        elif row.level == KillLevel.RELEASE.value and target in releases:
            app_id, number = releases[target]
            out[-1].target_name = apps.get(app_id)
            out[-1].target_app_id = app_id
            out[-1].target_release_number = number
        elif (
            row.level == KillLevel.OWNER.value and people.get(row.target, row.target) != row.target
        ):
            out[-1].target_name = people[row.target]
    return out


def _as_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


#: KillSwitchOut fields that come straight from the row.
_KILL_ROW_FIELDS = tuple(
    name
    for name in KillSwitchOut.model_fields
    if name
    not in {
        "is_own",
        "lift_requested_by_me",
        "target_name",
        "target_app_id",
        "target_release_number",
    }
)


def _kill_out(row: KillSwitch, actor: Actor) -> KillSwitchOut:
    """Kill switch with ``is_own`` for the caller (the server enforces four eyes too)."""
    data = {name: getattr(row, name) for name in _KILL_ROW_FIELDS}
    return KillSwitchOut(
        **data,
        is_own=row.created_by == actor.sub,
        lift_requested_by_me=row.lift_requested_by == actor.sub,
    )


def _policy_out(row: PolicyVersion, actor: Actor) -> PolicyOut:
    """Policy version with ``is_own`` for the caller (the server enforces four eyes too)."""
    data = {name: getattr(row, name) for name in PolicyOut.model_fields if name != "is_own"}
    return PolicyOut(**data, is_own=row.proposed_by == actor.sub)


@router.get("/killswitches", response_model=Page[KillSwitchOut], tags=["killswitches"])
async def list_killswitches(
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    active: bool | None = Query(None),
) -> Page[KillSwitchOut]:
    """Kill switches (role ``killswitch``, administrators and compliance readers)."""
    actor.require_role(Role.KILLSWITCH, Role.PLATFORM_ADMIN, Role.HELPDESK, *COMPLIANCE_READERS)
    query = select(KillSwitch).where(KillSwitch.tenant_id == actor.tenant)
    if active is not None:
        query = query.where(KillSwitch.active.is_(active))
    rows, token = await paginate(session, query, KillSwitch.created_at, KillSwitch.id, page)
    return Page[KillSwitchOut](
        items=await _kill_outs(session, actor, list(rows)), next_page_token=token
    )


@router.get("/killswitches:preview", response_model=ImpactOut, tags=["killswitches"])
async def preview_killswitch(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    level: Annotated[KillLevel, Query()],
    target: Annotated[str, Query(min_length=1, max_length=300)],
) -> ImpactOut:
    """Impact preview before triggering."""
    impact = await killswitches.preview(ctx, session, actor, level, target)
    return ImpactOut(
        apps=impact.apps, users=impact.users, high_criticality_apps=impact.high_criticality_apps
    )


@router.post(
    "/killswitches",
    response_model=KillSwitchOut,
    status_code=status.HTTP_201_CREATED,
    tags=["killswitches"],
)
async def trigger_killswitch(
    body: KillSwitchIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> KillSwitchOut:
    """Trigger a kill switch (no four eyes; confirmation within 48 h)."""
    row = await killswitches.trigger(ctx, session, actor, body.level, body.target, body.reason)
    return (await _kill_outs(session, actor, [row]))[0]


@router.post(
    "/killswitches/{switch_id}:confirm", response_model=KillSwitchOut, tags=["killswitches"]
)
async def confirm_killswitch(
    switch_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> KillSwitchOut:
    """Confirm a kill switch (another person while the platform four-eyes setting is on)."""
    row = await killswitches.confirm(ctx, session, actor, switch_id)
    return (await _kill_outs(session, actor, [row]))[0]


@router.post("/killswitches/{switch_id}:lift", response_model=KillSwitchOut, tags=["killswitches"])
async def lift_killswitch(
    switch_id: uuid.UUID, body: LiftIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> KillSwitchOut:
    """Request lifting a kill switch, or complete a request (KE-15).

    The answer shows the switch still ``active`` with ``lift_requested_at`` set
    after a request, and ``active: false`` once the second call completed it.
    While the platform four-eyes setting is on, that call comes from another
    person than the requester and the one who set the switch.
    """
    row = await killswitches.lift(ctx, session, actor, switch_id, body.reason)
    return (await _kill_outs(session, actor, [row]))[0]


# -- presets and policies -------------------------------------------------------------


@router.get("/presets", response_model=PresetsOut, tags=["policies"])
async def presets(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> PresetsOut:
    """Built-in presets and the tenant's active preset."""
    active = await policies.active_preset(ctx, session, actor.tenant)
    row = await policies.active_preset_version(session, actor.tenant)
    return PresetsOut(
        builtin=list(list_builtin_presets()),
        active_name=active.name,
        active_version=row.version if row is not None else None,
        active=active.model_dump(mode="json"),
        fields=[
            PresetFieldOut(
                name=m.name,
                type=m.type,
                allowed=list(m.allowed),
                floor_key=m.floor_key,
                help_key=m.help_key,
                minimum=m.minimum,
                maximum=m.maximum,
                ceiling=m.ceiling,
            )
            for m in field_metadata()
        ],
        builtin_documents={
            name: load_preset(name).model_dump(mode="json") for name in list_builtin_presets()
        },
    )


@router.get("/policies", response_model=Page[PolicyOut], tags=["policies"])
async def list_policies(
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    status_filter: Literal["proposed", "active", "superseded", "rejected"] | None = Query(
        None,
        alias="status",
        description="Only versions in this state; `proposed` lists the open four-eyes proposals",
    ),
) -> Page[PolicyOut]:
    """Policy versions (administrators and compliance readers), oldest first.

    The list grows with every proposal; a console that shows open proposals
    asks for ``status=proposed`` instead of filtering the first page, which
    would miss proposals once there are more versions than one page.
    """
    # The works council reads proposals it has to consent to (RT-10).
    actor.require_role(Role.PLATFORM_ADMIN, Role.WORKS_COUNCIL, *COMPLIANCE_READERS)
    query = select(PolicyVersion).where(PolicyVersion.tenant_id == actor.tenant)
    if status_filter is not None:
        query = query.where(PolicyVersion.status == status_filter)
    rows, token = await paginate(session, query, PolicyVersion.created_at, PolicyVersion.id, page)
    return Page[PolicyOut](items=[_policy_out(r, actor) for r in rows], next_page_token=token)


@router.get("/policies/{policy_id}", response_model=PolicyDetailOut, tags=["policies"])
async def get_policy(policy_id: uuid.UUID, session: SessionDep, actor: ActorDep) -> PolicyDetailOut:
    """One policy version with its content."""
    actor.require_role(Role.PLATFORM_ADMIN, Role.WORKS_COUNCIL, *COMPLIANCE_READERS)
    row = (
        await session.execute(
            select(PolicyVersion).where(
                PolicyVersion.tenant_id == actor.tenant, PolicyVersion.id == policy_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("policy version")
    return PolicyDetailOut(**_policy_out(row, actor).model_dump(), content=row.content)


@router.post(
    "/policies", response_model=PolicyOut, status_code=status.HTTP_201_CREATED, tags=["policies"]
)
async def propose_policy(
    body: PolicyIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> PolicyOut:
    """Propose a preset version (validated against the floors)."""
    return _policy_out(await policies.propose(ctx, session, actor, body.content), actor)


@router.post("/policies/{policy_id}:approve", response_model=PolicyOut, tags=["policies"])
async def approve_policy(
    policy_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> PolicyOut:
    """Activate a proposal (another person while the platform four-eyes setting is on)."""
    return _policy_out(await policies.approve(ctx, session, actor, policy_id), actor)


@router.post("/policies/{policy_id}:reject", response_model=PolicyOut, tags=["policies"])
async def reject_policy(
    policy_id: uuid.UUID,
    body: PolicyRejectIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> PolicyOut:
    """Reject a proposal (another person while the platform four-eyes setting is on)."""
    return _policy_out(await policies.reject(ctx, session, actor, policy_id, body.reason), actor)


# -- trail ---------------------------------------------------------------------------


def module_audit_read(ctx: ContextDep) -> None:
    """Refuse every trail read in the papaia stack (GV-01, ISB-P16, PLT-64-A1).

    papaia-audit is the only place audit rows are read there; the trail stays
    as the origin store for reconcile and restore. A standalone Studio keeps
    its read routes (GE-17).
    """
    if ctx.settings.mode == "suite":
        raise not_found("route")


_MODULE_AUDIT_READ = [Depends(module_audit_read)]


def _subject_app(body: dict[str, Any]) -> str | None:
    subject = body.get("subject")
    value = subject.get("app_id") if isinstance(subject, dict) else None
    return value if isinstance(value, str) and value else None


async def _apps_behind(
    session: AsyncSession, tenant: str, rows: Sequence[TrailEvent]
) -> dict[int, str]:
    """The app each event concerns, also where it names only a review or a version."""
    out: dict[int, str] = {}
    open_rows: dict[int, tuple[uuid.UUID | None, uuid.UUID | None]] = {}
    for row in rows:
        app = _subject_app(row.body)
        if app is not None:
            out[row.seq] = app
            continue
        subject = row.body.get("subject")
        if isinstance(subject, dict):
            release, review = (
                _as_uuid(str(subject.get(key) or "")) for key in ("release_id", "review_id")
            )
            if release is not None or review is not None:
                open_rows[row.seq] = (release, review)
    if not open_rows:
        return out
    apps: dict[uuid.UUID, uuid.UUID] = {}
    for model, position in ((Release, 0), (Review, 1)):
        ids = {found for pair in open_rows.values() if (found := pair[position]) is not None}
        if ids:
            named = await session.execute(
                select(model.id, model.app_id).where(model.tenant_id == tenant, model.id.in_(ids))
            )
            apps.update({i: a for i, a in named.all()})
    for seq, pair in open_rows.items():
        behind = next((apps[i] for i in pair if i is not None and i in apps), None)
        if behind is not None:
            out[seq] = str(behind)
    return out


@router.get("/trail", response_model=TrailPage, tags=["trail"], dependencies=_MODULE_AUDIT_READ)
async def trail(  # noqa: PLR0913 - filters
    session: SessionDep,
    actor: ActorDep,
    after_seq: int = Query(0, ge=0),
    before_seq: int | None = Query(None, ge=1, description="Descending pages: events below"),
    order: Literal["asc", "desc"] = Query("asc", description="Chain order or newest first"),
    limit: int = Query(100, ge=1, le=1000),
    event_type: str | None = Query(None, max_length=48),
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
    app_id: Annotated[uuid.UUID | None, Query(description="Events about this app")] = None,
    actor_pseudonym: str | None = Query(
        None, alias="actor", max_length=64, description="Events of this pseudonym"
    ),
) -> TrailPage:
    """Governance trail in chain order or newest first, with filters."""
    actor.require_role(*_TRAIL_READERS)
    query = select(TrailEvent).where(TrailEvent.tenant_id == actor.tenant)
    if order == "desc":
        if before_seq is not None:
            query = query.where(TrailEvent.seq < before_seq)
    else:
        query = query.where(TrailEvent.seq > after_seq)
    if event_type:
        query = query.where(TrailEvent.event_type == event_type)
    if since:
        query = query.where(TrailEvent.occurred_at >= since)
    if until:
        query = query.where(TrailEvent.occurred_at < until)
    if app_id is not None:
        subject = TrailEvent.body["subject"]
        # Decisions of a review written by an older version name the review and the
        # version only; the chain is never rewritten, so the filter finds them here.
        releases = select(cast(Release.id, String)).where(
            Release.tenant_id == actor.tenant, Release.app_id == app_id
        )
        its_reviews = select(cast(Review.id, String)).where(
            Review.tenant_id == actor.tenant, Review.app_id == app_id
        )
        query = query.where(
            or_(
                subject["app_id"].astext == str(app_id),
                and_(
                    subject["app_id"].astext.is_(None),
                    or_(
                        subject["release_id"].astext.in_(releases),
                        subject["review_id"].astext.in_(its_reviews),
                    ),
                ),
            )
        )
    if actor_pseudonym:
        query = query.where(TrailEvent.actor == actor_pseudonym)
    sort = TrailEvent.seq.desc() if order == "desc" else TrailEvent.seq
    rows = (await session.execute(query.order_by(sort).limit(limit + 1))).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    found = await _apps_behind(session, actor.tenant, rows)
    app_ids = set(found.values())
    names: dict[str, str] = {}
    parsed = {u for a in app_ids if (u := _as_uuid(a)) is not None}
    if parsed:
        names = {
            str(i): n
            for i, n in (
                await session.execute(
                    select(App.id, App.name).where(
                        App.tenant_id == actor.tenant, App.id.in_(parsed)
                    )
                )
            ).all()
        }
    items = []
    for row in rows:
        app = found.get(row.seq)
        items.append(
            TrailEventOut.model_validate(row).model_copy(
                update={"app_id": app, "app_name": names.get(app or "")}
            )
        )
    last = rows[-1].seq if more and rows else None
    return TrailPage(
        items=items,
        next_after_seq=last if order == "asc" else None,
        next_before_seq=last if order == "desc" else None,
    )


@router.get(
    "/trail:verify",
    response_model=TrailVerifyOut,
    tags=["trail"],
    dependencies=_MODULE_AUDIT_READ,
)
async def verify_trail(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    from_anchor: bool = Query(False, description="Start from the latest stored daily anchor"),
) -> TrailVerifyOut:
    """Recompute the hash chain (from the genesis or from the latest anchor)."""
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


@router.get(
    "/trail/export",
    tags=["trail"],
    dependencies=_MODULE_AUDIT_READ,
    response_class=StreamingResponse,
    responses={200: {"content": {"application/x-ndjson": {}}}},
)
async def export_trail(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    after_seq: int = Query(0, ge=0),
) -> StreamingResponse:
    """JSON lines export of the chain (event body, prev_hash, hash) for external verification."""
    actor.require_role(*_TRAIL_READERS)
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.TRAIL_EXPORTED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        data={"after_seq": after_seq},
    )
    lines: list[str] = []
    async for event in ctx.trail.iter_events(session, actor.tenant, after_seq=after_seq):
        lines.append(
            json.dumps(
                {
                    "seq": event.seq,
                    "body": event.body,
                    "prev_hash": event.prev_hash,
                    "hash": event.hash,
                },
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            )
        )

    async def stream() -> AsyncIterator[bytes]:
        for line in lines:
            yield (line + "\n").encode("utf-8")

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@router.post(
    "/trail:reidentify",
    response_model=dict[str, str | None],
    tags=["trail"],
    dependencies=_MODULE_AUDIT_READ,
)
async def reidentify(
    body: ReidentifyIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> dict[str, str | None]:
    """Break-glass re-identification (``iso_breakglass``); DPO and works council are told."""
    actor.require_role(Role.ISO_BREAKGLASS)
    result = await ctx.trail.reidentify(session, actor.tenant, list(body.pseudonyms))
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.TRAIL_REIDENTIFIED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        data={
            "pseudonyms": sorted(body.pseudonyms),
            "incident_reference": body.incident_reference,
            "justification": body.justification,
        },
    )
    for role in (Role.DPO_READER, Role.WORKS_COUNCIL_READER):
        await notify_role(
            session,
            actor.tenant,
            role,
            "breakglass.reidentification",
            data={"incident_reference": body.incident_reference, "count": len(body.pseudonyms)},
        )
    return result


# -- exports and reports ------------------------------------------------------------------


def _export(rows: list[dict[str, Any]], columns: tuple[str, ...], fmt: str, name: str) -> Any:
    if fmt == "csv":
        return PlainTextResponse(
            reporting.to_csv(columns, rows),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
        )
    return rows


@router.get(
    "/exports/inventory",
    tags=["exports"],
    responses={200: {"content": {"application/json": {}, "text/csv": {}}}},
)
async def export_inventory(  # noqa: PLR0913 - one query parameter per filter
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    format: str = Query("json", pattern=r"^(json|csv)$"),
    q: str | None = Query(None, max_length=200, description="Name, slug, team or owner contains"),
    kind: str | None = Query(None, pattern=r"^(app|legacy_tool)$"),
    team: str | None = Query(None, max_length=200),
    state: str | None = Query(None, max_length=64),
    tier: str | None = Query(None, pattern=r"^[GTHK]$"),
    data_class: str | None = Query(None, max_length=64),
    recert_due: bool = Query(False, description="Only entries due for recertification (30 days)"),
) -> Any:
    """Inventory export (JSON or CSV), narrowed by the same filters as the inventory page."""
    actor.require_role(*_REPORT_READERS)
    rows = reporting.filter_inventory(
        await reporting.inventory_rows(session, actor.tenant),
        reporting.InventoryFilter(
            q=q,
            kind=kind,
            team=team,
            state=state,
            tier=tier,
            data_class=data_class,
            recert_due_before=ctx.clock() + timedelta(days=30) if recert_due else None,
        ),
    )
    return _export(rows, reporting.INVENTORY_COLUMNS, format, "inventory")


@router.get(
    "/exports/vvt",
    tags=["exports"],
    responses={200: {"content": {"application/json": {}, "text/csv": {}}}},
)
async def export_vvt(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    format: str = Query("json", pattern=r"^(json|csv)$"),
) -> Any:
    """Records of processing activities (GDPR Art. 30), JSON or CSV."""
    actor.require_role(*_VVT_READERS)
    rows = await reporting.vvt_records(ctx, session, actor.tenant)
    return _export(rows, reporting.VVT_COLUMNS, format, "records-of-processing")


@router.get("/reports/metrics", response_model=MetricsOut, tags=["exports"])
async def metrics(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> MetricsOut:
    """Aggregated metrics; figures about fewer than k people are suppressed."""
    actor.require_role(*_REPORT_READERS)
    return MetricsOut.model_validate(await reporting.metrics_report(ctx, session, actor.tenant))


# -- data subjects -------------------------------------------------------------------------


@router.post(
    "/subjects/search",
    response_model=SubjectRequestOut,
    status_code=status.HTTP_201_CREATED,
    tags=["subjects"],
)
async def subject_search(
    body: SubjectSearchIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SubjectRequestOut:
    """Open a request (reference required) and search app stores."""
    row = await subjects.search(
        ctx, session, actor, body.reference, list(body.identifiers), kind=body.kind
    )
    return SubjectRequestOut.model_validate(row)


@router.get("/subjects/requests/{request_id}", response_model=SubjectRequestOut, tags=["subjects"])
async def subject_request(
    request_id: uuid.UUID, session: SessionDep, actor: ActorDep
) -> SubjectRequestOut:
    """A request (without identifiers), with the name of the person who asked."""
    row = await subjects.get_request(session, actor, request_id)
    return await _subject_out(session, row)


async def _subject_out(session: AsyncSession, row: SubjectRequest) -> SubjectRequestOut:
    out = SubjectRequestOut.model_validate(row)
    approver = row.erasure_approved_by or row.export_approved_by
    names = await reporting.display_names(
        session, row.tenant_id, [sub for sub in (row.subject_sub, approver) if sub is not None]
    )
    return out.model_copy(
        update={
            "person_name": names.get(row.subject_sub or ""),
            "approved_by_name": names.get(approver or ""),
        }
    )


@router.post(
    "/subjects/requests/{request_id}:close", response_model=SubjectRequestOut, tags=["subjects"]
)
async def subject_close(
    request_id: uuid.UUID,
    body: SubjectRequestCloseIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> SubjectRequestOut:
    """Close a correction request as done, or reject it with a reason."""
    row = await subjects.close_rectification(
        ctx, session, actor, request_id, outcome=body.outcome, reason=body.reason
    )
    return await _subject_out(session, row)


@router.post(
    "/subjects/requests/{request_id}:approve-export",
    response_model=SubjectRequestOut,
    tags=["subjects"],
)
async def subject_approve_export(
    request_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SubjectRequestOut:
    """Approve the export (another person while the platform four-eyes setting is on)."""
    row = await subjects.approve_export(ctx, session, actor, request_id)
    return SubjectRequestOut.model_validate(row)


@router.get(
    "/subjects/requests/{request_id}/export",
    response_model=list[SubjectExportTableOut],
    tags=["subjects"],
)
async def subject_export(
    request_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[SubjectExportTableOut]:
    """Rows found for an approved request, with the label of each table's matches."""
    return [
        SubjectExportTableOut.model_validate(t)
        for t in await subjects.export_rows(ctx, session, actor, request_id)
    ]


@router.post("/subjects/erase", response_model=SubjectRequestOut, tags=["subjects"])
async def subject_erase(
    body: SubjectEraseIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SubjectRequestOut:
    """Request erasure of the rows found for a request."""
    row = await subjects.request_erasure(ctx, session, actor, body.request_id)
    return SubjectRequestOut.model_validate(row)


@router.post(
    "/subjects/requests/{request_id}:approve-erasure",
    response_model=SubjectRequestOut,
    tags=["subjects"],
)
async def subject_approve_erasure(
    request_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SubjectRequestOut:
    """Approve the erasure; rows are deleted and journaled (four-eyes setting as for export)."""
    row = await subjects.approve_erasure(ctx, session, actor, request_id)
    return SubjectRequestOut.model_validate(row)


@router.post("/subjects/journal:reapply", response_model=JournalReapplyOut, tags=["subjects"])
async def reapply_journal(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> JournalReapplyOut:
    """Re-apply the deletion journal (run after every backup restore)."""
    return JournalReapplyOut(rows_deleted=await subjects.reapply_journal(ctx, session, actor))
