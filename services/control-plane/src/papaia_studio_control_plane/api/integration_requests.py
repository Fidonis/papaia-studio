"""``POST /api/v1/integration-requests``: "Freischaltung anfragen" (STU-31-A8, S-26).

The builder offers the action while no connection is enabled for apps. The
body is empty and any field is refused: who asks is the signed-in person,
nothing else is taken. The answer is ``202`` with ``requested`` whether the
request was filed now or earlier today; a person without build right gets
``403 STUDIO-BUILD-001`` and nothing is stored.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel

from papaia_studio_control_plane.api.schemas import Input
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.services import integration_requests

__all__ = ["router"]

router = APIRouter(prefix="/integration-requests", tags=["integration-requests"])


class IntegrationRequestIn(Input):
    """No fields."""


class IntegrationRequestOut(BaseModel):
    """The request waits for the administration."""

    state: Literal["requested"]


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ask the administration to enable a connection for apps",
)
async def request_integration(
    body: IntegrationRequestIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> IntegrationRequestOut:
    """File the person's request (idempotent per person and day)."""
    del body
    await integration_requests.request_integration(ctx, session, actor)
    return IntegrationRequestOut(state="requested")
