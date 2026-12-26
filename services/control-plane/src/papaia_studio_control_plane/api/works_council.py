"""Works-council feed routes (M8, ADR-0040).

Readers (``works_council``, ``works_council_reader``) see the feed; only the
``works_council`` role objects, withdraws or records an agreement (all three
need a fresh sign-in, enforced through the shared step-up table).
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.models import (
    App,
    Connector,
    DataView,
    Release,
    Review,
    ReviewDecision,
    WcFeedItem,
    WcObjection,
)
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import works_council_digest as digest
from papaia_studio_control_plane.services import works_council_flow as flow
from papaia_studio_control_plane.services.works_council import ENDED_RELEASE, waits_for_nobody
from papaia_studio_core.risk import ApproverRole

__all__ = ["router"]

router = APIRouter(prefix="/works-council", tags=["compliance"])
FeedStatus = Literal["open", "objected", "awaiting_decision", "deemed_consented", "agreed"]
FeedMode = Literal["hold_until_deadline", "live_during_period"]


class WcObjectionOut(BaseModel):
    """One objection. The objecting person is not named (spec: no individual data)."""

    id: uuid.UUID
    reason: str
    raised_at: datetime
    withdrawn_at: datetime | None
    #: ``True`` for the caller's own objection, the only one they can withdraw
    #: alone (RT-16). The other members stay unnamed.
    is_own: bool = False


class WcSourceOut(BaseModel):
    """A data source of the app in words a works council can judge (UI-08).

    ``name`` is the technical name from the summary; ``purpose`` is the data
    view's stated purpose, ``None`` for connectors and for entries that no
    longer exist. No addresses, no SQL, no personal data.
    """

    name: str
    kind: Literal["view", "connector", "unknown"]
    purpose: str | None = None
    aggregating: bool | None = None
    k_min: int | None = None


class WcFeedItemOut(BaseModel):
    """A feed item as the works council sees it."""

    id: uuid.UUID
    app: dict[str, str | None]
    release_number: int
    category: Literal["allowed", "case_by_case"]
    purpose_category: str
    #: The stated purpose of processing from the manifest, else the app's
    #: description (UI-08).
    purpose: str = ""
    summary: dict[str, Any]
    #: Source names resolved to their kind and stated purpose (UI-08).
    sources: list[WcSourceOut] = []
    #: ``hold_until_deadline`` or ``live_during_period`` as published (UI-16);
    #: ``None`` for items published before the mode was recorded.
    feed_mode: FeedMode | None = None
    status: FeedStatus
    objection_deadline: datetime | None
    days_left: int | None
    published_at: datetime
    decided_at: datetime | None
    agreement_ref: str | None
    carried_from: uuid.UUID | None = None
    can_object: bool
    #: Status of the version (``rejected``, ``returned`` and ``withdrawn`` never go live).
    release_status: str
    #: The open review of the version that still needs the works council's own approval.
    #: Neither silence nor an agreement replaces it.
    review_waiting: uuid.UUID | None = None
    objections: list[WcObjectionOut] | None = None


class ObjectIn(BaseModel):
    """Reason for an objection."""

    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, Field(min_length=10, max_length=4000)]


class WithdrawIn(BaseModel):
    """Optional note on a withdrawal.

    Without ``resolution_ref`` only the caller's own objection is withdrawn.
    With it, every standing objection is withdrawn as a decision of the
    works-council body, and the reference is recorded in the trail (RT-16).
    """

    model_config = ConfigDict(extra="forbid")

    note: Annotated[str, Field(max_length=1000)] = ""
    resolution_ref: Annotated[str | None, Field(min_length=3, max_length=200)] = None


class AgreementIn(BaseModel):
    """Reference of the works agreement that settles the item."""

    model_config = ConfigDict(extra="forbid")

    agreement_ref: Annotated[str, Field(min_length=3, max_length=200)]
    note: Annotated[str, Field(max_length=1000)] = ""


class WcDigestOut(BaseModel):
    """The caller's mail digest settings (M8, ADR-0056).

    ``available`` is false while the operator has not switched the digest on.
    The address itself is never returned, only a hint to recognise it;
    ``address_known`` is false until a works-council request carried an
    IdP-verified address, ``address_refused`` when that address lies outside
    the organisation's mail domains.
    """

    available: bool
    address_known: bool
    address_hint: str | None
    address_refused: bool
    enabled: bool
    cadence: Literal["weekly", "daily"]
    immediate: bool
    locale: Literal["de", "en"] | None
    effective_locale: Literal["de", "en"]
    last_sent_at: datetime | None


class WcDigestIn(BaseModel):
    """New digest settings of the caller."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    cadence: Literal["weekly", "daily"] = "weekly"
    #: Mail at once about new presentations with an objection period.
    immediate: bool = True
    #: ``None``: the language of the identity provider, else the tenant's default.
    locale: Literal["de", "en"] | None = None


def _readers(actor: Actor) -> None:
    actor.require_role(Role.WORKS_COUNCIL, Role.WORKS_COUNCIL_READER)


async def _sources(session: SessionDep, tenant: str, names: list[str]) -> list[WcSourceOut]:
    """Resolve the summary's source names to views or connectors of the tenant."""
    if not names:
        return []
    views = {
        v.name: v
        for v in (
            await session.execute(
                select(DataView).where(DataView.tenant_id == tenant, DataView.name.in_(names))
            )
        ).scalars()
    }
    connectors = set(
        (
            await session.execute(
                select(Connector.name).where(
                    Connector.tenant_id == tenant, Connector.name.in_(names)
                )
            )
        ).scalars()
    )
    out: list[WcSourceOut] = []
    for name in names:
        view = views.get(name)
        if view is not None:
            out.append(
                WcSourceOut(
                    name=name,
                    kind="view",
                    purpose=view.purpose or None,
                    aggregating=view.aggregating,
                    k_min=view.k_min,
                )
            )
        elif name in connectors:
            out.append(WcSourceOut(name=name, kind="connector"))
        else:
            out.append(WcSourceOut(name=name, kind="unknown"))
    return out


async def _review_waiting(session: SessionDep, item: WcFeedItem) -> uuid.UUID | None:
    """The version's open review that lacks the approval of the works council."""
    role = ApproverRole.WORKS_COUNCIL.value
    review: uuid.UUID | None = await session.scalar(
        select(Review.id)
        .where(
            Review.tenant_id == item.tenant_id,
            Review.release_id == item.release_id,
            Review.status == "open",
            Review.required_roles.contains([role]),
            ~select(ReviewDecision.id)
            .where(
                ReviewDecision.review_id == Review.id,
                ReviewDecision.role == role,
                ReviewDecision.round == Review.round,
            )
            .exists(),
        )
        .limit(1)
    )
    return review


async def _out(
    ctx: ContextDep,
    session: SessionDep,
    actor: Actor,
    item: WcFeedItem,
    *,
    detail: bool = False,
) -> WcFeedItemOut:
    app = (await session.execute(select(App).where(App.id == item.app_id))).scalar_one()
    number = (
        await session.execute(select(Release.number).where(Release.id == item.release_id))
    ).scalar_one()
    release_status = (
        await session.execute(select(Release.status).where(Release.id == item.release_id))
    ).scalar_one()
    now = ctx.clock()
    deadline = item.objection_deadline
    open_now = (
        item.status in {"open", "objected"}
        and deadline is not None
        and now <= deadline
        and release_status not in ENDED_RELEASE
    )
    objections = None
    if detail:
        rows = (
            await session.execute(
                select(WcObjection)
                .where(WcObjection.item_id == item.id)
                .order_by(WcObjection.raised_at)
            )
        ).scalars()
        objections = [
            WcObjectionOut(
                id=o.id,
                reason=o.reason,
                raised_at=o.raised_at,
                withdrawn_at=o.withdrawn_at,
                is_own=o.raised_by == actor.sub,
            )
            for o in rows
        ]
    raw = item.summary or {}
    mode = raw.get("feed_mode")
    names = [str(n) for n in raw.get("sources") or []]
    return WcFeedItemOut(
        id=item.id,
        app={"id": str(app.id), "slug": app.slug, "name": app.name, "team": app.team},
        release_number=number,
        category=item.category,  # type: ignore[arg-type]
        purpose_category=item.purpose_category,
        purpose=str(raw.get("purpose") or app.description or ""),
        summary={k: v for k, v in raw.items() if k not in {"feed_mode", "purpose"}},
        sources=await _sources(session, actor.tenant, names),
        feed_mode=mode if mode in {"hold_until_deadline", "live_during_period"} else None,
        status=item.status,  # type: ignore[arg-type]
        objection_deadline=deadline,
        days_left=max(0, (deadline - now).days) if open_now and deadline else None,
        published_at=item.published_at,
        decided_at=item.decided_at,
        agreement_ref=item.agreement_ref,
        carried_from=item.carried_from,
        can_object=open_now and actor.has_role(Role.WORKS_COUNCIL),
        release_status=release_status,
        review_waiting=await _review_waiting(session, item),
        objections=objections,
    )


@router.get("/feed", response_model=Page[WcFeedItemOut])
async def feed(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    status: Annotated[FeedStatus | None, Query()] = None,
) -> Page[WcFeedItemOut]:
    """Feed items, oldest first, optionally by status."""
    _readers(actor)
    await digest.capture_contact(ctx, session, actor)
    query = select(WcFeedItem).where(WcFeedItem.tenant_id == actor.tenant)
    if status is not None:
        query = query.where(WcFeedItem.status == status)
        if status in {"open", "awaiting_decision"}:
            # A version that was rejected, returned or withdrawn asks for nothing any more.
            query = query.where(~waits_for_nobody())
    # Keyed by publication time; ``created_at`` is a read-only alias on the model.
    rows, token = await paginate(  # type: ignore[type-var]
        session, query, WcFeedItem.published_at, WcFeedItem.id, page
    )
    return Page(items=[await _out(ctx, session, actor, r) for r in rows], next_page_token=token)


@router.get("/feed/{item_id}", response_model=WcFeedItemOut)
async def feed_item(
    item_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> WcFeedItemOut:
    """One item with its objections."""
    _readers(actor)
    item = await flow.get_item(session, actor.tenant, item_id)
    return await _out(ctx, session, actor, item, detail=True)


@router.post("/feed/{item_id}:object", response_model=WcFeedItemOut)
async def object_item(
    item_id: uuid.UUID, body: ObjectIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> WcFeedItemOut:
    """Raise an objection before the deadline."""
    item = await flow.object_to(ctx, session, actor, item_id, body.reason)
    return await _out(ctx, session, actor, item, detail=True)


@router.post("/feed/{item_id}:withdraw-objection", response_model=WcFeedItemOut)
async def withdraw(
    item_id: uuid.UUID, body: WithdrawIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> WcFeedItemOut:
    """Withdraw the caller's objection, or all of them with a resolution reference."""
    item = await flow.withdraw_objection(
        ctx, session, actor, item_id, body.note, body.resolution_ref
    )
    return await _out(ctx, session, actor, item, detail=True)


@router.post("/feed/{item_id}:record-agreement", response_model=WcFeedItemOut)
async def record_agreement(
    item_id: uuid.UUID, body: AgreementIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> WcFeedItemOut:
    """Record the works agreement that settles the item."""
    item = await flow.record_agreement(ctx, session, actor, item_id, body.agreement_ref, body.note)
    return await _out(ctx, session, actor, item, detail=True)


@router.get("/digest", response_model=WcDigestOut)
async def digest_settings(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> WcDigestOut:
    """The caller's mail digest settings."""
    _readers(actor)
    await digest.capture_contact(ctx, session, actor)
    return WcDigestOut.model_validate(asdict(await digest.load_settings(ctx, session, actor)))


@router.put("/digest", response_model=WcDigestOut)
async def change_digest(
    body: WcDigestIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> WcDigestOut:
    """Switch the digest on or off, choose cadence, announcements and language."""
    _readers(actor)
    await digest.capture_contact(ctx, session, actor)
    result = await digest.update_settings(
        ctx,
        session,
        actor,
        enabled=body.enabled,
        cadence=body.cadence,
        immediate=body.immediate,
        locale=body.locale,
    )
    return WcDigestOut.model_validate(asdict(result))
