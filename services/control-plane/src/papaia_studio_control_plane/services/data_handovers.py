"""Handovers from papaia Data (S-15): received, checked against Data, drafted once.

A handover is a versioned reference without data (``papaia.data-handover/1``).
The gateway accepts it from Data with the person's exchanged token and hands
it here with that person's assertion; the control plane validates it again
against the pinned schema and keeps one row per person and idempotency key, so
the same handover sent twice gives one draft (STU-15-A5).

The private draft appears only after the landing page asked Data, as the
person, for exactly this analysis version (state ``checked``, STU-15-A4). The
draft is created with the reserved ``draft_id`` as the app id; its
``app.screens.json`` must bind exactly the metric versions the handover named,
so the binding is Data's, never edited on the way (STU-16-A3).

Every change writes one governance-trail event with the request's correlation
id; trail events carry identifiers and versions only, never the way back or
anything a person typed.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, AppOwner, DataHandover
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_core.handover import (
    CONTRACT_VERSION,
    ERROR_CODE,
    HandoverInvalidError,
    data_bindings,
    from_reference,
    handover_bindings,
    validate_handover,
)
from papaia_studio_core.observability import current_request_id
from papaia_studio_core.screens import SCREENS_FILE

__all__ = [
    "REFUSAL_CODE",
    "NewDraft",
    "banner",
    "draft",
    "get_own",
    "mark_checked",
    "mark_refused",
    "receive",
    "to_document",
]

#: Data refused the analysis version for the person (STU-15-A4).
REFUSAL_CODE: Final = "STUDIO-DATA-003"
_CODE: Final = re.compile(r"^[A-Z][A-Z0-9]{1,15}(-[A-Z0-9]{1,16}){1,3}$")
_MAX_SCREENS: Final = 512 * 1024


@dataclass(frozen=True, slots=True)
class NewDraft:
    """App metadata and files of the draft (the console's block template)."""

    slug: str
    name: str
    team: str
    description: str
    files: dict[str, bytes]


def to_document(row: DataHandover, *, created: bool | None = None) -> dict[str, Any]:
    """The internal document the gateway reads (the object included)."""
    doc: dict[str, Any] = {
        "id": str(row.id),
        "sub": row.sub,
        "state": row.state,
        "draft_id": str(row.draft_id),
        "object": row.object,
        "refusal_code": row.refusal_code,
    }
    if created is not None:
        doc["created"] = created
    return doc


def _analysis(obj: dict[str, Any]) -> str:
    return f"{obj['analysis']['id']}@{int(obj['analysis']['version'])}"


async def _event(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    row: DataHandover,
    event: TrailEventType,
    **extra: Any,
) -> None:
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=event,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"data_handover_id": str(row.id)},
        data={
            "analysis": _analysis(row.object),
            "contract_version": CONTRACT_VERSION,
            "correlation_id": current_request_id(),
            **extra,
        },
    )


def _valid(obj: Any) -> dict[str, Any]:
    try:
        return validate_handover(obj)
    except HandoverInvalidError as exc:
        raise ProblemError(
            422,
            ERROR_CODE,
            "The handover object is not a valid papaia.data-handover/1.",
            extra={"error": "invalid_input", "reason": exc.reason, "pointer": exc.pointer},
        ) from exc


async def receive(
    ctx: AppContext, session: AsyncSession, actor: Actor, obj: Any
) -> tuple[DataHandover, bool]:
    """Store a handover once per person and key; ``(row, created)``."""
    valid = _valid(obj)
    key = uuid.UUID(str(valid["idempotency_key"]))
    found = await _by_key(session, actor, key)
    if found is not None:
        return found, False
    row = DataHandover(
        tenant_id=actor.tenant,
        sub=actor.sub,
        idempotency_key=key,
        contract_version=CONTRACT_VERSION,
        object=valid,
        state="received",
        draft_id=uuid.uuid4(),
        updated_at=ctx.clock(),
    )
    session.add(row)
    # A concurrent first send of the same key loses on the unique constraint;
    # the nested transaction keeps the request's transaction usable.
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        found = await _by_key(session, actor, key)
        if found is None:
            raise
        return found, False
    await _event(ctx, session, actor, row, TrailEventType.DATA_HANDOVER_RECEIVED)
    return row, True


async def _by_key(session: AsyncSession, actor: Actor, key: uuid.UUID) -> DataHandover | None:
    return (
        await session.execute(
            select(DataHandover).where(
                DataHandover.tenant_id == actor.tenant,
                DataHandover.sub == actor.sub,
                DataHandover.idempotency_key == key,
            )
        )
    ).scalar_one_or_none()


async def get_own(
    session: AsyncSession, actor: Actor, handover_id: uuid.UUID, *, for_update: bool = False
) -> DataHandover:
    """The person's own handover; 404 for every other (same answer as unknown)."""
    query = select(DataHandover).where(
        DataHandover.tenant_id == actor.tenant,
        DataHandover.id == handover_id,
        DataHandover.sub == actor.sub,
    )
    if for_update:
        query = query.with_for_update()
    row = (await session.execute(query)).scalar_one_or_none()
    if row is None:
        raise not_found("data_handover")
    return row


async def mark_checked(
    ctx: AppContext, session: AsyncSession, actor: Actor, handover_id: uuid.UUID
) -> DataHandover:
    """Data confirmed the analysis version for the person."""
    row = await get_own(session, actor, handover_id, for_update=True)
    if row.state in {"received", "refused"}:
        row.state, row.refusal_code, row.updated_at = "checked", None, ctx.clock()
        await _event(ctx, session, actor, row, TrailEventType.DATA_HANDOVER_CHECKED)
    return row


async def mark_refused(
    ctx: AppContext, session: AsyncSession, actor: Actor, handover_id: uuid.UUID, code: str
) -> DataHandover:
    """Data refused the analysis version for the person; no draft is made."""
    if not _CODE.fullmatch(code):
        raise unprocessable("invalid_code", "The refusal code is not well formed.")
    row = await get_own(session, actor, handover_id, for_update=True)
    if row.state == "drafted":
        # The draft exists already; a later refusal does not take it away.
        return row
    if row.state != "refused" or row.refusal_code != code:
        row.state, row.refusal_code, row.updated_at = "refused", code, ctx.clock()
        await _event(ctx, session, actor, row, TrailEventType.DATA_HANDOVER_REFUSED, code=code)
    return row


def _screens_of(files: dict[str, bytes]) -> dict[str, Any]:
    content = files.get(SCREENS_FILE)
    if content is None or len(content) > _MAX_SCREENS:
        raise unprocessable("handover_bindings_changed", "The draft needs its app.screens.json.")
    try:
        screens = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise unprocessable("handover_bindings_changed", "app.screens.json is not JSON.") from exc
    if not isinstance(screens, dict):
        raise unprocessable("handover_bindings_changed", "app.screens.json is not an object.")
    return screens


async def draft(
    ctx: AppContext, session: AsyncSession, actor: Actor, handover_id: uuid.UUID, new: NewDraft
) -> tuple[App, bool]:
    """The private draft of a checked handover, created once; ``(app, created)``."""
    row = await get_own(session, actor, handover_id, for_update=True)
    if row.state == "drafted":
        app = (
            await session.execute(
                select(App).where(App.tenant_id == actor.tenant, App.id == row.draft_id)
            )
        ).scalar_one_or_none()
        if app is None:
            raise not_found("app")
        return app, False
    if row.state != "checked":
        raise conflict("handover_not_checked", "Data has not confirmed this analysis yet.")
    if data_bindings(_screens_of(new.files)) != handover_bindings(row.object):
        raise unprocessable(
            "handover_bindings_changed",
            "The draft must bind exactly the metric versions of the handover.",
        )
    app = await app_service.create_app(
        ctx,
        session,
        actor,
        app_service.NewApp(
            slug=new.slug,
            name=new.name,
            team=new.team,
            description=new.description,
            files=new.files,
            via="ui",
            app_id=row.draft_id,
        ),
    )
    row.state, row.updated_at = "drafted", ctx.clock()
    await _event(ctx, session, actor, row, TrailEventType.DATA_HANDOVER_DRAFTED, app_id=str(app.id))
    return app, True


async def banner(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> dict[str, Any]:
    """Where an owner's draft came from (STU-16-A2/A3); 404 for anyone else or no handover."""
    owned = (
        await session.execute(
            select(AppOwner.app_id).where(
                AppOwner.tenant_id == actor.tenant,
                AppOwner.app_id == app_id,
                AppOwner.sub == actor.sub,
            )
        )
    ).first()
    if owned is None:
        raise not_found("app")
    row = (
        await session.execute(
            select(DataHandover).where(
                DataHandover.tenant_id == actor.tenant,
                DataHandover.draft_id == app_id,
                DataHandover.state == "drafted",
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("data_handover")
    obj = row.object
    return {
        "title": obj["title"],
        "dataset": obj["dataset"],
        "analysis": obj["analysis"],
        "metrics": len(obj["metrics"]),
        "return_url": obj["return_url"],
        "from": from_reference(obj["analysis"]),
        "bindings": [
            {"source": f"m{index}", "metric": binding["metric"]}
            for index, binding in enumerate(handover_bindings(obj), start=1)
        ],
    }
