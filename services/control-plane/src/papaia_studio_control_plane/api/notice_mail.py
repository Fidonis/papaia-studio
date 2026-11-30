"""``/internal/v1/notice-mail``: the gateway delivers composed notices (ADR-0056).

The control plane has no network path to a mail relay. It composes the
works-council digest into an outbox; a gateway replica claims a batch (each
mail leased for five minutes, ``SKIP LOCKED`` so replicas never share one),
submits it with its own SMTP transport and reports the outcome. Only the
gateway's credential opens these routes; the app-host's does not.

=====================================================  ===============================
``POST /notice-mail:claim``                            ``{items: [{id, to, subject, text}]}``
``POST /notice-mail/{mail_id}:result``                 ``{recorded: bool}``
=====================================================  ===============================
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from papaia_studio_control_plane.context import ContextDep, SessionDep, internal_caller
from papaia_studio_control_plane.services import works_council_digest as digest

__all__ = ["internal_router"]

internal_router = APIRouter(
    prefix="/internal/v1", tags=["internal"], dependencies=[Depends(internal_caller)]
)


class ClaimIn(BaseModel):
    """How many mails the caller can deliver now."""

    model_config = ConfigDict(extra="forbid")

    limit: Annotated[int, Field(ge=1, le=50)] = 20


class NoticeMailOut(BaseModel):
    """A plain-text notice for one recipient."""

    id: uuid.UUID
    to: str
    subject: str
    text: str


class ClaimOut(BaseModel):
    """Mails leased to the caller."""

    items: list[NoticeMailOut]


class ResultIn(BaseModel):
    """Outcome of one delivery attempt (no relay answer: it may name the address)."""

    model_config = ConfigDict(extra="forbid")

    delivered: bool


class ResultOut(BaseModel):
    """``recorded`` is false for an unknown or already settled mail."""

    recorded: bool


@internal_router.post("/notice-mail:claim", response_model=ClaimOut)
async def claim(body: ClaimIn, ctx: ContextDep, session: SessionDep) -> ClaimOut:
    """Lease up to ``limit`` mails for delivery."""
    mails = await digest.claim_mails(ctx, session, body.limit, ctx.clock())
    return ClaimOut(
        items=[NoticeMailOut(id=m.id, to=m.to, subject=m.subject, text=m.text) for m in mails]
    )


@internal_router.post("/notice-mail/{mail_id}:result", response_model=ResultOut)
async def result(
    mail_id: uuid.UUID, body: ResultIn, ctx: ContextDep, session: SessionDep
) -> ResultOut:
    """Record delivery (address and text are dropped) or a failed attempt."""
    recorded = await digest.record_result(
        ctx, session, mail_id, delivered=body.delivered, now=ctx.clock()
    )
    return ResultOut(recorded=recorded)
