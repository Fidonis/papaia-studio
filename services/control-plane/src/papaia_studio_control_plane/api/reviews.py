"""``/api/v1/reviews``: queue, claim, approve, reject, delegate and diff."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.api.schemas import (
    ApprovalEntryOut,
    ReviewApproveIn,
    ReviewChangesIn,
    ReviewDecisionOut,
    ReviewDelegateIn,
    ReviewOut,
    ReviewReassignIn,
    ReviewRejectIn,
    ReviewRoleIn,
)
from papaia_studio_control_plane.api.schemas_console import (
    CapabilityChangeOut,
    CheckFindingOut,
    FileDiffOut,
    NotPersonalOut,
    ReviewCodeDiffOut,
    ReviewDataSheetOut,
    ReviewDiffOut,
    ReviewGrantOut,
    ReviewModelOut,
    ReviewPreviewOut,
    ReviewTableOut,
)
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found
from papaia_studio_control_plane.models import (
    App,
    LlmModel,
    PrincipalRecord,
    Release,
    Review,
    ReviewDecision,
)
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import builder
from papaia_studio_control_plane.services import reviews as service
from papaia_studio_control_plane.services.approval_rules import entries_of, entries_out
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.qualifications import status_for
from papaia_studio_core.diff import memory_models
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_core.scopes import ScopeKind, scopes_from_manifest

router = APIRouter(prefix="/reviews", tags=["reviews"])


#: ReviewOut fields that come straight from the review row.
_ROW_FIELDS = (
    "id",
    "app_id",
    "release_id",
    "kind",
    "tier",
    "required_roles",
    "status",
    "claimed_by",
    "due_at",
    "closed_at",
    "created_at",
)


def _manifest_facts(manifest: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """Purpose and reach as the release's manifest states them (``None`` when absent)."""
    manifest = manifest or {}
    metadata = manifest.get("metadata")
    spec = manifest.get("spec")
    purpose = metadata.get("purpose") if isinstance(metadata, dict) else None
    visibility = spec.get("visibility") if isinstance(spec, dict) else None
    reach = visibility.get("reach") if isinstance(visibility, dict) else None
    return (
        purpose if isinstance(purpose, str) and purpose else None,
        reach if isinstance(reach, str) and reach else None,
    )


async def _names(session: AsyncSession, tenant: str, subs: set[str]) -> dict[str, str]:
    """Display names of ``subs``; people without one are left out (no subject ids)."""
    if not subs:
        return {}
    rows = await session.execute(
        select(PrincipalRecord.sub, PrincipalRecord.display_name).where(
            PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub.in_(subs)
        )
    )
    return {sub: name for sub, name in rows.all() if name}


async def _outs(
    ctx: AppContext, session: AsyncSession, actor: Actor, reviews: list[Review]
) -> list[ReviewOut]:
    """Reviews with app, release summary and decisions, loaded in a few queries per page.

    The queue must say which app and version a review is about, who asked for
    it and what data it touches, so that equal app names can be told apart
    (ADR-0065). People are shown by display name only, never by subject id.
    """
    if not reviews:
        return []
    apps = {
        app.id: app
        for app in (
            await session.execute(
                select(App).where(
                    App.tenant_id == actor.tenant, App.id.in_({r.app_id for r in reviews})
                )
            )
        )
        .scalars()
        .all()
    }
    releases = {
        release.id: release
        for release in (
            await session.execute(
                select(Release).where(
                    Release.tenant_id == actor.tenant,
                    Release.id.in_({r.release_id for r in reviews}),
                )
            )
        )
        .scalars()
        .all()
    }
    rows = (
        (
            await session.execute(
                select(ReviewDecision)
                .join(Review, Review.id == ReviewDecision.review_id)
                .where(
                    ReviewDecision.tenant_id == actor.tenant,
                    ReviewDecision.review_id.in_({r.id for r in reviews}),
                    # Approvals from before a reassignment do not count.
                    ReviewDecision.round == Review.round,
                )
                .order_by(ReviewDecision.created_at)
            )
        )
        .scalars()
        .all()
    )
    names = await _names(
        session,
        actor.tenant,
        {d.approver_sub for d in rows} | {r.requested_by for r in releases.values()},
    )
    decisions: dict[uuid.UUID, list[ReviewDecisionOut]] = {}
    for row in rows:
        decisions.setdefault(row.review_id, []).append(
            ReviewDecisionOut(
                role=row.role,
                decision=row.decision,
                created_at=row.created_at,
                decided_by_name=names.get(row.approver_sub),
                reason=row.reason,
                self_approval=row.self_approval,
            )
        )
    out: list[ReviewOut] = []
    for review in reviews:
        app = apps.get(review.app_id)
        release = releases.get(review.release_id)
        purpose, reach = _manifest_facts(release.manifest if release else None)
        my_roles = (
            await service.actionable_roles(ctx, session, actor, review, app, release)
            if app is not None and release is not None
            else []
        )
        out.append(
            ReviewOut(
                **{field: getattr(review, field) for field in _ROW_FIELDS},
                entries=[
                    ApprovalEntryOut.model_validate(e) for e in entries_out(entries_of(review))
                ],
                app_name=app.name if app else None,
                app_slug=app.slug if app else None,
                claimed_by_me=review.claimed_by == actor.sub,
                decisions=decisions.get(review.id, []),
                release_number=release.number if release else None,
                team=service.release_team(release, app) if app and release else None,
                data_class=release.data_class if release else None,
                requested_by_name=names.get(release.requested_by) if release else None,
                purpose=purpose,
                reach=reach,
                my_roles=my_roles,
                waits_for_owner=app is not None
                and release is not None
                and service.waits_for_owner(app, release, review),
            )
        )
    return out


async def _out(ctx: AppContext, session: AsyncSession, actor: Actor, review: Review) -> ReviewOut:
    return (await _outs(ctx, session, actor, [review]))[0]


@router.get("", response_model=Page[ReviewOut], summary="Review queue")
async def queue(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    status: str | None = Query("open", pattern=r"^(open|approved|rejected|returned)$"),
) -> Page[ReviewOut]:
    """Reviews the caller can act on (compliance readers: all reviews)."""
    preset = await active_preset(ctx, session, actor.tenant)
    level = status_for(actor, preset, ctx.clock()).level
    rows, token = await paginate(
        session,
        service.queue_query(
            actor, status, q4=level >= QualificationLevel.Q4, q2=level >= QualificationLevel.Q2
        ),
        Review.created_at,
        Review.id,
        page,
    )
    return Page[ReviewOut](
        items=await _outs(ctx, session, actor, list(rows)), next_page_token=token
    )


async def _visible(
    ctx: ContextDep, session: SessionDep, actor: ActorDep, review_id: uuid.UUID
) -> Review:
    review = await service.get_review(session, actor.tenant, review_id)
    # Administrators open a review to move it to other approvers; the code stays closed to them.
    if actor.has_role(*COMPLIANCE_READERS, Role.PLATFORM_ADMIN) or review.claimed_by == actor.sub:
        return review
    preset = await active_preset(ctx, session, actor.tenant)
    level = status_for(actor, preset, ctx.clock()).level
    query = service.queue_query(
        actor, None, q4=level >= QualificationLevel.Q4, q2=level >= QualificationLevel.Q2
    )
    visible = (await session.execute(query.where(Review.id == review_id))).first()
    if visible is None:
        raise not_found("review")
    return review


@router.get("/{review_id}", response_model=ReviewOut)
async def get_review(
    review_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ReviewOut:
    """One review."""
    return await _out(ctx, session, actor, await _visible(ctx, session, actor, review_id))


@router.get("/{review_id}/diff", response_model=ReviewDiffOut)
async def get_diff(
    review_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ReviewDiffOut:
    """Capability diff, risk triggers and check findings of the reviewed release."""
    review = await _visible(ctx, session, actor, review_id)
    release = await session.get(Release, review.release_id)
    if release is None:  # pragma: no cover - foreign key
        raise not_found("review")
    return ReviewDiffOut(
        review_id=review.id,
        release_id=release.id,
        previous_release_id=release.previous_release_id,
        tier=release.tier,
        risk=release.risk,
        changes=[CapabilityChangeOut.model_validate(c) for c in release.diff],
        blocked=bool(release.check_report.get("blocked")),
        counts=dict(release.check_report.get("counts") or {}),
        findings=[
            CheckFindingOut.model_validate(f) for f in release.check_report.get("findings") or []
        ],
        approved_scopes=[str(s) for s in release.approved_scopes],
        company_memory_models=sorted(memory_models(manifest_from_mapping(release.manifest))),
        models=await _models(session, actor.tenant, release),
        data_sheet=_data_sheet(release),
    )


def _data_sheet(release: Release) -> ReviewDataSheetOut:
    """The release's tables in words (usability review): what a reviewer reads before code."""
    manifest = manifest_from_mapping(release.manifest)
    tables = [
        ReviewTableOut(
            name=table.name,
            data_class=table.class_.value,
            columns=len(table.columns),
            personal_columns=[c.name for c in table.columns if c.personal],
            not_personal=[
                NotPersonalOut(column=column, reason=reason)
                for column, reason in table.not_personal_declarations
            ],
            grants=[
                ReviewGrantOut(
                    who=grant.who.kind.value,
                    group=grant.who.id,
                    label=grant.who.label,
                    operations=sorted(op.value for op in grant.operations),
                    rows=grant.rows.value,
                    assign=grant.assign,
                )
                for grant in table.effective_grants
            ],
        )
        for table in manifest.spec.store.tables
    ]
    return ReviewDataSheetOut(retention_days=manifest.metadata.retention_days, tables=tables)


_LOCATIONS = frozenset({"local", "eu", "third_country"})


async def _models(session: AsyncSession, tenant: str, release: Release) -> list[ReviewModelOut]:
    """The release's models, one row per alias, with location and host of each backend.

    ``llm:<alias>`` and ``llm:<alias>:data`` are one model: the row says whether
    data goes to it. Hosts only, never addresses with paths or key references.
    """
    with_data: dict[str, bool] = {}
    for scope in scopes_from_manifest(manifest_from_mapping(release.manifest)):
        if scope.kind is ScopeKind.LLM:
            with_data[scope.resource] = with_data.get(scope.resource, False) or scope.with_data
    if not with_data:
        return []
    rows = (
        await session.execute(
            select(LlmModel).where(LlmModel.tenant_id == tenant, LlmModel.alias.in_(with_data))
        )
    ).scalars()
    catalog = {m.alias: m for m in rows}
    out: list[ReviewModelOut] = []
    for alias in sorted(with_data):
        model = catalog.get(alias)
        backends = [b for b in (model.backends if model is not None else []) if isinstance(b, dict)]
        # One entry per backend in both lists, so the console can pair them by index.
        backends = [b for b in backends if b.get("location") in _LOCATIONS]
        locations = [str(b["location"]) for b in backends]
        hosts = [urlsplit(str(b.get("base_url", ""))).hostname or "" for b in backends]
        out.append(
            ReviewModelOut(
                alias=alias,
                with_data=with_data[alias],
                locations=locations,  # type: ignore[arg-type]
                hosts=hosts,
                max_class=None if model is None else model.max_class,
            )
        )
    return out


@router.get("/{review_id}/code-diff", response_model=ReviewCodeDiffOut)
async def get_code_diff(
    review_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ReviewCodeDiffOut:
    """All files that changed since the last version a reviewer approved.

    Without one, every file of the version. Changes that reached the live app
    without a review since then are part of it.
    """
    review = await _visible(ctx, session, actor, review_id)
    app = await session.get(App, review.app_id)
    release = await session.get(Release, review.release_id)
    if app is None or release is None:  # pragma: no cover - foreign keys
        raise not_found("review")
    # The queue lists more reviews than a person may decide; the code is for those who may.
    if not actor.has_role(*COMPLIANCE_READERS) and not (
        await service.may_read_release_under_review(ctx, session, actor, app, release)
    ):
        raise not_found("review")
    base = await service.last_approved_release(session, release)
    files = await builder.changed_files(
        ctx, app, release.commit_sha, base.commit_sha if base is not None else None
    )
    return ReviewCodeDiffOut(
        release_number=release.number,
        base_release_number=base.number if base is not None else None,
        files=[FileDiffOut.model_validate(f) for f in files],
    )


#: The screens of a block app (ADR-0088); a version without it runs its own code.
_SCREENS_FILE = "app.screens.json"
#: Larger screens are not sent to the review page; the builder caps them far below.
_SCREENS_MAX_BYTES = 1_000_000


@router.get("/{review_id}/preview", response_model=ReviewPreviewOut)
async def get_preview(
    review_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ReviewPreviewOut:
    """What the version looks like, for a preview on sample data before the decision.

    Same gate as the code: whoever may read the version under review. Only the
    declarative screens of a block app leave the bundle; the console renders
    them with its own runtime on generated sample rows, so no real data and no
    unreviewed code is involved.
    """
    review = await _visible(ctx, session, actor, review_id)
    app = await session.get(App, review.app_id)
    release = await session.get(Release, review.release_id)
    if app is None or release is None:  # pragma: no cover - foreign keys
        raise not_found("review")
    if not actor.has_role(*COMPLIANCE_READERS) and not (
        await service.may_read_release_under_review(ctx, session, actor, app, release)
    ):
        raise not_found("review")
    try:
        files = await asyncio.to_thread(ctx.bundles.read, release.tenant_id, release.digest)
    except (FileNotFoundError, OSError):
        return ReviewPreviewOut(kind="code")
    raw = files.get(_SCREENS_FILE)
    if raw is None or len(raw) > _SCREENS_MAX_BYTES:
        return ReviewPreviewOut(kind="code")
    try:
        screens = json.loads(raw)
    except (UnicodeDecodeError, ValueError):
        return ReviewPreviewOut(kind="code")
    if not isinstance(screens, dict):
        return ReviewPreviewOut(kind="code")
    return ReviewPreviewOut(kind="blocks", screens=screens)


@router.post("/{review_id}:claim", response_model=ReviewOut)
async def claim(
    review_id: uuid.UUID, body: ReviewRoleIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ReviewOut:
    """Claim a review."""
    review = await service.claim(ctx, session, actor, review_id, body.role)
    return await _out(ctx, session, actor, review)


@router.post("/{review_id}:approve", response_model=ReviewOut)
async def approve(
    review_id: uuid.UUID,
    body: ReviewApproveIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReviewOut:
    """Approve under one role (separation of duties enforced)."""
    review = await service.approve(ctx, session, actor, review_id, body.role, body.comment)
    return await _out(ctx, session, actor, review)


@router.post("/{review_id}:reject", response_model=ReviewOut)
async def reject(
    review_id: uuid.UUID,
    body: ReviewRejectIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReviewOut:
    """Reject with a reason."""
    review = await service.reject(ctx, session, actor, review_id, body.role, body.reason)
    return await _out(ctx, session, actor, review)


@router.post("/{review_id}:request-changes", response_model=ReviewOut)
async def request_changes(
    review_id: uuid.UUID,
    body: ReviewChangesIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReviewOut:
    """Send a review before release back to the author with a comment."""
    review = await service.request_changes(ctx, session, actor, review_id, body.role, body.comment)
    return await _out(ctx, session, actor, review)


@router.post("/{review_id}:reassign", response_model=ReviewOut)
async def reassign(
    review_id: uuid.UUID,
    body: ReviewReassignIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReviewOut:
    """Move an open review to the approvers of the rule in force (administrators, with a reason).

    Decides nothing: the review stays open and approvals given so far no longer
    count. ``409 approvers_unchanged`` when the rule names the same approvers.
    """
    review = await service.reassign(ctx, session, actor, review_id, body.reason)
    return await _out(ctx, session, actor, review)


@router.post("/{review_id}:delegate", response_model=ReviewOut)
async def delegate(
    review_id: uuid.UUID,
    body: ReviewDelegateIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReviewOut:
    """Delegate one role of this review to another person."""
    await service.delegate(ctx, session, actor, review_id, body.role, body.to)
    return await _out(
        ctx, session, actor, await service.get_review(session, actor.tenant, review_id)
    )


#: The review's data sheet and model rows, shared with the app's security sheet.
data_sheet_of = _data_sheet
release_models = _models
