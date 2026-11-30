"""``/api/v1/apps/{app_id}/co-authors``: invite, list and remove co-authors (S-14 Nr. 2).

Owners invite and remove; owners, compliance readers and inventory
administrators read the list. Everyone else gets 404, as for an app they
cannot see. A co-author gains no access; see
:mod:`papaia_studio_control_plane.services.co_authors`.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Response, status
from pydantic import BaseModel, ConfigDict, Field

from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import conflict, not_found
from papaia_studio_control_plane.models import App
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import co_authors
from papaia_studio_control_plane.services.apps import AppState
from papaia_studio_control_plane.services.common import get_app, owner_subs

__all__ = ["router"]

router = APIRouter(prefix="/apps/{app_id}/co-authors", tags=["apps"])

#: An account id as the identity provider issues it: printable ASCII, no blanks.
SUB_PATTERN = r"^[\x21-\x7e]{1,255}$"
Sub = Annotated[str, Field(pattern=SUB_PATTERN)]


class CoAuthorIn(BaseModel):
    """The person to invite (account id from the people search)."""

    model_config = ConfigDict(extra="forbid")

    sub: Sub


class CoAuthorOut(BaseModel):
    """A co-author of the app."""

    sub: str
    display_name: str | None


async def _owned(session: SessionDep, actor: ActorDep, app_id: uuid.UUID) -> App:
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    if actor.sub not in (await owner_subs(session, app)).values():
        raise not_found("app")
    if app.state in AppState.CHANGE_BLOCKED:
        raise conflict("app_not_changeable", "The app is frozen, archived or stopped.")
    return app


@router.get("", response_model=list[CoAuthorOut])
async def list_co_authors(
    app_id: uuid.UUID, session: SessionDep, actor: ActorDep
) -> list[CoAuthorOut]:
    """Co-authors of the app (owners, compliance readers, inventory administrators)."""
    app = await get_app(session, actor.tenant, app_id)
    owners = await owner_subs(session, app)
    if actor.sub not in owners.values() and not actor.has_role(
        *COMPLIANCE_READERS, Role.INVENTORY_ADMIN
    ):
        raise not_found("app")
    return [
        CoAuthorOut(sub=sub, display_name=name)
        for sub, name in await co_authors.listing(session, app)
    ]


@router.post("", response_model=CoAuthorOut, status_code=status.HTTP_201_CREATED)
async def invite_co_author(
    app_id: uuid.UUID, body: CoAuthorIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> CoAuthorOut:
    """Invite a co-author ("Mitautor einladen"); later commits name them.

    ``422 co_author_unknown``: no active person has the account id;
    ``422 co_author_is_owner``: owners are authors already;
    ``409 co_author_exists``; ``422 co_authors_limit`` (20 per app).
    """
    app = await _owned(session, actor, app_id)
    name = await co_authors.add(ctx, session, actor, app, body.sub)
    return CoAuthorOut(sub=body.sub, display_name=name)


@router.delete("/{sub}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def remove_co_author(
    app_id: uuid.UUID,
    sub: Annotated[str, Path(pattern=SUB_PATTERN)],
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> Response:
    """Remove a co-author; commits made before keep naming them."""
    app = await _owned(session, actor, app_id)
    await co_authors.remove(ctx, session, actor, app, sub)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
