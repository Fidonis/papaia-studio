"""``/api/v1/me``, ``/notifications``, ``/qualifications`` and ``/quiz``."""

from __future__ import annotations

import dataclasses
import uuid

from fastapi import APIRouter, Query, Request
from sqlalchemy import or_, select

from papaia_studio_control_plane.api import profile
from papaia_studio_control_plane.api.schemas import (
    EvidenceImport,
    ImportResult,
    MeOut,
    MyQualificationOut,
    NotificationOut,
    QualificationOut,
    QuizResult,
    QuizSubmit,
)
from papaia_studio_control_plane.api.schemas_console import QuizOut
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import ProblemError, not_found
from papaia_studio_control_plane.models import Notification
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.services import four_eyes, reviews
from papaia_studio_control_plane.services import qualifications as service
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.qualification import QualificationStatus

router = APIRouter(tags=["people"])


def _qualification(status: QualificationStatus) -> QualificationOut:
    return QualificationOut(
        level=status.level.name,
        maintenance_level=status.maintenance_level.name,
        state=status.state.value,
        valid_until=status.valid_until,
        grace_until=status.grace_until,
        reminder_days=status.reminder_days,
    )


async def _status(ctx: ContextDep, session: SessionDep, actor: Actor) -> QualificationOut:
    preset = await active_preset(ctx, session, actor.tenant)
    return _qualification(service.status_for(actor, preset, ctx.clock()))


@router.get("/me", response_model=MeOut)
async def me(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> MeOut:
    """The caller: roles, groups and effective qualification."""
    return MeOut(
        sub=actor.sub,
        tenant=actor.tenant,
        roles=sorted(actor.principal.roles),
        groups=sorted(actor.principal.groups),
        qualification=await _status(ctx, session, actor),
        ui_profile=await profile.ui_profile(ctx, session, actor.tenant),
        deputy_max_days=ctx.settings.deputy_max_days,
        four_eyes=four_eyes.current(ctx.settings).value,
    )


@router.get("/notifications", response_model=Page[NotificationOut])
async def notifications(
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    unread: bool = Query(False),
) -> Page[NotificationOut]:
    """Notifications addressed to the caller, or to a role or group of the caller."""
    query = select(Notification).where(
        Notification.tenant_id == actor.tenant,
        or_(
            Notification.recipient_sub == actor.sub,
            Notification.recipient_role.in_(sorted(actor.principal.roles)),
            Notification.recipient_group.in_(sorted(actor.principal.groups)),
        ),
    )
    if unread:
        query = query.where(Notification.read_at.is_(None))
    rows, token = await paginate(session, query, Notification.created_at, Notification.id, page)
    return Page[NotificationOut](
        items=[NotificationOut.model_validate(r) for r in rows], next_page_token=token
    )


@router.post("/notifications/{notification_id}:read", response_model=NotificationOut)
async def mark_read(
    notification_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> NotificationOut:
    """Mark a personal notification as read."""
    row = (
        await session.execute(
            select(Notification).where(
                Notification.tenant_id == actor.tenant,
                Notification.id == notification_id,
                Notification.recipient_sub == actor.sub,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("notification")
    row.read_at = row.read_at or ctx.clock()
    return NotificationOut.model_validate(row)


@router.get("/qualifications/me", response_model=MyQualificationOut, tags=["qualifications"])
async def my_qualification(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> MyQualificationOut:
    """Effective qualification of the caller, and whether reviews may wait for them."""
    status = await _status(ctx, session, actor)
    return MyQualificationOut(
        **status.model_dump(), reviewer=await reviews.may_review(ctx, session, actor)
    )


@router.post("/qualifications:import", response_model=ImportResult, tags=["qualifications"])
async def import_json(
    body: EvidenceImport, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ImportResult:
    """Import evidence from an LMS or an administrator (JSON)."""
    records = [service.ImportRecord.model_validate(r.model_dump()) for r in body.records]
    preset = await active_preset(ctx, session, actor.tenant)
    return ImportResult(imported=await service.import_records(ctx, session, actor, records, preset))


@router.post(
    "/qualifications:import-csv",
    response_model=ImportResult,
    tags=["qualifications"],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"text/csv": {"schema": {"type": "string"}}},
        }
    },
)
async def import_csv(
    request: Request, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ImportResult:
    """Import evidence from CSV (``sub,level,achieved_at[,valid_until,module_version,source]``)."""
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("text/csv"):
        raise ProblemError(415, "unsupported_media_type", "Send text/csv.")
    text = (await request.body()).decode("utf-8-sig", errors="strict")
    records = service.parse_csv(text)
    preset = await active_preset(ctx, session, actor.tenant)
    return ImportResult(imported=await service.import_records(ctx, session, actor, records, preset))


@router.get("/quiz", response_model=list[QuizOut], tags=["qualifications"])
async def list_quizzes(
    session: SessionDep,
    actor: ActorDep,
    locale: str = Query("en", pattern=r"^[a-zA-Z-]{2,10}$"),
) -> list[QuizOut]:
    """Modules of the tenant (questions without answers)."""
    modules = await service.tenant_quiz_modules(session, actor.tenant)
    return [QuizOut.model_validate(service.public_view(m, locale)) for m in modules.values()]


@router.get("/quiz/{module_id}", response_model=QuizOut, tags=["qualifications"])
async def get_quiz(
    module_id: str,
    session: SessionDep,
    actor: ActorDep,
    locale: str = Query("en", pattern=r"^[a-zA-Z-]{2,10}$"),
) -> QuizOut:
    """One module (questions without answers)."""
    module = await service.tenant_quiz_module(session, actor.tenant, module_id)
    return QuizOut.model_validate(service.public_view(module, locale))


@router.post("/quiz/{module_id}:submit", response_model=QuizResult, tags=["qualifications"])
async def submit_quiz(
    module_id: str,
    body: QuizSubmit,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> QuizResult:
    """Grade answers; on success store quiz evidence (capped at Q2). Answers are not stored."""
    module = await service.tenant_quiz_module(session, actor.tenant, module_id)
    preset = await active_preset(ctx, session, actor.tenant)
    passed, _ = await service.submit_quiz(
        ctx, session, actor, module, body.version, body.answers, preset
    )
    evidence = await service.load_valid_evidence(session, ctx.signer, actor.tenant, actor.sub)
    claimed = tuple(e for e in actor.principal.qualifications if e.source.value == "idp_claim")
    refreshed = Actor(
        principal=dataclasses.replace(actor.principal, qualifications=evidence + claimed),
        claims=actor.claims,
    )
    status = service.status_for(refreshed, preset, ctx.clock())
    return QuizResult(passed=passed, qualification=_qualification(status))
