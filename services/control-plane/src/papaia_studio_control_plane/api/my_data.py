"""'My data': what the platform holds about the caller (S10, GDPR Art. 15 and 17).

Employees see their profile, qualifications, the apps they own and *counts*
of rows that mention them in app stores, and can request a copy, a correction or
erasure without a ticket. A request becomes an ordinary subject request with
``origin = self``; the privacy coordinators' existing four-eyes flow completes
it; a correction (Art. 16) is closed by one coordinator and starts no search.
The caller sees only their own requests and never other people's data.

Third review round (RT-09): rows in apps the caller cannot open are counted
under a neutral entry (``other_apps``) without the app's slug or table name,
which would otherwise reveal what other teams run ("kuendigungen-2027 /
candidates"); the privacy coordinators answer for those. The store scan (one
query per table of every app) is remembered per person for
``_SCAN_TTL_SECONDS``, and a second open self-request of the same kind returns
the open one instead of scanning again and notifying every coordinator.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter, OrderedDict
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict, Field, computed_field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.answer_by import answer_by
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.errors import conflict, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    LegacyTool,
    PrincipalRecord,
    QualificationEvidence,
    SubjectRequest,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import flow_requests, personal_apps, subjects
from papaia_studio_control_plane.services import works_council_digest as wc_digest
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_control_plane.services.runner import visible_apps

__all__ = [
    "MAX_NOTE",
    "MAX_OPEN_CORRECTIONS",
    "RequestKind",
    "open_self_request",
    "router",
    "store_row_counts",
]
from papaia_studio_core.qualification import EvidenceSource

router = APIRouter(prefix="/me/data", tags=["people"])
RequestKind = Literal["access", "erasure", "rectification"]
#: Longest note of a request (``#/$defs/erasure_request`` of the personal area's contract).
MAX_NOTE = 2000
#: Corrections one person may have open at the same time: each one notifies every
#: coordinator, so more would bury the requests of others.
MAX_OPEN_CORRECTIONS = 10
#: What the platform deliberately does not keep about a person.
NOT_HELD = ["access_log_identity", "content", "keystrokes", "screen_time"]
#: How long one person's store scan is reused for "My data" (RT-09).
_SCAN_TTL_SECONDS = 600
_SCAN_CACHE_SIZE = 4096
#: Self-requests that are still with the privacy coordinators.
_OPEN_STATUSES = ("searched", "erasure_pending")

_scan_cache: OrderedDict[tuple[str, str], tuple[datetime, list[dict[str, Any]]]] = OrderedDict()


async def _own_identifiers(session: AsyncSession, actor: Actor) -> list[str]:
    """What names the caller in an app: their subject, and a user name that is a mail address.

    Not a display name and no short user name: another person can have the same.
    """
    user_name = await session.scalar(
        select(PrincipalRecord.user_name).where(
            PrincipalRecord.tenant_id == actor.tenant, PrincipalRecord.sub == actor.sub
        )
    )
    return [actor.sub, *([user_name] if user_name and "@" in user_name else [])]


async def _scan(session: AsyncSession, actor: Actor, now: datetime) -> list[dict[str, Any]]:
    """The caller's store matches, reused for ``_SCAN_TTL_SECONDS`` (bounded, per replica)."""
    key = (actor.tenant, actor.sub)
    cached = _scan_cache.get(key)
    if cached is not None and cached[0] > now:
        _scan_cache.move_to_end(key)
        return cached[1]
    identifiers = await _own_identifiers(session, actor)
    found = await subjects.scan_stores(session, actor.tenant, identifiers, [actor.sub])
    _scan_cache[key] = (now + timedelta(seconds=_SCAN_TTL_SECONDS), found)
    _scan_cache.move_to_end(key)
    while len(_scan_cache) > _SCAN_CACHE_SIZE:
        _scan_cache.popitem(last=False)
    return found


class MyRequestOut(BaseModel):
    """A self-service request and its status."""

    id: uuid.UUID
    kind: RequestKind
    status: str
    created_at: datetime
    #: The coordinators' reason, in their words; ``None`` while the request is open,
    #: without a reason and for requests answered before it was kept (ADR-0100).
    answer: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def due_at(self) -> datetime:
        """Until when the person has an answer: one calendar month."""
        return answer_by(self.created_at)


class MyDigestOut(BaseModel):
    """The caller's works-council mail digest subscription (M8, ADR-0056)."""

    address_hint: str | None
    enabled: bool
    cadence: Literal["weekly", "daily"]
    immediate: bool
    locale: Literal["de", "en"] | None
    idp_locale: str | None
    last_sent_at: datetime | None
    created_at: datetime
    #: Composed mails still waiting for delivery (they hold the address and text).
    pending_mails: int
    #: Periods already served; these rows keep no address or text.
    served_periods: int


class MyDataOut(BaseModel):
    """Everything the platform holds about the caller (counts for app data)."""

    profile: dict[str, object]
    qualifications: list[dict[str, object]]
    apps_owned: list[dict[str, str]]
    legacy_tools_owned: int
    store_rows: list[dict[str, object]]
    requests: list[MyRequestOut]
    not_held: list[str]
    #: Works-council mail digest; ``None`` when the caller has no subscription.
    works_council_digest: MyDigestOut | None = None
    #: Number of starred apps and of "recently used" entries (ADR-0063).
    favourite_apps: int = 0
    recent_apps: int = 0
    #: Workflows the caller started from apps in the last 90 days, and own requests
    #: to enable one (ADR-0092). The list is part of the export of the personal area.
    started_workflows: int = 0
    workflow_requests: int = 0


class MyRequestIn(BaseModel):
    """Ask for a copy, for a correction or for erasure."""

    model_config = ConfigDict(extra="forbid")

    kind: RequestKind
    note: Annotated[str, Field(max_length=MAX_NOTE)] = ""


async def _requests(session: SessionDep, actor: Actor) -> list[MyRequestOut]:
    rows = (
        await session.execute(
            select(SubjectRequest)
            .where(
                SubjectRequest.tenant_id == actor.tenant,
                SubjectRequest.origin == "self",
                SubjectRequest.subject_sub == actor.sub,
            )
            .order_by(SubjectRequest.created_at.desc())
        )
    ).scalars()
    return [
        MyRequestOut.model_validate(
            {
                "id": r.id,
                "kind": r.kind,
                "status": r.status,
                "created_at": r.created_at,
                "answer": r.answer,
            }
        )
        for r in rows
    ]


async def store_row_counts(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> list[dict[str, object]]:
    """Rows in app stores that name the caller or that they created, as counts.

    Per app and table where the caller can open the app.

    Rows in apps the caller cannot open are one neutral entry (``other_apps``)
    without slug or table (RT-09).
    """
    found = await _scan(session, actor, ctx.clock())
    openable = {v.app.slug for v in await visible_apps(session, actor)}
    counts: Counter[tuple[str, str]] = Counter()
    elsewhere = 0
    for item in found:
        if str(item["app"]) in openable:
            counts[(str(item["app"]), str(item["table"]))] += len(item["row_keys"])
        else:
            elsewhere += len(item["row_keys"])
    store_rows: list[dict[str, object]] = [
        {"app_name": app, "table_label": table, "rows": rows, "other_apps": False}
        for (app, table), rows in sorted(counts.items())
    ]
    if elsewhere:
        # Neither the slug nor the table of an app the caller cannot open.
        store_rows.append(
            {"app_name": "", "table_label": "", "rows": elsewhere, "other_apps": True}
        )
    return store_rows


@router.get("", response_model=MyDataOut)
async def my_data(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> MyDataOut:
    """The caller's data (only their own; app data as counts)."""
    record = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == actor.tenant, PrincipalRecord.sub == actor.sub
            )
        )
    ).scalar_one_or_none()
    evidence = (
        await session.execute(
            select(QualificationEvidence)
            .where(
                QualificationEvidence.tenant_id == actor.tenant,
                QualificationEvidence.sub == actor.sub,
            )
            .order_by(QualificationEvidence.achieved_at)
        )
    ).scalars()
    owned = (
        await session.execute(
            select(App.name, AppOwner.role)
            .join(AppOwner, AppOwner.app_id == App.id)
            .where(AppOwner.tenant_id == actor.tenant, AppOwner.sub == actor.sub)
            .order_by(App.name)
        )
    ).all()
    legacy = (
        await session.execute(
            select(func.count())
            .select_from(LegacyTool)
            .where(
                LegacyTool.tenant_id == actor.tenant,
                (LegacyTool.accountable_sub == actor.sub) | (LegacyTool.deputy_sub == actor.sub),
            )
        )
    ).scalar_one()
    favourite_count, recent_count = await personal_apps.counts(session, actor)
    store_rows = await store_row_counts(ctx, session, actor)
    qualifications: list[dict[str, object]] = [
        {
            "level": e.level,
            "source": e.source,
            "achieved_at": e.achieved_at,
            "valid_until": e.valid_until,
        }
        for e in evidence
    ]
    if record is not None and record.qualification is not None:
        # What the identity provider named at the last sign-in; kept for the calls of
        # other modules, whose tokens name no level (ADR-0091).
        qualifications.append(
            {
                "level": record.qualification,
                "source": EvidenceSource.IDP_CLAIM.value,
                "achieved_at": record.last_seen_at,
                "valid_until": None,
            }
        )
    return MyDataOut(
        profile={
            "display_name": record.display_name if record else actor.claims.display_name,
            "department": record.department if record else actor.claims.department,
            "groups_count": len(actor.principal.groups),
            "roles": sorted(actor.principal.roles),
        },
        qualifications=qualifications,
        apps_owned=[{"name": name, "role": role} for name, role in owned],
        legacy_tools_owned=int(legacy),
        store_rows=store_rows,
        requests=await _requests(session, actor),
        not_held=NOT_HELD,
        works_council_digest=_digest_out(await wc_digest.my_data_record(ctx, session, actor)),
        favourite_apps=favourite_count,
        recent_apps=recent_count,
        started_workflows=len(await flow_requests.runs_of(session, actor.tenant, actor.sub)),
        workflow_requests=len(
            await flow_requests.enable_requests_of(session, actor.tenant, actor.sub)
        ),
    )


def _digest_out(record: wc_digest.DigestRecord | None) -> MyDigestOut | None:
    if record is None:
        return None
    return MyDigestOut(
        address_hint=record.address_hint,
        enabled=record.enabled,
        cadence=record.cadence,
        immediate=record.immediate,
        locale=record.locale,
        idp_locale=record.idp_locale,
        last_sent_at=record.last_sent_at,
        created_at=record.created_at,
        pending_mails=record.pending_mails,
        served_periods=record.served_periods,
    )


@router.get("/requests", response_model=list[MyRequestOut])
async def my_requests(session: SessionDep, actor: ActorDep) -> list[MyRequestOut]:
    """The caller's own requests."""
    return await _requests(session, actor)


@router.post("/requests", response_model=MyRequestOut, status_code=status.HTTP_201_CREATED)
async def create_request(
    body: MyRequestIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> MyRequestOut:
    """Request a copy, a correction or erasure from the privacy coordinators.

    A copy and erasure need two of them, a correction one. A correction needs
    a note: it says what is wrong. While a request of the same kind is still
    open, that one is returned (``200``): no second scan, no second
    notification of every coordinator.
    """
    if body.kind == subjects.RECTIFICATION and not body.note.strip():
        raise unprocessable("note_required", "Describe what is wrong and how it should read.")
    request, created = await open_self_request(ctx, session, actor, body.kind, body.note)
    if not created:
        response.status_code = status.HTTP_200_OK
    return MyRequestOut(
        id=request.id, kind=body.kind, status=request.status, created_at=request.created_at
    )


async def open_self_request(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    kind: RequestKind,
    note: str,
) -> tuple[SubjectRequest, bool]:
    """The caller's open request of ``kind``, or a new one (``True``) for the coordinators.

    While a request of the same kind is still open it is returned: no second
    scan, no second notification of every coordinator. Two corrections are
    the same only when they say the same: each may be about another entry.
    A correction is stored without identifiers or matches and starts no scan.
    One person has at most :data:`MAX_OPEN_CORRECTIONS` of them open (409
    ``corrections_open_limit``).
    """
    rectification = kind == subjects.RECTIFICATION
    same = (
        (
            SubjectRequest.status == subjects.RECTIFICATION_OPEN,
            SubjectRequest.note.is_not_distinct_from(note or None),
        )
        if rectification
        else (SubjectRequest.status.in_(_OPEN_STATUSES),)
    )
    open_request = (
        await session.execute(
            select(SubjectRequest)
            .where(
                SubjectRequest.tenant_id == actor.tenant,
                SubjectRequest.origin == "self",
                SubjectRequest.subject_sub == actor.sub,
                SubjectRequest.kind == kind,
                *same,
            )
            .order_by(SubjectRequest.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if open_request is not None:
        return open_request, False
    if rectification:
        waiting = await session.execute(
            select(func.count())
            .select_from(SubjectRequest)
            .where(
                SubjectRequest.tenant_id == actor.tenant,
                SubjectRequest.origin == "self",
                SubjectRequest.subject_sub == actor.sub,
                SubjectRequest.status == subjects.RECTIFICATION_OPEN,
            )
        )
        if waiting.scalar_one() >= MAX_OPEN_CORRECTIONS:
            raise conflict("corrections_open_limit", "Wait for an answer to the open corrections.")
    identifiers: list[str] = []
    results: list[dict[str, Any]] = []
    own_lists: list[dict[str, Any]] = []
    if not rectification:
        identifiers = await _own_identifiers(session, actor)
        _scan_cache.pop((actor.tenant, actor.sub), None)
        results = await subjects.scan_stores(session, actor.tenant, identifiers, [actor.sub])
        # The person is signed in: their subject is known and need not be looked up.
        own_lists = await subjects.scan_lists(session, actor.tenant, [actor.sub])
    nonce, ciphertext = ctx.data_sealer.seal(
        json.dumps(identifiers).encode("utf-8"), tenant=actor.tenant, purpose=subjects.PURPOSE
    )
    now = ctx.clock()
    erasure = kind == "erasure"
    request = SubjectRequest(
        tenant_id=actor.tenant,
        reference=f"self-{uuid.uuid4().hex[:12]}",
        kind=kind,
        status=(
            subjects.RECTIFICATION_OPEN
            if rectification
            else "erasure_pending"
            if erasure
            else "searched"
        ),
        # The person asks; a coordinator (another person) approves.
        erasure_requested_by=actor.sub if erasure else None,
        erasure_requested_at=now if erasure else None,
        nonce=nonce,
        identifiers_ciphertext=ciphertext,
        results=results,
        own_lists=own_lists,
        matched_accounts=None if rectification else 1,
        created_by=actor.sub,
        origin="self",
        subject_sub=actor.sub,
        note=note or None,
        created_at=now,
    )
    session.add(request)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_SELF_REQUESTED,
        actor_sub=actor.sub,
        now=now,
        subject={"request_id": str(request.id)},
        data={
            "kind": kind,
            "matches": sum(len(r["row_keys"]) for r in results),
            "list_entries": sum(len(entry["ids"]) for entry in own_lists),
        },
    )
    await notify_role(
        session,
        actor.tenant,
        Role.PRIVACY_COORDINATOR,
        "subject.self_request",
        data={"request_id": str(request.id)},
    )
    return request, True
