"""Setup path for the first administrator (``/admin/setup``, STU-31-A3 after Ä-56).

Three steps: connect sources, who may build, who reviews. The last step shows
the platform setting "Freigaben: Vier-Augen-Prinzip an|aus" (E-18), read from
the platform catalogue like every approval does, and whether a second person
with the reviewer role is missing while it is on. The page names the missing
person instead of answering "not allowed". Nothing here changes a setting:
the operator switches four eyes in the core, never in Studio.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select

from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.models import Connector, PrincipalRecord
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import four_eyes

__all__ = ["router"]

router = APIRouter(prefix="/admin", tags=["admin"])

#: The approver role the console calls "Studio-Prüfer" (``studio-reviewer`` in the IdP).
REVIEWER_ROLE = Role.TEAM_REVIEWER


class FourEyesOut(BaseModel):
    """The platform four-eyes setting in effect and where it comes from."""

    value: Literal["on", "off"]
    #: ``kritis``: forced on by the security profile; ``catalog``: the platform
    #: setting; ``unavailable``: no readable platform catalogue, so on.
    source: Literal["kritis", "catalog", "standalone", "unavailable"]


class SetupOut(BaseModel):
    """State of the three setup steps."""

    #: Step 1: active connections apps may use.
    active_connections: int
    #: Step 3: the platform setting, the number of active people with the
    #: reviewer role, and whether a second one is needed but missing.
    four_eyes: FourEyesOut
    reviewers: int
    second_reviewer_missing: bool


@router.get("/setup", response_model=SetupOut)
async def get_setup(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> SetupOut:
    """Setup state for platform administrators."""
    actor.require_role(Role.PLATFORM_ADMIN)
    setting = four_eyes.current(ctx.settings)
    roles = (
        await session.execute(
            select(PrincipalRecord.roles).where(
                PrincipalRecord.tenant_id == actor.tenant, PrincipalRecord.active.is_(True)
            )
        )
    ).scalars()
    reviewers = sum(1 for held in roles if REVIEWER_ROLE.value in (held or []))
    connections = (
        await session.execute(
            select(func.count())
            .select_from(Connector)
            .where(Connector.tenant_id == actor.tenant, Connector.state == "active")
        )
    ).scalar_one()
    return SetupOut(
        active_connections=int(connections),
        four_eyes=FourEyesOut(value=setting.value, source=setting.source),
        reviewers=reviewers,
        # Two people: one builds, the other reviews; with four eyes off one suffices.
        second_reviewer_missing=setting.required and reviewers < 2,  # noqa: PLR2004
    )
