"""``/api/v1/me``: the caller's favourite and recently used apps and own problem reports (ADR-0063).

Only ever the caller's own lists; see
:mod:`papaia_studio_control_plane.services.personal_apps` for the privacy
rules (no other person's lists, no usage log, no existence oracle).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.services import personal_apps, runner
from papaia_studio_control_plane.services.runner import VisibleApp

__all__ = ["router"]

router = APIRouter(prefix="/me", tags=["people"])


class PersonalAppOut(BaseModel):
    """An app in one of the caller's lists (just enough for a link)."""

    id: uuid.UUID
    slug: str
    name: str
    team: str


class PersonalAppsOut(BaseModel):
    """The caller's favourites and recently used apps, newest first."""

    favourites: list[PersonalAppOut]
    recent: list[PersonalAppOut]


def _out(item: VisibleApp) -> PersonalAppOut:
    return PersonalAppOut(
        id=item.app.id, slug=item.app.slug, name=item.app.name, team=item.app.team
    )


@router.get("/apps", response_model=PersonalAppsOut, summary="My favourite and recent apps")
async def my_apps_lists(session: SessionDep, actor: ActorDep) -> PersonalAppsOut:
    """Favourites and recently used apps of the caller, only apps they can open now."""
    found = await personal_apps.lists(session, actor)
    return PersonalAppsOut(
        favourites=[_out(item) for item in found.favourites],
        recent=[_out(item) for item in found.recent],
    )


@router.put(
    "/favourites/{app_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Star an app",
)
async def add_favourite(app_id: uuid.UUID, session: SessionDep, actor: ActorDep) -> Response:
    """Add an app the caller may open to their favourites (404 for any other app)."""
    await personal_apps.add_favourite(session, actor, app_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/favourites/{app_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Remove a star",
)
async def remove_favourite(app_id: uuid.UUID, session: SessionDep, actor: ActorDep) -> Response:
    """Remove an app from the caller's favourites (idempotent)."""
    await personal_apps.remove_favourite(session, actor, app_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/recent-apps",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Forget my recently used apps",
)
async def clear_recent(session: SessionDep, actor: ActorDep) -> Response:
    """Empty the caller's "recently used" list."""
    await personal_apps.clear_recent(session, actor)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class MyProblemReportOut(BaseModel):
    """One of the caller's own problem reports: what happened to it, not what it said."""

    id: uuid.UUID
    #: ``None`` when the caller can no longer open the app.
    app_name: str | None
    category: str
    status: Literal["open", "resolved"]
    support_code: str
    created_at: datetime
    resolved_at: datetime | None


@router.get(
    "/problem-reports", response_model=list[MyProblemReportOut], summary="My problem reports"
)
async def my_problem_reports(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[MyProblemReportOut]:
    """The caller's own problem reports, newest first (at most 50)."""
    return [
        MyProblemReportOut(
            id=row.id,
            app_name=name,
            category=row.category,
            status="resolved" if row.status == "resolved" else "open",
            support_code=row.support_code,
            created_at=row.created_at,
            resolved_at=row.resolved_at,
        )
        for row, name in await runner.my_problem_reports(ctx, session, actor)
    ]
