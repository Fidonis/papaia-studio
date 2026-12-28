"""``/internal/v1/studio-notices``: the gateway delivers review and share notices (ADR-0080).

Built like the notice mail routes (ADR-0056): only the gateway's credential
opens them. A claim leases notices for five minutes (``SKIP LOCKED``); the
result names counts per channel and the people held back by quiet hours,
never a group's members.

=====================================================  ===============================
``POST /studio-notices:claim``                         ``{items: [notice]}``
``POST /studio-notices/{notice_id}:result``            ``{recorded: bool}``
=====================================================  ===============================
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from papaia_studio_control_plane.context import ContextDep, SessionDep, internal_caller
from papaia_studio_control_plane.services import studio_notices as notices

__all__ = ["internal_router"]

internal_router = APIRouter(
    prefix="/internal/v1", tags=["internal"], dependencies=[Depends(internal_caller)]
)

#: Most people one report may count per channel (above any group bound).
_MAX_COUNT = 10_000
Sub = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9._@:|-]+$")]


class NoticeClaimIn(BaseModel):
    """How many notices the caller can deliver now, and which."""

    model_config = ConfigDict(extra="forbid")

    limit: Annotated[int, Field(ge=1, le=50)] = 20
    #: Only notices of the review this person just decided.
    requested_by: Sub | None = None
    #: Only notices at least this old (the background run).
    min_age_seconds: Annotated[int, Field(ge=0, le=3600)] | None = None


class StudioNoticeOut(BaseModel):
    """One notice: what the texts need and the recipients, never a member list."""

    id: uuid.UUID
    kind: Literal["review_result", "app_shared"]
    app_id: uuid.UUID
    version: int
    title: str
    actor_name: str | None
    decision: Literal["approved", "rejected"] | None
    shared_with: str | None
    #: The whole organisation was added; the gateway words it in its language.
    shared_with_organisation: bool = False
    #: Approved, but another version runs by now: an owner puts it live.
    waits_for_owner: bool = False
    #: Path in the Studio console (``studio:app`` or ``studio:app_run``).
    link: str
    persons: list[str]
    groups: list[str]
    organisation: bool
    #: Owners of the app: never notified about their own app.
    skip: list[str]


class NoticeClaimOut(BaseModel):
    """Notices leased to the caller."""

    items: list[StudioNoticeOut]


Count = Annotated[int, Field(ge=0, le=_MAX_COUNT)]


class NoticeResultIn(BaseModel):
    """Outcome of one notice: counts per channel, and named people held back."""

    model_config = ConfigDict(extra="forbid")

    mail: Count = 0
    chat_window: Count = 0
    failed: Count = 0
    #: People who keep only the task entry (group members in quiet hours).
    task_only: Count = 0
    #: Groups over 50 people or the whole organisation: task entries only.
    task_only_groups: Count = 0
    deferred: Annotated[list[Sub], Field(max_length=50)] = Field(default_factory=list)
    not_before: AwareDatetime | None = None


class NoticeResultOut(BaseModel):
    """``recorded`` is false for an unknown or already settled notice."""

    recorded: bool


@internal_router.post("/studio-notices:claim", response_model=NoticeClaimOut)
async def claim(body: NoticeClaimIn, ctx: ContextDep, session: SessionDep) -> NoticeClaimOut:
    """Lease up to ``limit`` notices for delivery."""
    rows = await notices.claim(
        ctx,
        session,
        ctx.clock(),
        body.limit,
        requested_by=body.requested_by,
        min_age=timedelta(seconds=body.min_age_seconds)
        if body.min_age_seconds is not None
        else None,
    )
    return NoticeClaimOut(
        items=[
            StudioNoticeOut(id=r.id, kind=r.kind, app_id=r.app_id, **r.payload)  # type: ignore[arg-type]
            for r in rows
        ]
    )


@internal_router.post("/studio-notices/{notice_id}:result", response_model=NoticeResultOut)
async def result(
    notice_id: uuid.UUID, body: NoticeResultIn, ctx: ContextDep, session: SessionDep
) -> NoticeResultOut:
    """Record the outcome as one trail event; hold back people in quiet hours."""
    not_before: datetime | None = body.not_before
    recorded = await notices.record_result(
        ctx,
        session,
        notice_id,
        notices.Outcome(
            mail=body.mail,
            chat_window=body.chat_window,
            failed=body.failed,
            task_only=body.task_only,
            task_only_groups=body.task_only_groups,
            deferred=tuple(body.deferred),
            not_before=not_before,
        ),
        ctx.clock(),
    )
    return NoticeResultOut(recorded=recorded)
