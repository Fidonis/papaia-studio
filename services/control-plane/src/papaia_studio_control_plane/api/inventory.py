"""``/api/v1``: inventory, legacy tools, owners, handover tasks and recertifications."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, status
from sqlalchemy import or_, select

from papaia_studio_control_plane.api.schemas import (
    HandoverComplete,
    HandoverOut,
    LegacyToolIn,
    LegacyToolOut,
    LegacyToolPatch,
    OwnershipOut,
    RecertificationConfirm,
    RecertificationOut,
)
from papaia_studio_control_plane.api.schemas_admin import InventoryRowOut
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    AppOwner,
    HandoverTask,
    LegacyTool,
    Recertification,
)
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import lifecycle, reporting
from papaia_studio_control_plane.services.principals import principal_from_cache

router = APIRouter(tags=["inventory"])

_INVENTORY_READERS = (*COMPLIANCE_READERS, Role.INVENTORY_ADMIN, Role.PLATFORM_ADMIN, Role.HELPDESK)


@router.get("/inventory", response_model=list[InventoryRowOut])
async def inventory(session: SessionDep, actor: ActorDep) -> list[InventoryRowOut]:
    """Apps and legacy tools (inventory readers and administrators)."""
    actor.require_role(*_INVENTORY_READERS)
    return [
        InventoryRowOut.model_validate(r)
        for r in await reporting.inventory_rows(session, actor.tenant)
    ]


# -- legacy tools ---------------------------------------------------------------


@router.get("/legacy-tools", response_model=Page[LegacyToolOut])
async def list_legacy_tools(
    session: SessionDep, actor: ActorDep, page: PageDep
) -> Page[LegacyToolOut]:
    """Legacy tools the caller owns (readers and administrators: all)."""
    query = select(LegacyTool).where(LegacyTool.tenant_id == actor.tenant)
    if not actor.has_role(*_INVENTORY_READERS):
        query = query.where(
            or_(LegacyTool.accountable_sub == actor.sub, LegacyTool.deputy_sub == actor.sub)
        )
    rows, token = await paginate(session, query, LegacyTool.created_at, LegacyTool.id, page)
    return Page[LegacyToolOut](
        items=[LegacyToolOut.model_validate(r) for r in rows], next_page_token=token
    )


@router.post("/legacy-tools", response_model=LegacyToolOut, status_code=status.HTTP_201_CREATED)
async def create_legacy_tool(
    body: LegacyToolIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> LegacyToolOut:
    """Register a tool that is not hosted on papaia Studio (any employee may register)."""
    for sub in [body.accountable, body.deputy]:
        if sub and await principal_from_cache(session, ctx.signer, actor.tenant, sub) is None:
            raise unprocessable("owner_unknown", "Owners must be active, known accounts.")
    exists = (
        await session.execute(
            select(LegacyTool.id).where(
                LegacyTool.tenant_id == actor.tenant, LegacyTool.name == body.name
            )
        )
    ).first()
    if exists is not None:
        raise conflict("name_taken", "A legacy tool with this name already exists.")
    now = ctx.clock()
    tool = LegacyTool(
        tenant_id=actor.tenant,
        name=body.name,
        kind=body.kind,
        location=body.location,
        team=body.team,
        accountable_sub=body.accountable,
        deputy_sub=body.deputy,
        data_class=body.data_class.value,
        purpose=body.purpose,
        criticality=body.criticality,
        target_date=body.target_date,
        status="active",
        created_by=actor.sub,
        next_recert_due_at=lifecycle.legacy_recert_due(now, body.data_class),
        updated_at=now,
    )
    session.add(tool)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.LEGACY_TOOL_CHANGED,
        actor_sub=actor.sub,
        now=now,
        subject={"legacy_tool_id": str(tool.id)},
        data={"op": "created", "data_class": tool.data_class},
    )
    return LegacyToolOut.model_validate(tool)


@router.patch("/legacy-tools/{tool_id}", response_model=LegacyToolOut)
async def patch_legacy_tool(
    tool_id: uuid.UUID,
    body: LegacyToolPatch,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> LegacyToolOut:
    """Update a legacy tool (owners and inventory administrators)."""
    tool = (
        await session.execute(
            select(LegacyTool)
            .where(LegacyTool.tenant_id == actor.tenant, LegacyTool.id == tool_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if tool is None or (
        actor.sub not in {tool.accountable_sub, tool.deputy_sub}
        and not actor.has_role(Role.INVENTORY_ADMIN)
    ):
        raise not_found("legacy tool")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("status") == "decommissioned" and not (
        changes.get("decommission_evidence") or tool.decommission_evidence
    ):
        raise unprocessable("evidence_required", "Decommissioning needs evidence (MIG-07).")
    for key, value in changes.items():
        setattr(tool, key, value.value if key == "data_class" and value is not None else value)
    tool.updated_at = ctx.clock()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.LEGACY_TOOL_CHANGED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"legacy_tool_id": str(tool.id)},
        data={"op": "updated", "fields": sorted(changes)},
    )
    return LegacyToolOut.model_validate(tool)


# -- owners ------------------------------------------------------------------------


@router.get("/owners", response_model=list[OwnershipOut])
async def owners(
    session: SessionDep,
    actor: ActorDep,
    sub: str | None = Query(None, max_length=255),
) -> list[OwnershipOut]:
    """Ownerships of the caller (administrators may query any subject)."""
    target = sub or actor.sub
    if target != actor.sub:
        actor.require_role(*_INVENTORY_READERS)
    rows = (
        await session.execute(
            select(AppOwner).where(AppOwner.tenant_id == actor.tenant, AppOwner.sub == target)
        )
    ).scalars()
    return [OwnershipOut.model_validate(r) for r in rows]


# -- handover tasks ----------------------------------------------------------------


@router.get("/handover-tasks", response_model=Page[HandoverOut])
async def handover_tasks(
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    status_filter: str | None = Query(
        "open", alias="status", pattern=r"^(open|completed|expired)$"
    ),
) -> Page[HandoverOut]:
    """Tasks for the caller's teams and apps (administrators: all)."""
    query = select(HandoverTask).where(HandoverTask.tenant_id == actor.tenant)
    if status_filter:
        query = query.where(HandoverTask.status == status_filter)
    if not actor.has_role(*_INVENTORY_READERS):
        owned = select(AppOwner.app_id).where(
            AppOwner.tenant_id == actor.tenant, AppOwner.sub == actor.sub
        )
        query = query.where(
            or_(
                HandoverTask.team.in_(sorted(actor.principal.groups)),
                HandoverTask.app_id.in_(owned),
            )
        )
    rows, token = await paginate(session, query, HandoverTask.created_at, HandoverTask.id, page)
    return Page[HandoverOut](
        items=[HandoverOut.model_validate(r) for r in rows], next_page_token=token
    )


@router.post("/handover-tasks/{task_id}:complete", response_model=HandoverOut)
async def complete_handover(
    task_id: uuid.UUID,
    body: HandoverComplete,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> HandoverOut:
    """Hand the item over to new, qualified owners."""
    task = await lifecycle.complete_handover(
        ctx, session, actor, task_id, body.accountable, body.deputy
    )
    return HandoverOut.model_validate(task)


# -- recertifications ----------------------------------------------------------------


@router.get("/recertifications", response_model=Page[RecertificationOut])
async def recertifications(
    session: SessionDep, actor: ActorDep, page: PageDep
) -> Page[RecertificationOut]:
    """Open recertifications of the caller's items (administrators: all)."""
    query = select(Recertification).where(Recertification.tenant_id == actor.tenant)
    if not actor.has_role(*_INVENTORY_READERS):
        owned = select(AppOwner.app_id).where(
            AppOwner.tenant_id == actor.tenant, AppOwner.sub == actor.sub
        )
        tools = select(LegacyTool.id).where(
            LegacyTool.tenant_id == actor.tenant,
            or_(LegacyTool.accountable_sub == actor.sub, LegacyTool.deputy_sub == actor.sub),
        )
        query = query.where(
            or_(Recertification.app_id.in_(owned), Recertification.legacy_tool_id.in_(tools))
        )
    rows, token = await paginate(
        session, query, Recertification.created_at, Recertification.id, page
    )
    return Page[RecertificationOut](
        items=[RecertificationOut.model_validate(r) for r in rows], next_page_token=token
    )


@router.post("/recertifications/{recert_id}:confirm", response_model=RecertificationOut)
async def confirm_recertification(
    recert_id: uuid.UUID,
    body: RecertificationConfirm,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> RecertificationOut:
    """Confirm purpose, audience, scopes, retention and criticality."""
    recert = await lifecycle.confirm_recertification(
        ctx, session, actor, recert_id, body.model_dump()
    )
    return RecertificationOut.model_validate(recert)


__all__ = ["router"]
