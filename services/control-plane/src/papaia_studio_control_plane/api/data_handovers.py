"""Handovers from papaia Data (S-15): internal routes for the gateway, the draft for the console.

Internal (``/internal/v1``, gateway credential plus the person's assertion):

=============================================  =================================================
``POST /handovers?tenant=``                    store a validated handover once per person and key
``GET  /handovers/{id}?tenant=``               the person's own handover (404 for anyone else)
``POST /handovers/{id}:checked?tenant=``       Data confirmed the analysis version for the person
``POST /handovers/{id}:refused?tenant=``       Data refused it; ``{"code": "STUDIO-DATA-003"}``
=============================================  =================================================

Public (``/api/v1``, through the gateway's session proxy):

=============================================  =================================================
``POST /handovers/{id}:draft``                 the private draft with the reserved id, once
``GET  /apps/{app_id}/handover``               banner of an owner's draft: where it came from
=============================================  =================================================
"""

from __future__ import annotations

import base64
import binascii
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, Field

from papaia_studio_control_plane.api.internal import requesting_actor
from papaia_studio_control_plane.api.schemas import AppOut, FileIn, Input, Name
from papaia_studio_control_plane.auth import TENANT_PATTERN
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep, internal_caller
from papaia_studio_control_plane.errors import unprocessable
from papaia_studio_control_plane.services import build_rights
from papaia_studio_control_plane.services import data_handovers as service
from papaia_studio_core.manifest import SLUG_PATTERN

__all__ = ["internal_router", "router"]

internal_router = APIRouter(
    prefix="/internal/v1/handovers",
    tags=["internal"],
    dependencies=[Depends(internal_caller)],
    include_in_schema=False,
)
router = APIRouter(tags=["data-handovers"])

TenantQuery = Annotated[str, Query(pattern=TENANT_PATTERN)]
HandoverId = Annotated[uuid.UUID, Path()]


class HandoverIn(Input):
    """The handover object as Data sent it; validated against the pinned schema."""

    object: dict[str, Any]


class RefusalIn(Input):
    """Data's refusal, as Studio's stable code."""

    code: Annotated[str, Field(min_length=3, max_length=64)]


class DraftIn(Input):
    """App metadata and the files of the draft (block template, screens, manifest)."""

    slug: Annotated[str, Field(pattern=SLUG_PATTERN)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    team: Name
    description: Annotated[str, Field(max_length=2000)] = ""
    files: list[FileIn] = Field(min_length=1, max_length=500)


class VersionRef(BaseModel):
    """An identifier with its version in papaia Data."""

    id: str
    version: int


class BindingOut(BaseModel):
    """One data source of the draft and the metric version it is bound to."""

    source: str
    metric: VersionRef


class HandoverBannerOut(BaseModel):
    """Where a draft came from: analysis, dataset and metrics in Data, and the way back."""

    title: str
    dataset: VersionRef
    analysis: VersionRef
    metrics: int
    return_url: str
    from_: str = Field(alias="from", serialization_alias="from")
    bindings: list[BindingOut]


def _files(items: list[FileIn]) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for item in items:
        if item.content_base64 is None:
            raise unprocessable("invalid_file", "A new draft has no deletions.")
        try:
            files[item.path] = base64.b64decode(item.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise unprocessable("invalid_base64", "File content must be base64.") from exc
    return files


# -- internal -------------------------------------------------------------------------------


@internal_router.post("")
async def receive_handover(
    body: HandoverIn,
    request: Request,
    response: Response,
    tenant: TenantQuery,
    ctx: ContextDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Store the handover for the asserted person; ``201`` once, ``200`` with the same row after."""
    actor = await requesting_actor(request, ctx, session, tenant)
    # Before the object is even read: a person without build right leaves nothing (RE-77).
    await build_rights.require_build_right(ctx, session, actor)
    row, created = await service.receive(ctx, session, actor, body.object)
    await build_rights.close_open(ctx, session, actor)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return service.to_document(row, created=created)


@internal_router.get("/{handover_id}")
async def read_handover(
    handover_id: HandoverId,
    request: Request,
    tenant: TenantQuery,
    ctx: ContextDep,
    session: SessionDep,
) -> dict[str, Any]:
    """The asserted person's own handover."""
    actor = await requesting_actor(request, ctx, session, tenant)
    # The landing page called directly by a person without build right (S-29 (11a)).
    await build_rights.require_build_right(ctx, session, actor)
    return service.to_document(await service.get_own(session, actor, handover_id))


@internal_router.post("/{handover_id}:checked")
async def handover_checked(
    handover_id: HandoverId,
    request: Request,
    tenant: TenantQuery,
    ctx: ContextDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Data confirmed the analysis version for the person."""
    actor = await requesting_actor(request, ctx, session, tenant)
    await build_rights.require_build_right(ctx, session, actor)
    return service.to_document(await service.mark_checked(ctx, session, actor, handover_id))


@internal_router.post("/{handover_id}:refused")
async def handover_refused(
    handover_id: HandoverId,
    body: RefusalIn,
    request: Request,
    tenant: TenantQuery,
    ctx: ContextDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Data refused the analysis version for the person; no draft follows."""
    actor = await requesting_actor(request, ctx, session, tenant)
    row = await service.mark_refused(ctx, session, actor, handover_id, body.code)
    return service.to_document(row)


# -- public -------------------------------------------------------------------------------


@router.post(
    "/handovers/{handover_id}:draft",
    response_model=AppOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create the private draft of a checked Data handover (once)",
)
async def create_handover_draft(
    handover_id: HandoverId,
    body: DraftIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> AppOut:
    """The private draft with the reserved id; ``200`` with the same app when it exists."""
    app, created = await service.draft(
        ctx,
        session,
        actor,
        handover_id,
        service.NewDraft(
            slug=body.slug,
            name=body.name,
            team=body.team,
            description=body.description,
            files=_files(body.files),
        ),
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return AppOut.model_validate(app)


@router.get(
    "/apps/{app_id}/handover",
    response_model=HandoverBannerOut,
    response_model_by_alias=True,
    summary="Where an owner's draft came from (Data analysis, dataset, bindings)",
)
async def handover_banner(
    app_id: Annotated[uuid.UUID, Path()], session: SessionDep, actor: ActorDep
) -> HandoverBannerOut:
    """Banner of a draft made from a Data handover; 404 for non-owners or other apps."""
    return HandoverBannerOut.model_validate(await service.banner(session, actor, app_id))
