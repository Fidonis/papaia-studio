"""``/api/v1/apps``: registry, drafts, commits, releases, owners and lifecycle actions."""

from __future__ import annotations

import asyncio
import base64
import binascii
import uuid
from collections.abc import Sequence
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import Field
from sqlalchemy import func, select

from papaia_studio_control_plane.api.schemas import (
    AccountableChoiceOut,
    AppCreate,
    AppOut,
    AppPatch,
    CommitCreate,
    CommitOut,
    DeputyCandidatesOut,
    DeputyChoiceIn,
    DeputyChoiceOut,
    DraftCreate,
    DraftOut,
    FileIn,
    FileListOut,
    FileOut,
    ForkCreate,
    Input,
    OwnersIn,
    OwnersOut,
    ReleaseCreate,
    ReleaseDetailOut,
    ReleaseOut,
)
from papaia_studio_control_plane.api.schemas_console import (
    CapabilityChangeOut,
    FileChangeOut,
    ReleaseCompareOut,
)
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import (
    ProblemError,
    conflict,
    not_found,
    unprocessable,
)
from papaia_studio_control_plane.gitstore import BRANCH_PATTERN, FileChange, GitStoreError
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, AppOwner, Commit, Draft, Release
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import apps as service
from papaia_studio_control_plane.services import (
    configdocs,
    deputy_picker,
    four_eyes,
    lifecycle,
    release_status,
    reviews,
    runner,
)
from papaia_studio_control_plane.services.common import get_app, owner_subs
from papaia_studio_control_plane.services.works_council import FREEZE_REASON as WC_FREEZE_REASON
from papaia_studio_core.manifest import SLUG_PATTERN

router = APIRouter(prefix="/apps", tags=["apps"])


def _decode(files: list[FileIn]) -> list[FileChange]:
    changes: list[FileChange] = []
    for item in files:
        if item.content_base64 is None:
            changes.append(FileChange(item.path, None))
            continue
        try:
            content = base64.b64decode(item.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise unprocessable("invalid_base64", "File content must be base64.") from exc
        changes.append(FileChange(item.path, content))
    return changes


async def _may_read_internals(session: SessionDep, actor: ActorDep, app: App) -> bool:
    """Owners, compliance readers and inventory admins see drafts and history."""
    owners = await owner_subs(session, app)
    return actor.sub in owners.values() or actor.has_role(*COMPLIANCE_READERS, Role.INVENTORY_ADMIN)


#: Readers of the registry (security model, section 7) and the platform administration see
#: one app's metadata, releases and owners, so a row of the inventory leads somewhere; never
#: drafts or history. The helpdesk reads the inventory list only.
_REGISTRY_READERS = (*COMPLIANCE_READERS, Role.INVENTORY_ADMIN, Role.PLATFORM_ADMIN)


async def _readable_app(session: SessionDep, actor: ActorDep, app_id: uuid.UUID) -> App:
    """The app's metadata and releases: inventory readers, internal readers and app users."""
    app = await get_app(session, actor.tenant, app_id)
    if actor.has_role(*_REGISTRY_READERS) or await _may_read_internals(session, actor, app):
        return app
    if await service.visible_release(session, actor, app) is not None:
        return app
    raise not_found("app")


async def _internals_app(session: SessionDep, actor: ActorDep, app_id: uuid.UUID) -> App:
    """The app, for owners, compliance readers and inventory admins only.

    Commit history and draft files hold unreleased code, prompts, fixtures,
    commit messages and author pseudonyms; users of a release must not see
    them (they get 404, like for an app they cannot see at all).
    """
    app = await get_app(session, actor.tenant, app_id)
    if await _may_read_internals(session, actor, app):
        return app
    raise not_found("app")


@router.get("", response_model=Page[AppOut], summary="List apps the caller owns or can see")
async def list_apps(  # noqa: PLR0913 - filters
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    mine: bool = Query(True, description="Only apps the caller owns"),
    view: Literal["mine", "catalog", "all"] | None = Query(
        None, description="``mine``, ``catalog`` (apps the caller can open) or ``all`` (readers)"
    ),
    slug: str | None = Query(None, pattern=SLUG_PATTERN, description="Exact slug"),
    q: str | None = Query(None, max_length=120, description="Search in name and description"),
) -> Page[AppOut]:
    """Apps owned by the caller (default), the catalog the caller can open, or all apps.

    ``view`` overrides ``mine``: the console's catalog lists every app the
    caller may open (same visibility rule as the gateway), never apps that
    are hidden from them.
    """
    query = select(App).where(App.tenant_id == actor.tenant)
    mode = view or ("mine" if mine else "all")
    if mode == "catalog":
        visible = [item.app.id for item in await runner.visible_apps(session, actor)]
        query = query.where(App.id.in_(visible))
    elif mode == "mine" or not actor.has_role(*COMPLIANCE_READERS, Role.INVENTORY_ADMIN):
        owned = select(AppOwner.app_id).where(
            AppOwner.tenant_id == actor.tenant, AppOwner.sub == actor.sub
        )
        query = query.where(App.id.in_(owned))
    if slug:
        query = query.where(App.slug == slug)
    if q:
        like = f"%{q.lower()}%"
        query = query.where(
            func.lower(App.name).like(like) | func.lower(App.description).like(like)
        )
    rows, token = await paginate(session, query, App.created_at, App.id, page)
    return Page[AppOut](items=[AppOut.model_validate(r) for r in rows], next_page_token=token)


@router.post("", response_model=AppOut, status_code=status.HTTP_201_CREATED)
async def create_app(
    body: AppCreate, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Create an app with an internal repository and a ``main`` draft."""
    files = None
    if body.files is not None:
        changes = _decode(body.files)
        files = {c.path: c.content or b"" for c in changes}
    app = await service.create_app(
        ctx,
        session,
        actor,
        service.NewApp(
            slug=body.slug,
            name=body.name,
            team=body.team,
            description=body.description,
            files=files,
            via=body.via,
        ),
    )
    return AppOut.model_validate(app)


@router.get("/{app_id}", response_model=AppOut)
async def get_app_endpoint(app_id: uuid.UUID, session: SessionDep, actor: ActorDep) -> AppOut:
    """One app."""
    return AppOut.model_validate(await _readable_app(session, actor, app_id))


@router.patch("/{app_id}", response_model=AppOut)
async def patch_app(
    app_id: uuid.UUID, body: AppPatch, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Update metadata that is not part of the manifest (emergency contact)."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    if actor.sub not in (await owner_subs(session, app)).values():
        raise not_found("app")
    if body.emergency_contact is not None:
        app.emergency_contact = body.emergency_contact
    app.updated_at = ctx.clock()
    return AppOut.model_validate(app)


@router.post("/{app_id}:fork", response_model=AppOut, status_code=status.HTTP_201_CREATED)
async def fork(
    app_id: uuid.UUID, body: ForkCreate, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Fork an app: code only, no data, approvals or scopes."""
    app = await service.fork_app(
        ctx,
        session,
        actor,
        app_id,
        service.NewApp(slug=body.slug, name=body.name, team=body.team, via=body.via),
    )
    return AppOut.model_validate(app)


@router.get("/{app_id}/drafts", response_model=list[DraftOut])
async def list_drafts(app_id: uuid.UUID, session: SessionDep, actor: ActorDep) -> list[DraftOut]:
    """Drafts of an app (owners only)."""
    app = await get_app(session, actor.tenant, app_id)
    if actor.sub not in (await owner_subs(session, app)).values():
        raise not_found("app")
    rows = (
        await session.execute(
            select(Draft)
            .where(Draft.tenant_id == actor.tenant, Draft.app_id == app.id)
            .order_by(Draft.name)
        )
    ).scalars()
    return [DraftOut.model_validate(r) for r in rows]


@router.post("/{app_id}/drafts", response_model=DraftOut, status_code=status.HTTP_201_CREATED)
async def create_draft(
    app_id: uuid.UUID, body: DraftCreate, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> DraftOut:
    """Start a new draft from a commit (``current`` is reserved for ``main``)."""
    if body.name == "current":
        raise unprocessable("reserved_name", "The draft name 'current' is reserved.")
    draft = await service.create_draft(ctx, session, actor, app_id, body.name, body.from_commit)
    return DraftOut.model_validate(draft)


@router.get("/{app_id}/commits", response_model=Page[CommitOut])
async def list_commits(
    app_id: uuid.UUID,
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    draft: str | None = Query(None, pattern=BRANCH_PATTERN),
) -> Page[CommitOut]:
    """Commit history (one history for UI, CLI and builder; internal readers only)."""
    app = await _internals_app(session, actor, app_id)
    query = select(Commit).where(Commit.tenant_id == actor.tenant, Commit.app_id == app.id)
    if draft:
        query = query.where(Commit.draft == draft)
    rows, token = await paginate(session, query, Commit.created_at, Commit.id, page)
    return Page[CommitOut](items=[CommitOut.model_validate(r) for r in rows], next_page_token=token)


@router.post("/{app_id}/commits", response_model=CommitOut, status_code=status.HTTP_201_CREATED)
async def create_commit(
    app_id: uuid.UUID, body: CommitCreate, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> CommitOut:
    """Commit changes to a draft (optimistic concurrency on ``parent``)."""
    sha = await service.commit_changes(
        ctx,
        session,
        actor,
        app_id,
        draft_name=body.draft,
        parent=body.parent,
        changes=_decode(body.changes),
        message=body.message,
        via=body.via,
    )
    row = (
        await session.execute(
            select(Commit).where(
                Commit.tenant_id == actor.tenant, Commit.app_id == app_id, Commit.sha == sha
            )
        )
    ).scalar_one()
    return CommitOut.model_validate(row)


async def _owned_commit(session: SessionDep, actor: ActorDep, app_id: uuid.UUID, sha: str) -> App:
    """The app when ``sha`` is one of its commits readable by the caller.

    Internal readers may read any commit. Everyone else who can run the app
    may read only the commit of the release visible to them (source
    transparency for what they run, never drafts).
    """
    app = await get_app(session, actor.tenant, app_id)
    if not await _may_read_internals(session, actor, app):
        visible = await service.visible_release(session, actor, app)
        if visible is None or visible.commit_sha != sha:
            raise not_found("commit")
    known = (
        await session.execute(
            select(Commit.id).where(
                Commit.tenant_id == actor.tenant, Commit.app_id == app.id, Commit.sha == sha
            )
        )
    ).first()
    if known is None:
        raise not_found("commit")
    return app


@router.get("/{app_id}/commits/{sha}/files", response_model=FileListOut)
async def list_files(
    app_id: uuid.UUID, sha: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> FileListOut:
    """File paths and sizes of a commit."""
    app = await _owned_commit(session, actor, app_id, sha)
    files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), sha)
    return FileListOut(commit=sha, files={p: len(c) for p, c in sorted(files.items())})


@router.get("/{app_id}/commits/{sha}/files/{path:path}", response_model=FileOut)
async def read_file(
    app_id: uuid.UUID,
    sha: str,
    path: str,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> FileOut:
    """One file of a commit (base64)."""
    app = await _owned_commit(session, actor, app_id, sha)
    try:
        files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), sha)
    except GitStoreError as exc:  # pragma: no cover - index and repository out of sync
        raise not_found("commit") from exc
    if path not in files:
        raise not_found("file")
    return FileOut(path=path, content_base64=base64.b64encode(files[path]).decode("ascii"))


async def _progress(
    session: SessionDep, tenant: str, releases: Sequence[Release]
) -> dict[uuid.UUID, dict[str, object]]:
    """Review and works-council state per release, for owners and internal readers only."""
    reviewed = await release_status.review_states(session, tenant, releases)
    council = await release_status.works_council_states(session, tenant, releases)
    return {
        r.id: {"review": reviewed.get(r.id), "works_council": council.get(r.id)} for r in releases
    }


@router.get("/{app_id}/releases", response_model=Page[ReleaseOut])
async def list_releases(
    app_id: uuid.UUID,
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
) -> Page[ReleaseOut]:
    """Releases of an app."""
    app = await _readable_app(session, actor, app_id)
    query = select(Release).where(Release.tenant_id == actor.tenant, Release.app_id == app.id)
    rows, token = await paginate(session, query, Release.created_at, Release.id, page)
    items = [ReleaseOut.model_validate(r) for r in rows]
    if await _may_read_internals(session, actor, app):
        progress = await _progress(session, actor.tenant, rows)
        items = [item.model_copy(update=progress[item.id]) for item in items]
    return Page[ReleaseOut](items=items, next_page_token=token)


@router.post("/{app_id}/releases", response_model=ReleaseOut, status_code=status.HTTP_201_CREATED)
async def request_release(
    app_id: uuid.UUID, body: ReleaseCreate, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ReleaseOut:
    """Request publication: checks, risk tier, review or auto-promotion."""
    release = await service.request_release(
        ctx,
        session,
        actor,
        app_id,
        draft_name=body.draft,
        commit_sha=body.commit,
        promote_on_approval=body.promote_on_approval,
    )
    return ReleaseOut.model_validate(release)


@router.get("/{app_id}/releases/{release_id}", response_model=ReleaseDetailOut)
async def get_release(
    app_id: uuid.UUID,
    release_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReleaseDetailOut:
    """Release with manifest, check report and SBOM."""
    # Readers of the app see its releases; a reviewer of an open review sees
    # the release under review and nothing else (ADR-0060). Everyone else gets
    # the 404 of an unknown app, whether or not the release exists.
    app = await get_app(session, actor.tenant, app_id)
    if await _may_read_internals(session, actor, app):
        release = await service.get_release(session, app, release_id)
        progress = await _progress(session, actor.tenant, [release])
        return ReleaseDetailOut.model_validate(release).model_copy(update=progress[release.id])
    if await service.visible_release(session, actor, app) is not None:
        return ReleaseDetailOut.model_validate(await service.get_release(session, app, release_id))
    try:
        release = await service.get_release(session, app, release_id)
    except ProblemError as exc:
        raise not_found("app") from exc
    if not await reviews.may_read_release_under_review(ctx, session, actor, app, release):
        raise not_found("app")
    return ReleaseDetailOut.model_validate(release)


@router.post("/{app_id}/releases/{release_id}:promote", response_model=ReleaseOut)
async def promote(
    app_id: uuid.UUID,
    release_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReleaseOut:
    """Make an approved release current, or `pending_review` if today's rules ask for more."""
    return ReleaseOut.model_validate(
        await service.promote_release(ctx, session, actor, app_id, release_id)
    )


@router.post("/{app_id}/releases/{release_id}:rollback", response_model=ReleaseOut)
async def rollback(
    app_id: uuid.UUID,
    release_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReleaseOut:
    """Roll back; returns the earlier release, live or `pending_review` under today's rules."""
    return ReleaseOut.model_validate(
        await service.rollback_release(ctx, session, actor, app_id, release_id)
    )


@router.post(
    "/{app_id}/releases/{release_id}:restore",
    response_model=ReleaseOut,
    status_code=status.HTTP_201_CREATED,
)
async def restore_release(
    app_id: uuid.UUID,
    release_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReleaseOut:
    """Restore an approved version as a new version; more rights wait for a new review."""
    return ReleaseOut.model_validate(
        await service.restore_release(ctx, session, actor, app_id, release_id)
    )


@router.get("/{app_id}/releases/{release_id}/compare/{other_id}", response_model=ReleaseCompareOut)
async def compare_releases(  # noqa: PLR0913 - path parameters and dependencies
    app_id: uuid.UUID,
    release_id: uuid.UUID,
    other_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReleaseCompareOut:
    """Capability changes and changed files from one version to another."""
    app = await get_app(session, actor.tenant, app_id)
    if not await _may_read_internals(session, actor, app):
        raise not_found("app")
    result = await service.compare_releases(ctx, session, app, release_id, other_id)
    return ReleaseCompareOut(
        from_release_id=result.base.id,
        from_number=result.base.number,
        to_release_id=result.other.id,
        to_number=result.other.number,
        changes=[CapabilityChangeOut.model_validate(c) for c in result.changes],
        files=[FileChangeOut(path=f.path, op=f.op) for f in result.files],
    )


@router.get(
    "/{app_id}/releases/{release_id}/archive",
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}}},
)
async def export_release(
    app_id: uuid.UUID,
    release_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> Response:
    """The files of one version as a ZIP archive that ``POST /apps:import`` reads (owners)."""
    export = await service.export_release(ctx, session, actor, app_id, release_id)
    return Response(
        content=export.content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{export.filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/{app_id}/releases/{release_id}:withdraw", response_model=ReleaseOut)
async def withdraw(
    app_id: uuid.UUID,
    release_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ReleaseOut:
    """Withdraw a release request that waits for review; the live release stays as it is."""
    return ReleaseOut.model_validate(
        await service.withdraw_release(ctx, session, actor, app_id, release_id)
    )


@router.get("/{app_id}/owners", response_model=OwnersOut)
async def get_owners(app_id: uuid.UUID, session: SessionDep, actor: ActorDep) -> OwnersOut:
    """Accountable person and deputy, with their display names."""
    app = await _readable_app(session, actor, app_id)
    owners = await owner_subs(session, app)
    names = await deputy_picker.owner_names(session, actor.tenant, owners)
    return OwnersOut.model_validate({**owners, **names})


@router.put("/{app_id}/owners", response_model=OwnersOut)
async def put_owners(
    app_id: uuid.UUID, body: OwnersIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> OwnersOut:
    """Replace owners (both must be active and qualified for the app)."""
    owners = await service.set_owners(ctx, session, actor, app_id, body.accountable, body.deputy)
    names = await deputy_picker.owner_names(session, actor.tenant, owners)
    return OwnersOut.model_validate({**owners, **names})


@router.get("/{app_id}/deputy-candidates", response_model=DeputyCandidatesOut)
async def get_deputy_candidates(
    app_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    q: Annotated[str, Query(max_length=deputy_picker.MAX_QUERY)] = "",
) -> DeputyCandidatesOut:
    """People of the app's team the accountable person may choose as deputy (ADR-0060).

    Only for the accountable person of an app that is or will be shared, and
    only while they belong to the team its manifest names (others: 404 or
    403). Answers display names and opaque handles, at most 20; ``q`` narrows
    by a plain part of the name. Limited to a few dozen lookups a minute.
    """
    found = await deputy_picker.deputy_candidates(ctx, session, actor, app_id, q)
    return DeputyCandidatesOut.model_validate(found)


@router.put("/{app_id}/deputy", response_model=DeputyChoiceOut)
async def put_deputy(
    app_id: uuid.UUID, body: DeputyChoiceIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> DeputyChoiceOut:
    """Make a person from the candidate list the app's deputy (owner change, on the trail)."""
    name = await deputy_picker.choose_deputy(ctx, session, actor, app_id, body.handle)
    return DeputyChoiceOut(deputy=name)


@router.get("/{app_id}/accountable-candidates", response_model=DeputyCandidatesOut)
async def get_accountable_candidates(
    app_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    q: Annotated[str, Query(max_length=deputy_picker.MAX_QUERY)] = "",
) -> DeputyCandidatesOut:
    """People of the app's team the accountable person may hand the app over to.

    The same list and limits as ``deputy-candidates`` (ADR-0060), also for a
    private app; ``current`` marks the deputy. The handles work only for
    ``PUT /accountable`` of this app and this requester.
    """
    found = await deputy_picker.accountable_candidates(ctx, session, actor, app_id, q)
    return DeputyCandidatesOut.model_validate(found)


@router.put("/{app_id}/accountable", response_model=AccountableChoiceOut)
async def put_accountable(
    app_id: uuid.UUID, body: DeputyChoiceIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AccountableChoiceOut:
    """Hand the app over to a person from the list (owner change, trailed); the deputy stays."""
    name = await deputy_picker.choose_accountable(ctx, session, actor, app_id, body.handle)
    return AccountableChoiceOut(accountable=name)


@router.post("/{app_id}:keep", response_model=AppOut)
async def keep(app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep) -> AppOut:
    """Inactivity reminder: keep the app (resets the timer)."""
    return AppOut.model_validate(await lifecycle.mark_keep(ctx, session, actor, app_id))


@router.post("/{app_id}:seasonal", response_model=AppOut)
async def seasonal(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Inactivity reminder: seasonal app, check yearly."""
    return AppOut.model_validate(await lifecycle.mark_seasonal(ctx, session, actor, app_id))


@router.post("/{app_id}:archive", response_model=AppOut)
async def archive(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Archive the app (not runnable; restorable by the owner)."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    if actor.sub not in (await owner_subs(session, app)).values():
        raise not_found("app")
    await service.set_archived(ctx, session, app, archived=True, actor_sub=actor.sub)
    return AppOut.model_validate(app)


@router.post("/{app_id}:erase", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def erase(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> Response:
    """Delete an archived app with data, history and bundles (owners; journaled for restores)."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    if actor.sub not in (await owner_subs(session, app)).values():
        raise not_found("app")
    await service.erase(ctx, session, app, actor_sub=actor.sub)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{app_id}:restore", response_model=AppOut)
async def restore(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Restore an archived app."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    if actor.sub not in (await owner_subs(session, app)).values():
        raise not_found("app")
    await service.set_archived(ctx, session, app, archived=False, actor_sub=actor.sub)
    return AppOut.model_validate(app)


@router.post("/{app_id}:freeze", response_model=AppOut)
async def freeze(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Freeze an app (platform or inventory administrators)."""
    actor.require_role(Role.PLATFORM_ADMIN, Role.INVENTORY_ADMIN)
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await service.set_frozen(ctx, session, app, frozen=True, actor_sub=actor.sub, reason="manual")
    return AppOut.model_validate(app)


@router.post("/{app_id}:unfreeze", response_model=AppOut)
async def unfreeze(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppOut:
    """Unfreeze an app (platform or inventory administrators).

    A works-council objection is not the administrators' to lift (M8): its
    freeze reason stays, and an app frozen only by it answers 409.
    """
    actor.require_role(Role.PLATFORM_ADMIN, Role.INVENTORY_ADMIN)
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    reasons = [str(r) for r in app.freeze_reasons or []]
    if reasons == [WC_FREEZE_REASON]:
        raise conflict("works_council_objection", "Only the works council can lift its objection.")
    await service.set_frozen(
        ctx,
        session,
        app,
        frozen=False,
        actor_sub=actor.sub,
        reason="manual",
        lifts=[r for r in reasons if r != WC_FREEZE_REASON],
    )
    return AppOut.model_validate(app)


class AuditRelevantIn(Input):
    """Force or clear the audit-relevant flag (S11)."""

    value: bool
    reason: Annotated[str, Field(min_length=10, max_length=500)]


@router.post("/{app_id}:set-audit-relevant", response_model=AppOut)
async def set_audit_relevant(
    app_id: uuid.UUID,
    body: AuditRelevantIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> AppOut:
    """Force review of every change of an app (platform administrators, ISO).

    Clearing the forced flag weakens protection, so it follows the platform
    four-eyes setting (Fidonis/papaia#808): while it is on, a different person
    than the one who set it must do it (``403 four_eyes_required``); while it
    is off, she may clear it herself, flagged ``selbstfreigabe: true``.
    """
    actor.require_role(Role.PLATFORM_ADMIN, Role.ISO)
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    if app.audit_relevant_forced == body.value:
        return AppOut.model_validate(app)
    flag = four_eyes.decide_own(
        ctx.settings,
        own=not body.value
        and app.audit_relevant_forced_by is not None
        and await configdocs.is_same_person(session, actor, app.audit_relevant_forced_by),
        detail="Another person must clear the flag you set.",
    )
    app.audit_relevant_forced = body.value
    app.audit_relevant_forced_by = actor.sub if body.value else None
    app.updated_at = ctx.clock()
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.APP_AUDIT_RELEVANT_CHANGED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"app_id": str(app.id)},
        data={"value": body.value, "reason": body.reason, **flag},
    )
    return AppOut.model_validate(app)
