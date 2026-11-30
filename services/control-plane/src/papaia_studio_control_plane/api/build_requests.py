"""``POST /internal/v1/build-requests``: "Baurecht anfragen" for the asserted person (RE-77).

The gateway accepts the request from papaia Data's interface (or the console)
with the person's identity and calls this route with the person's assertion.
The answer is ``202`` in every accepted case: ``requested`` (a task waits for
the administrators, once per person and day) or ``not_needed`` (the person can
build already). The body is empty; any field is refused.

``GET /api/v1/build-requests/manager`` tells administrators (the only people
who see build-request tasks) where roles are assigned: the Manager's role page,
or ``null`` when it is not configured. The task item itself stays the shared
format ``papaia.task-item/1`` and only names the Manager in ``open_in``.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel

from papaia_studio_control_plane.api.internal import requesting_actor
from papaia_studio_control_plane.api.schemas import Input
from papaia_studio_control_plane.auth import TENANT_PATTERN
from papaia_studio_control_plane.context import (
    ActorDep,
    ContextDep,
    SessionDep,
    internal_caller,
)
from papaia_studio_control_plane.errors import unprocessable
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import build_rights

__all__ = ["internal_router", "router"]

router = APIRouter(prefix="/build-requests", tags=["build-requests"])

internal_router = APIRouter(
    prefix="/internal/v1/build-requests",
    tags=["internal"],
    dependencies=[Depends(internal_caller)],
    include_in_schema=False,
)


class BuildRequestIn(Input):
    """No fields: who asks is the asserted person, nothing else is taken."""


class BuildRequestOut(BaseModel):
    """What happened to the request."""

    state: Literal["requested", "not_needed"]


@internal_router.post("", status_code=status.HTTP_202_ACCEPTED)
async def request_build_right(
    body: BuildRequestIn,
    request: Request,
    tenant: Annotated[str, Query(pattern=TENANT_PATTERN)],
    ctx: ContextDep,
    session: SessionDep,
) -> BuildRequestOut:
    """File the person's build request (idempotent per person and day)."""
    del body
    actor = await requesting_actor(request, ctx, session, tenant)
    return BuildRequestOut(state=await build_rights.request_build_right(ctx, session, actor))


class ManagerRolesOut(BaseModel):
    """Where build requests are acted on: the Manager's role page (``https:``) or ``None``."""

    roles_url: str | None


@router.get("/manager", summary="Manager role page for build requests")
async def manager_roles(request: Request, ctx: ContextDep, actor: ActorDep) -> ManagerRolesOut:
    """The configured Manager role page; administrators only, no parameters."""
    actor.require_role(Role.PLATFORM_ADMIN)
    if request.query_params:
        raise unprocessable("query_not_allowed", "This route takes no query parameters.")
    return ManagerRolesOut(roles_url=ctx.settings.manager_roles_url)
