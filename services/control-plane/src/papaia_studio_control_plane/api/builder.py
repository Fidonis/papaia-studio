"""``/api/v1/apps/{app_id}``: draft files, builder commits, previews, diffs and restore.

The console editor and builder use ``drafts/current`` (the ``main`` draft)
and ``files?path=``; the CLI uses explicit draft names, ``files/{path}``,
``bundle`` and ``drafts/{draft}/commits`` (ADR-0013). Both end in the same
commit function, so one history and one set of checks apply.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from papaia_studio_control_plane.api.schemas import ApprovalOut, CommitOut
from papaia_studio_control_plane.api.schemas_console import (
    BundleFileOut,
    CapabilityChangeOut,
    CheckFindingOut,
    CheckReportOut,
    CommitDiffOut,
    DataSheetOut,
    DraftBundleOut,
    DraftCommitIn,
    DraftDetailOut,
    DraftFileContentOut,
    DraftFileOut,
    DraftFilesOut,
    FileDiffOut,
    PreviewOut,
    PublishAuthorizationOut,
    PublishOwnersOut,
    PublishPreviewOut,
    RestoreIn,
    SaveFileIn,
    TeamChangeOut,
)
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found, unprocessable
from papaia_studio_control_plane.models import Commit, Release
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import builder, reviews
from papaia_studio_control_plane.services.common import get_app, owner_subs

router = APIRouter(prefix="/apps", tags=["builder"])


def _console_url(ctx: ContextDep, app_id: uuid.UUID, draft: str) -> str | None:
    base = ctx.settings.console_url
    return f"{base}/build/{app_id}?draft={draft}" if base else None


def _content(path: str, files: dict[str, bytes], commit: str, head: str) -> DraftFileContentOut:
    if path not in files:
        raise not_found("file")
    data = files[path]
    try:
        text: str | None = data.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    return DraftFileContentOut(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        size=len(data),
        content=text,
        content_b64=base64.b64encode(data).decode("ascii"),
        commit_id=commit,
        head_commit_id=head,
    )


@router.get(
    "/{app_id}/drafts/current", response_model=DraftDetailOut, summary="The builder's draft"
)
async def get_current_draft(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> DraftDetailOut:
    """The draft the console builder edits (``main``); a stable path clients can hard-code."""
    return await get_draft(app_id, builder.CURRENT_DRAFT, ctx, session, actor)


@router.get("/{app_id}/drafts/{draft}", response_model=DraftDetailOut, summary="One draft")
async def get_draft(
    app_id: uuid.UUID, draft: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> DraftDetailOut:
    """Draft with head commit and file list (``current`` is the ``main`` draft; owners only)."""
    state = await builder.draft_state(ctx, session, actor, app_id, draft)
    return DraftDetailOut(
        id=state.draft.name,
        app_id=state.app.id,
        app_name=state.app.name,
        app_slug=state.app.slug,
        commit_id=state.draft.head_sha,
        head_commit_id=state.draft.head_sha,
        updated_at=state.draft.updated_at,
        files=[DraftFileOut.model_validate(f) for f in builder.file_entries(state.files)],
        console_url=_console_url(ctx, state.app.id, state.draft.name),
    )


@router.get(
    "/{app_id}/drafts/{draft}/files",
    response_model=DraftFilesOut | DraftFileContentOut,
    summary="File list of a draft, or one file with ?path=",
)
async def draft_files(
    app_id: uuid.UUID,
    draft: str,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    path: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
) -> DraftFilesOut | DraftFileContentOut:
    """Without ``path`` the list (CLI); with ``path`` the file content (console editor)."""
    state = await builder.draft_state(ctx, session, actor, app_id, draft)
    head = state.draft.head_sha
    if path is not None:
        return _content(path, state.files, head, head)
    return DraftFilesOut(
        commit_id=head,
        files=[DraftFileOut.model_validate(f) for f in builder.file_entries(state.files)],
    )


@router.get(
    "/{app_id}/drafts/{draft}/files/{path:path}",
    response_model=DraftFileContentOut,
    summary="One file of a draft",
)
async def draft_file(
    app_id: uuid.UUID, draft: str, path: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> DraftFileContentOut:
    """One file at the draft head (CLI path form)."""
    state = await builder.draft_state(ctx, session, actor, app_id, draft)
    head = state.draft.head_sha
    return _content(path, state.files, head, head)


@router.put(
    "/{app_id}/drafts/{draft}/files",
    response_model=CommitOut,
    summary="Save one file (creates a commit)",
)
async def save_file(  # noqa: PLR0913 - path, query and body
    app_id: uuid.UUID,
    draft: str,
    body: SaveFileIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    path: Annotated[str, Query(min_length=1, max_length=512)],
) -> CommitOut:
    """Commit one file; ``base_commit_id`` must be the draft head (409 otherwise)."""
    if body.content is not None:
        content = body.content.encode("utf-8")
    else:
        try:
            content = base64.b64decode(body.content_b64 or "", validate=True)
        except (binascii.Error, ValueError) as exc:
            raise unprocessable("invalid_base64", "File content must be base64.") from exc
    sha = await builder.save_file(
        ctx, session, actor, app_id, draft, path, content, body.base_commit_id, body.note
    )
    return await _commit_out(session, actor, app_id, sha)


async def _commit_out(
    session: SessionDep, actor: ActorDep, app_id: uuid.UUID, sha: str
) -> CommitOut:
    row = (
        await session.execute(
            select(Commit).where(
                Commit.tenant_id == actor.tenant, Commit.app_id == app_id, Commit.sha == sha
            )
        )
    ).scalar_one()
    return CommitOut.model_validate(row)


@router.get("/{app_id}/drafts/{draft}/bundle", response_model=DraftBundleOut)
async def draft_bundle(
    app_id: uuid.UUID, draft: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> DraftBundleOut:
    """All files at the draft head (CLI ``pull``)."""
    state = await builder.draft_state(ctx, session, actor, app_id, draft)
    return DraftBundleOut(
        commit_id=state.draft.head_sha,
        files=[
            BundleFileOut(path=p, content_b64=base64.b64encode(c).decode("ascii"))
            for p, c in sorted(state.files.items())
        ],
    )


@router.post(
    "/{app_id}/drafts/{draft}/commits",
    response_model=CommitOut,
    status_code=status.HTTP_201_CREATED,
    summary="Commit changes to a draft (CLI and builder format)",
)
async def draft_commit(
    app_id: uuid.UUID,
    draft: str,
    body: DraftCommitIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> CommitOut:
    """Changes with per-file SHA-256; ``parent`` must be the head (409 otherwise)."""
    sha = await builder.cli_commit(
        ctx,
        session,
        actor,
        app_id,
        draft,
        body.parent,
        body.message,
        body.source,
        [builder.CliChange(c.path, c.op, c.content_b64, c.sha256) for c in body.changes],
    )
    return await _commit_out(session, actor, app_id, sha)


@router.post(
    "/{app_id}/drafts/{draft}/preview",
    response_model=PreviewOut,
    status_code=status.HTTP_201_CREATED,
    summary="Build the draft for the preview frame",
)
async def preview(
    app_id: uuid.UUID, draft: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> PreviewOut:
    """Preview build of the draft head (served by the gateway against demo data only)."""
    row = await builder.create_preview(ctx, session, actor, app_id, draft)
    entry = row.manifest.get("spec", {}).get("entry", "index.html")
    path = f"/a/{row.tenant_id}/{row.digest}/{entry}"
    base = ctx.settings.app_host_url
    return PreviewOut(
        release_id=f"preview-{row.id}",
        digest=row.digest,
        bundle_path=path,
        bundle_url=f"{base}{path}" if base else None,
        commit_id=row.commit_sha,
        expires_at=row.expires_at,
    )


@router.get(
    "/{app_id}/drafts/{draft}/publish-preview",
    response_model=PublishPreviewOut,
    summary="What publishing the draft head would do",
)
async def publish_preview(
    app_id: uuid.UUID, draft: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> PublishPreviewOut:
    """Checks, capability diff, risk tier, approvers and authorization; writes nothing."""
    result = await builder.publish_preview(ctx, session, actor, app_id, draft)
    report = result.check_report
    return PublishPreviewOut(
        commit_id=result.commit_id,
        approval=None if result.approval is None else ApprovalOut.model_validate(result.approval),
        capability_diff=[CapabilityChangeOut.model_validate(c) for c in result.capability_diff],
        tier=result.tier,  # type: ignore[arg-type]
        approvers=result.approvers,
        sla_working_days=result.sla_working_days,
        review_required=result.review_required,
        outcome=result.outcome,  # type: ignore[arg-type]
        data_sheet=DataSheetOut.model_validate(
            result.data_sheet
            or {
                "purpose": None,
                "retention_days": None,
                "data_classes": [],
                "personal_data": False,
                "reach": "private",
                "audience_size": 0,
                "llm_with_data": False,
                "export_formats": [],
                "egress_targets": [],
                "sources": [],
            }
        ),
        check_report=CheckReportOut(
            blocked=bool(report.get("blocked")),
            counts=dict(report.get("counts") or {}),
            findings=[CheckFindingOut.model_validate(f) for f in report.get("findings") or []],
        ),
        purpose_required=result.purpose_required,
        retention_required=result.retention_required,
        forbidden_purpose=result.forbidden_purpose,
        works_council=result.works_council,
        authorization=PublishAuthorizationOut.model_validate(result.authorization),
        triggers=result.triggers,
        owners=PublishOwnersOut.model_validate(
            result.owners
            or {
                "required": False,
                "accountable_missing": False,
                "deputy_missing": False,
                "deputy": None,
                "emergency_contact_missing": False,
                "may_choose_deputy": False,
            }
        ),
        team_change=(
            TeamChangeOut.model_validate(result.team_change) if result.team_change else None
        ),
    )


async def _diff_reader(
    ctx: ContextDep, session: SessionDep, actor: ActorDep, app_id: uuid.UUID, sha: str
) -> None:
    """Owners and internal readers see every commit's diff.

    A reviewer of an open review sees the diff of exactly the commit under
    review and nothing else, by the same rule that opens the release detail
    to them (:func:`reviews.may_read_release_under_review`): other commits,
    drafts and history stay closed, and access ends with the review.
    """
    app = await get_app(session, actor.tenant, app_id)
    if actor.sub in (await owner_subs(session, app)).values():
        return
    if actor.has_role(*COMPLIANCE_READERS, Role.INVENTORY_ADMIN):
        return
    releases = (
        (
            await session.execute(
                select(Release).where(
                    Release.tenant_id == actor.tenant,
                    Release.app_id == app.id,
                    Release.commit_sha == sha,
                )
            )
        )
        .scalars()
        .all()
    )
    for release in releases:
        if await reviews.may_read_release_under_review(ctx, session, actor, app, release):
            return
    raise not_found("app")


@router.get("/{app_id}/commits/{sha}/diff", response_model=CommitDiffOut)
async def commit_diff(
    app_id: uuid.UUID, sha: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> CommitDiffOut:
    """Per-file changes of a commit against its parent (owners and internal readers)."""
    await _diff_reader(ctx, session, actor, app_id, sha)
    app = await get_app(session, actor.tenant, app_id)
    base, files = await builder.commit_diff(ctx, app, session, sha)
    return CommitDiffOut(
        commit_id=sha,
        base_commit_id=base,
        files=[FileDiffOut.model_validate(f) for f in files],
    )


@router.post(
    "/{app_id}/commits/{sha}:restore",
    response_model=CommitOut,
    status_code=status.HTTP_201_CREATED,
    summary="Restore an earlier commit as a new commit",
)
async def restore_commit(
    app_id: uuid.UUID,
    sha: str,
    body: RestoreIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> CommitOut:
    """The files of ``sha`` become the new head of the draft; history is kept."""
    new_sha = await builder.restore_commit(ctx, session, actor, app_id, sha, body.note, body.draft)
    return await _commit_out(session, actor, app_id, new_sha)
