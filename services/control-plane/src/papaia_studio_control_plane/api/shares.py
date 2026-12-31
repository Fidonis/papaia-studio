"""Sharing of an app by its owners (spec S-13, STU-11).

``GET  /apps/{app_id}/shares``                    who the app is shared with
``GET  /apps/{app_id}/share-options``             recipients and texts of the dialog
``POST /apps/{app_id}/shares``                    share (widening waits for review)
``POST /apps/{app_id}/shares/{share_id}:revoke``  end a share at once
``GET  /apps/{app_id}/audience-estimate``        how many people a choice reaches

Only the app's owners (accountable person and deputy) reach these routes;
anybody else gets ``404`` as for an app they cannot see. The control plane
checks every request itself; the console only shows what it may offer.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field

from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.services import audience_estimate, free_shares
from papaia_studio_control_plane.services import shares as service

__all__ = ["router"]

router = APIRouter(prefix="/apps", tags=["apps"])

#: Group ids of ``platform/groups.json`` and IdP subjects (``Sub``): printable ASCII.
_PRINCIPAL = r"^[\x21-\x7e]{1,255}$"


class ShareIn(BaseModel):
    """A share request: recipients and the role (``viewer`` for now)."""

    model_config = ConfigDict(extra="forbid")

    audience_kind: service.AudienceKind
    principal: Annotated[str, Field(pattern=_PRINCIPAL)] | None = None
    role: Literal["viewer"] = "viewer"


class ShareLabel(BaseModel):
    """Display name in both interface languages."""

    de: str
    en: str


class ShareOut(BaseModel):
    """One share of an app."""

    id: uuid.UUID
    audience_kind: str
    principal: str | None
    label: ShareLabel | None
    role: str
    state: Literal["pending_review", "active", "revoked"]
    created_at: datetime
    revoked_at: datetime | None


class ShareReachOut(BaseModel):
    """Who may open the app through the audience of its live version."""

    audience_kind: str
    principal: str | None
    label: ShareLabel | None


class SharesOut(BaseModel):
    """The app's shares; ``owner_active`` is false once the accountable owner left (PLT-68)."""

    owner_active: bool
    shares: list[ShareOut]
    #: True once a share took effect: from then on this list alone says who may open the
    #: app, and the audience chosen when submitting changes nothing.
    list_decides: bool
    #: The recipients while the list does not decide yet.
    from_release: list[ShareReachOut]
    #: Who will open the app once the version waiting for review is approved (empty without one).
    after_review: list[ShareReachOut] = []


class ShareGroupOut(BaseModel):
    """A directory group offered for sharing."""

    id: str
    #: What sign-ins carry in ``groups`` and a table right therefore names.
    path: str
    label: ShareLabel
    mine: bool


class ShareSubjectOut(BaseModel):
    """Who a table grant is for: the owners, everyone who may open the app, or a group."""

    owner: bool
    #: Everyone who may open the app (ADR-0093).
    audience: bool = False
    label: str | None


class ShareTableOut(BaseModel):
    """One line of the dialog per app table (S-13 no. 4)."""

    table: str
    readers: list[ShareSubjectOut]
    writers: list[ShareSubjectOut]


class ShareOptionsOut(BaseModel):
    """What the share dialog offers and the inputs of its fixed texts."""

    directory: Literal["ok", "absent", "invalid"]
    audiences: list[str]
    groups: list[ShareGroupOut]
    list_limit: int
    connections: list[str]
    tables: list[ShareTableOut]


@router.get("/{app_id}/shares", response_model=SharesOut)
async def list_shares(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SharesOut:
    """Who the app is shared with, newest last; revoked shares stay as history."""
    return SharesOut.model_validate(await service.list_shares(ctx, session, actor, app_id))


@router.get("/{app_id}/share-options", response_model=ShareOptionsOut)
async def share_options(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ShareOptionsOut:
    """Groups of the directory without technical ones (own groups first) and the text inputs."""
    return ShareOptionsOut.model_validate(await service.share_options(ctx, session, actor, app_id))


@router.post("/{app_id}/shares", response_model=ShareOut, status_code=status.HTTP_201_CREATED)
async def create_share(
    app_id: uuid.UUID, body: ShareIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ShareOut:
    """Share the app. ``only_me`` restricts at once; everything else waits for review.

    Where the approval rules ask nobody to approve a version of this kind, the
    share takes effect at once too (state ``active``).
    """
    data = service.ShareInput(
        audience_kind=body.audience_kind, principal=body.principal, role=body.role
    )
    share = await service.create_share(ctx, session, actor, app_id, data)
    if share["state"] == "pending_review" and await free_shares.activate(
        ctx, session, actor, app_id
    ):
        share = {**share, "state": "active"}
    return ShareOut.model_validate(share)


@router.post("/{app_id}/shares/{share_id}:revoke", response_model=ShareOut)
async def revoke_share(
    app_id: uuid.UUID,
    share_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ShareOut:
    """End a share at once; the app and its data stay (S-13 no. 5)."""
    return ShareOut.model_validate(
        await service.revoke_share(ctx, session, actor, app_id, share_id)
    )


class AudienceEstimateOut(BaseModel):
    """How many people an audience reaches, and their names where the caller may see them.

    ``names_state``: ``shown`` (the list, at most 50), ``not_requested``,
    ``not_allowed`` (only members of the group and platform roles that list
    accounts see names) or ``too_many`` (the whole organisation is never listed).
    """

    count: int
    names: list[str]
    names_state: Literal["shown", "not_requested", "not_allowed", "too_many"]


@router.get("/{app_id}/audience-estimate", response_model=AudienceEstimateOut)
async def audience_estimate_of(  # noqa: PLR0913 - path, query and dependencies
    app_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    kind: audience_estimate.EstimateKind,
    principal: Annotated[str | None, Query(pattern=_PRINCIPAL)] = None,
    names: bool = False,
) -> AudienceEstimateOut:
    """About how many people ``kind`` reaches (principal cache, like the review's audience size)."""
    app = await service.owned_app(session, actor, app_id)
    result = await audience_estimate.estimate(
        ctx, session, actor, app, kind, principal, with_names=names
    )
    return AudienceEstimateOut(
        count=result.count, names=list(result.names), names_state=result.names_state
    )
