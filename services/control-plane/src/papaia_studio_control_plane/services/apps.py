"""Apps, drafts, commits, releases, promotion, rollback and restore (spec 6.3, 6.4, 8, S-12).

Release request flow (the human "publish" click):

1. Load the commit from the internal Git repository and build the bundle.
2. Run the same check pipeline as ``papaia-studio check`` (:func:`run_checks`)
   with the active preset, the catalog, the requester as author and the last
   release that met its requirement as the diff base
   (:mod:`~papaia_studio_control_plane.services.approval_debt`). ``block``
   findings stop here.
3. Authorize the requester's qualification for the target reach, the data
   class and every declared scope (spec principle 6).
4. Classify the risk tier and decide: empty capability diff or tier G means
   auto-promotion (with deterministic sampling into a retrospective review);
   otherwise what the administrators' rules or the preset ask for
   (:mod:`~papaia_studio_control_plane.services.approval_rules`): a review
   first, release first and review within N days (never for K), or none.
5. Write the immutable release (digest over the normalised archive, manifest,
   SBOM, check report, risk, diff, approved scopes, pinned tool hashes,
   author snapshot) and the bundle files for the app-host.
"""

from __future__ import annotations

import asyncio
import io
import uuid
import zipfile
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

import yaml
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane import erasure
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.bundlestore import release_digest
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.db import git_write_lock
from papaia_studio_control_plane.errors import (
    ProblemError,
    conflict,
    denied,
    forbidden,
    not_found,
    unprocessable,
)
from papaia_studio_control_plane.gitstore import FileChange, GitConflictError, GitStoreError
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    Commit,
    Connector,
    ConnectorTool,
    Draft,
    HandoverTask,
    PrincipalRecord,
    Recertification,
    Release,
    Review,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import (
    approval_debt,
    approval_rules,
    co_authors,
    free_shares,
    provenance,
    shares,
    studio_notices,
    works_council,
)
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.common import (
    OwnerRole,
    add_working_days,
    app_owner_level,
    authorize,
    get_app,
    owner_subs,
    recert_interval,
)
from papaia_studio_control_plane.services.notifications import (
    notify,
    notify_approvers,
    notify_role,
)
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.principals import (
    audience_size,
    is_team_member,
    principal_from_cache,
)
from papaia_studio_core.approvals import ApprovalEntry, ApprovalMode, ApprovalRequirement
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.checks import Bundle, CheckConfig, run_checks
from papaia_studio_core.checks.block_app import shows_only
from papaia_studio_core.checks.bundle import SizeLimits, check_size
from papaia_studio_core.checks.pipeline import snapshot_from_bundle
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.diff import (
    CapabilityDiff,
    ChangeKind,
    ReleaseSnapshot,
    capability_diff,
    promotion_decision,
)
from papaia_studio_core.inventory import DEPUTY_REQUIRED_CODE, needs_deputy
from papaia_studio_core.manifest import (
    MANIFEST_FILENAME,
    Manifest,
    ManifestError,
    Reach,
    load_manifest,
    manifest_from_mapping,
)
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.qualification import (
    AuthorAction,
    AuthorActionKind,
    add_months,
    authorize_author_action,
)
from papaia_studio_core.risk import RiskAssessment, RiskTier, WorksCouncilRoute, classify
from papaia_studio_core.scopes import ScopeKind, format_scope, scopes_from_manifest
from papaia_studio_core.screens import SCREENS_FILE, reviewed_screen_facts

__all__ = [
    "AppState",
    "ReleaseStatus",
    "commit_changes",
    "create_app",
    "create_draft",
    "fork_app",
    "promote_release",
    "compare_releases",
    "export_release",
    "release_archive",
    "request_release",
    "restore_release",
    "rollback_release",
    "set_owners",
]

DEFAULT_DRAFT = "main"


class AppState:
    """App lifecycle states (spec 6.4)."""

    DRAFT = "draft"
    IN_REVIEW = "in_review"
    RELEASED = "released"
    FROZEN = "frozen"
    ARCHIVED = "archived"
    KILLED = "killed"

    CHANGE_BLOCKED = frozenset({FROZEN, ARCHIVED, KILLED})


class ReleaseStatus:
    """Release statuses. Content is immutable; status records the decision."""

    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    #: A reviewer asked for changes before release (ADR-0065): not a verdict
    #: on the app, the author submits a new version.
    RETURNED = "returned"
    WITHDRAWN = "withdrawn"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _ensure_changeable(app: App) -> None:
    if app.state in AppState.CHANGE_BLOCKED:
        raise conflict("app_not_changeable", "The app is frozen, archived or stopped.")


async def _ensure_owner(session: AsyncSession, actor: Actor, app: App) -> dict[str, str]:
    owners = await owner_subs(session, app)
    if actor.sub not in owners.values():
        # Apps of others are invisible rather than forbidden (no enumeration).
        raise not_found("app")
    return owners


def _author_ident(ctx: AppContext, tenant: str, sub: str) -> str:
    pseudonym = ctx.trail.pseudonym(tenant, sub)
    return f"papaia-studio-user-{pseudonym[:16]} <{pseudonym}@{tenant}.papaia-studio.invalid>"


def _default_files(slug: str, name: str, team: str) -> dict[str, bytes]:
    manifest = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": slug, "name": name, "team": team},
        "spec": {"runtime": "static", "entry": "index.html", "visibility": {"reach": "private"}},
    }
    html = (
        '<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8">'
        f"<title>{name}</title></head>\n<body><main></main></body>\n</html>\n"
    )
    return {
        MANIFEST_FILENAME: yaml.safe_dump(manifest, sort_keys=False).encode("utf-8"),
        "index.html": html.encode("utf-8"),
    }


def _manifest_of(files: Mapping[str, bytes]) -> Manifest | None:
    raw = files.get(MANIFEST_FILENAME)
    if raw is None:
        return None
    try:
        return load_manifest(raw.decode("utf-8"))
    except (ManifestError, UnicodeDecodeError):
        return None


async def _record_commit(  # noqa: PLR0913 - mirrors the commit facts
    ctx: AppContext,
    session: AsyncSession,
    *,
    app: App,
    actor: Actor,
    draft: str,
    parent: str | None,
    changes: list[FileChange],
    message: str,
    via: str,
    base: str | None = None,
) -> str:
    now = ctx.clock()
    try:
        sha = await asyncio.to_thread(
            ctx.git.commit,
            app.tenant_id,
            str(app.id),
            branch=draft,
            parent=parent,
            changes=changes,
            author=_author_ident(ctx, app.tenant_id, actor.sub),
            message=message,
            when=now,
            base=base,
        )
    except GitConflictError as exc:
        raise conflict("draft_moved", "The draft changed in the meantime; reload it.") from exc
    except GitStoreError as exc:
        raise unprocessable("invalid_change", str(exc)) from exc
    session.add(
        Commit(
            tenant_id=app.tenant_id,
            app_id=app.id,
            sha=sha,
            parent_sha=parent or base,
            draft=draft,
            author_sub=actor.sub,
            # Invited co-authors count as authors of this commit (S-14 Nr. 2).
            co_author_subs=[
                sub for sub in await co_authors.co_author_subs(session, app) if sub != actor.sub
            ],
            message=message,
            via=via,
        )
    )
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.DRAFT_COMMITTED,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id), "draft": draft},
        data={"commit": sha, "files": len(changes), "via": via},
    )
    return sha


# ---------------------------------------------------------------------------
# create, fork, drafts, commits
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NewApp:
    """Input for :func:`create_app`."""

    slug: str
    name: str
    team: str
    description: str = ""
    files: Mapping[str, bytes] | None = None
    via: str = "api"
    #: Reserved id (the draft of a Data handover, S-15); a new random id otherwise.
    app_id: uuid.UUID | None = None


async def create_app(ctx: AppContext, session: AsyncSession, actor: Actor, data: NewApp) -> App:
    """Create an app with its repository, ``main`` draft and initial commit."""
    preset = await active_preset(ctx, session, actor.tenant)
    now = ctx.clock()
    authorize(actor.principal, AuthorAction(AuthorActionKind.BUILD_PRIVATE), preset, now)
    exists = (
        await session.execute(
            select(App.id).where(App.tenant_id == actor.tenant, App.slug == data.slug)
        )
    ).first()
    if exists is not None:
        raise conflict("slug_taken", "An app with this slug already exists.")
    files = dict(data.files) if data.files else _default_files(data.slug, data.name, data.team)
    _check_bundle_size(files)
    app = App(
        id=data.app_id or uuid.uuid4(),
        tenant_id=actor.tenant,
        slug=data.slug,
        name=data.name,
        description=data.description,
        team=data.team,
        state=AppState.DRAFT,
        created_by=actor.sub,
        reach=Reach.PRIVATE.value,
        updated_at=now,
    )
    session.add(app)
    session.add(
        AppOwner(tenant_id=actor.tenant, app_id=app.id, sub=actor.sub, role=OwnerRole.ACCOUNTABLE)
    )
    await session.flush()
    await git_write_lock(session, app.tenant_id, str(app.id))
    await asyncio.to_thread(ctx.git.init, actor.tenant, str(app.id))
    sha = await _record_commit(
        ctx,
        session,
        app=app,
        actor=actor,
        draft=DEFAULT_DRAFT,
        parent=None,
        changes=[FileChange(path, content) for path, content in sorted(files.items())],
        message="Create app",
        via=data.via,
    )
    session.add(
        Draft(
            tenant_id=actor.tenant,
            app_id=app.id,
            name=DEFAULT_DRAFT,
            head_sha=sha,
            updated_by=actor.sub,
        )
    )
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.APP_CREATED,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id)},
        data={"slug": app.slug, "team": app.team},
    )
    await session.flush()
    return app


def _check_bundle_size(files: Mapping[str, bytes]) -> None:
    findings = check_size(Bundle.from_mapping(files), SizeLimits())
    if findings:
        raise ProblemError(
            413,
            "bundle_too_large",
            "The draft exceeds the bundle size limits.",
            extra={"findings": [f.to_dict() for f in findings]},
        )


#: Classes an author may *declare* for the app's own store while the draft
#: stays private (ADR-0061): marking a column "personal" is honest
#: classification, not access to anyone's data. Higher classes keep their gate.
PRIVATE_DRAFT_OWN_CLASS_CEILING = DataClass.PERSONAL

#: Scopes whose class comes from the app's own declaration (its store, offline
#: copies of it and captured media), as opposed to connected company sources.
_OWN_DATA_KINDS = frozenset({ScopeKind.STORE, ScopeKind.OFFLINE, ScopeKind.MEDIA})


def draft_edit_class(catalog: CatalogView, manifest: Manifest) -> DataClass:
    """Data class that gates *editing* a draft with ``manifest`` (ADR-0061).

    For any reach beyond ``private`` this is the full class of the manifest,
    exactly what sharing and publishing check. For a private draft the class
    the author declares for the app's own store (up to ``personal``) does not
    raise the level needed to keep editing: the draft is not live, its preview
    runs on sample data, and every release request is still authorized against
    the full class. Connected sources (tools, views) always count.
    """
    full = catalog.data_class_of_manifest(manifest)
    if manifest.spec.visibility.reach is not Reach.PRIVATE:
        return full
    connected = DataClass.PUBLIC
    own = manifest.store_class
    for scope in scopes_from_manifest(manifest):
        if scope.kind in _OWN_DATA_KINDS:
            own = max(own, catalog.class_of(scope, manifest))
        elif scope.kind in {ScopeKind.TOOL, ScopeKind.VIEW}:
            connected = max(connected, catalog.class_of(scope, manifest))
    if own > PRIVATE_DRAFT_OWN_CLASS_CEILING:
        return full
    return max(connected, min(own, DataClass.INTERNAL))


async def get_draft(session: AsyncSession, app: App, name: str) -> Draft:
    """Draft row or 404."""
    draft = (
        await session.execute(
            select(Draft).where(
                Draft.tenant_id == app.tenant_id, Draft.app_id == app.id, Draft.name == name
            )
        )
    ).scalar_one_or_none()
    if draft is None:
        raise not_found("draft")
    return draft


async def commit_changes(  # noqa: PLR0913 - one parameter per commit fact
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    *,
    draft_name: str,
    parent: str,
    changes: list[FileChange],
    message: str,
    via: str,
) -> str:
    """Commit changes on a draft with optimistic concurrency on ``parent``."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    _ensure_changeable(app)
    draft = await get_draft(session, app, draft_name)
    if draft.head_sha != parent:
        raise conflict("draft_moved", "The draft changed in the meantime; reload it.")
    preset = await active_preset(ctx, session, actor.tenant)
    try:
        files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), parent)
    except GitStoreError as exc:  # pragma: no cover - index and repository out of sync
        raise conflict("draft_moved", "The draft is not readable.") from exc
    for change in changes:
        if change.content is None:
            files.pop(change.path, None)
        else:
            files[change.path] = change.content
    _check_bundle_size(files)
    manifest = _manifest_of(files)
    data_class = DataClass.PUBLIC
    if manifest is not None:
        catalog = await load_catalog(session, actor.tenant)
        data_class = draft_edit_class(catalog, manifest)
    authorize(
        actor.principal,
        AuthorAction(AuthorActionKind.EDIT_DRAFT, data_class=data_class),
        preset,
        ctx.clock(),
    )
    await git_write_lock(session, app.tenant_id, str(app.id))
    sha = await _record_commit(
        ctx,
        session,
        app=app,
        actor=actor,
        draft=draft_name,
        parent=parent,
        changes=changes,
        message=message,
        via=via,
    )
    draft.head_sha = sha
    draft.updated_by = actor.sub
    draft.updated_at = ctx.clock()
    app.updated_at = ctx.clock()
    await session.flush()
    return sha


async def create_draft(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    name: str,
    from_commit: str | None,
) -> Draft:
    """Create a new draft (branch) from a commit of the app (default: ``main`` head)."""
    app = await get_app(session, actor.tenant, app_id)
    await _ensure_owner(session, actor, app)
    _ensure_changeable(app)
    base = from_commit or (await get_draft(session, app, DEFAULT_DRAFT)).head_sha
    known = (
        await session.execute(
            select(Commit.id).where(
                Commit.tenant_id == app.tenant_id, Commit.app_id == app.id, Commit.sha == base
            )
        )
    ).first()
    if known is None:
        raise not_found("commit")
    existing = (
        await session.execute(
            select(Draft.id).where(
                Draft.tenant_id == app.tenant_id, Draft.app_id == app.id, Draft.name == name
            )
        )
    ).first()
    if existing is not None:
        raise conflict("draft_exists", "A draft with this name already exists.")
    await git_write_lock(session, app.tenant_id, str(app.id))
    sha = await _record_commit(
        ctx,
        session,
        app=app,
        actor=actor,
        draft=name,
        parent=None,
        changes=[],
        message=f"Start draft {name}",
        via="api",
        base=base,
    )
    draft = Draft(
        tenant_id=app.tenant_id, app_id=app.id, name=name, head_sha=sha, updated_by=actor.sub
    )
    session.add(draft)
    await session.flush()
    return draft


async def visible_release(session: AsyncSession, actor: Actor, app: App) -> Release | None:
    """Current release of ``app`` if the caller may see the app, else ``None``."""
    return await release_visible_to(session, actor.principal, app)


async def release_visible_to(
    session: AsyncSession, principal: Principal, app: App
) -> Release | None:
    """Current release of ``app`` if ``principal`` may see the app, else ``None``.

    The same rule for the caller and for anyone the caller asks about (the
    members of an assistant's group room, ADR-0072).
    """
    if app.current_release_id is None:
        return None
    release = await session.get(Release, app.current_release_id)
    if release is None or release.tenant_id != principal.tenant:
        return None
    shared = await shares.share_verdict(session, principal, app)
    if shared is not None:
        return release if shared else None
    visibility = manifest_from_mapping(release.manifest).spec.visibility
    if visibility.reach is Reach.ORG:
        visible = True
    elif visibility.reach is Reach.PRIVATE:
        visible = False
    elif visibility.reach is Reach.TESTGROUP:
        visible = principal.sub in visibility.users
    else:
        visible = bool({app.team, *visibility.groups} & principal.groups) or (
            await is_team_member(session, principal.tenant, app.team, principal)
        )
    return release if visible else None


async def fork_app(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    source_id: uuid.UUID,
    data: NewApp,
) -> App:
    """Fork: copy code only (no data, approvals or scopes); starts as a private draft."""
    source = await get_app(session, actor.tenant, source_id)
    owners = await owner_subs(session, source)
    if actor.sub in owners.values():
        draft = await get_draft(session, source, DEFAULT_DRAFT)
        commit_sha = draft.head_sha
        data_class = parse_data_class(source.data_class) if source.data_class else DataClass.PUBLIC
    else:
        release = await visible_release(session, actor, source)
        if release is None:
            raise not_found("app")
        commit_sha = release.commit_sha
        data_class = parse_data_class(release.data_class)
    preset = await active_preset(ctx, session, actor.tenant)
    authorize(
        actor.principal,
        AuthorAction(AuthorActionKind.FORK, data_class=data_class),
        preset,
        ctx.clock(),
    )
    files = await asyncio.to_thread(ctx.git.files_at, source.tenant_id, str(source.id), commit_sha)
    app = await create_app(
        ctx,
        session,
        actor,
        NewApp(
            slug=data.slug,
            name=data.name,
            team=data.team,
            description=data.description,
            files=_rewrite_slug(files, data.slug, data.name, data.team),
            via=data.via,
        ),
    )
    app.forked_from_app_id = source.id
    app.forked_from_commit = commit_sha
    origin = await provenance.origin_at(ctx, session, source, commit_sha)
    if origin.complete:
        app.origin = origin.to_dict(provenance.key_mark(ctx, actor.tenant))
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.APP_FORKED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"app_id": str(app.id)},
        data={"source_app_id": str(source.id), "source_commit": commit_sha},
    )
    await session.flush()
    return app


def _rewrite_slug(files: dict[str, bytes], slug: str, name: str, team: str) -> dict[str, bytes]:
    """A fork gets its own identity and starts private, whatever the source declared."""
    raw = files.get(MANIFEST_FILENAME)
    if raw is None:
        return files
    try:
        document = yaml.safe_load(raw.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError):
        return files
    if not isinstance(document, dict):
        return files
    metadata = document.setdefault("metadata", {})
    spec = document.setdefault("spec", {})
    if isinstance(metadata, dict) and isinstance(spec, dict):
        metadata.update({"slug": slug, "name": name, "team": team})
        spec["visibility"] = {"reach": "private"}
        files = dict(files)
        files[MANIFEST_FILENAME] = yaml.safe_dump(document, sort_keys=False).encode("utf-8")
    return files


# ---------------------------------------------------------------------------
# releases
# ---------------------------------------------------------------------------


def _snapshot(release: Release, files: Mapping[str, bytes] | None) -> ReleaseSnapshot:
    return ReleaseSnapshot(
        manifest=manifest_from_mapping(release.manifest),
        prompt_digests={str(k): str(v) for k, v in release.prompt_digests.items()},
        dependencies={str(k): str(v) for k, v in release.dependencies.items()},
        screen_facts=reviewed_screen_facts(None if files is None else files.get(SCREENS_FILE)),
    )


async def previous_snapshot(ctx: AppContext, release: Release | None) -> ReleaseSnapshot | None:
    """The release a new one is compared with; its screens come from its bundle.

    When the files are gone, everything the new screens hand over or check counts
    as new and is reviewed.
    """
    if release is None:
        return None
    try:
        files = await asyncio.to_thread(_verified_bundle, ctx, release.tenant_id, release.digest)
    except ProblemError:
        files = None
    return _snapshot(release, files)


def author_snapshot(principal: Principal) -> dict[str, Any]:
    """Snapshot of the requester for the gateway's author ceiling (spec 5.3 rule 5)."""
    return {
        "sub": principal.sub,
        "tenant": principal.tenant,
        "groups": sorted(principal.groups),
        "roles": sorted(principal.roles),
        "person_id": principal.person_id,
        "account_type": principal.account_type.value,
        "attributes": dict(principal.attributes),
        "qualifications": [
            {
                "level": int(e.level),
                "source": e.source.value,
                "achieved_at": e.achieved_at.isoformat(),
                "valid_until": e.valid_until.isoformat() if e.valid_until else None,
                "module_version": e.module_version,
            }
            for e in principal.qualifications
        ],
    }


async def _tool_pins(session: AsyncSession, tenant: str, manifest: Manifest) -> dict[str, str]:
    wanted = {
        (s.connector, s.tool_name)
        for s in scopes_from_manifest(manifest)
        if s.kind is ScopeKind.TOOL and s.connector and s.tool_name
    }
    if not wanted:
        return {}
    rows = await session.execute(
        select(Connector.name, ConnectorTool.name, ConnectorTool.schema_hash)
        .join(Connector, Connector.id == ConnectorTool.connector_id)
        .where(ConnectorTool.tenant_id == tenant, Connector.tenant_id == tenant)
    )
    return {
        f"{connector}/{tool}": digest
        for connector, tool, digest in rows.all()
        if (connector, tool) in wanted
    }


async def _authorize_publish(
    session: AsyncSession,
    actor: Actor,
    app: App,
    manifest: Manifest,
    catalog: CatalogView,
    preset: Preset,
    now: datetime,
) -> DataClass:
    data_class = catalog.data_class_of_manifest(manifest)
    reach = manifest.spec.visibility.reach
    authorize(
        actor.principal,
        AuthorAction(AuthorActionKind.REQUEST_PUBLISH, data_class=data_class, reach=reach),
        preset,
        now,
    )
    for scope in sorted(scopes_from_manifest(manifest)):
        cls = catalog.class_of(scope, manifest)
        if scope.kind in {ScopeKind.LLM, ScopeKind.EXPORT, ScopeKind.EGRESS}:
            cls = max(cls, data_class)
        authorize(actor.principal, AuthorAction.request_scope(scope, cls), preset, now)
    # Moving the app to another team needs membership of that team whatever
    # the reach: the team decides who reviews the app and, at team reach, who
    # can run it (ADR-0060).
    team_changes = manifest.metadata.team != app.team
    if (reach in {Reach.TEAM, Reach.DEPARTMENT} or team_changes) and not await is_team_member(
        session, actor.tenant, manifest.metadata.team, actor.principal
    ):
        raise forbidden("team_membership_required", "Only team members can share with the team.")
    return data_class


async def follow_manifest_team(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    team: str,
    actor_sub: str | None,
    now: datetime,
) -> None:
    """Make the app record's team the manifest's team (on the record when it changes).

    Called when nothing older is live (first release request) and on every
    promotion, so the record always names the team of the release people
    run; a pending release carries its own team for the review (ADR-0060).
    """
    if app.team == team:
        return
    before = app.team
    app.team = team
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.APP_UPDATED,
        actor_sub=actor_sub,
        now=now,
        subject={"app_id": str(app.id)},
        data={"field": "team", "before": before, "after": team},
    )


async def _check_owners(
    ctx: AppContext, session: AsyncSession, app: App, manifest: Manifest, preset: Preset
) -> None:
    """Shared apps need an accountable person and a deputy, both qualified (spec 6.4)."""
    if manifest.spec.visibility.reach is Reach.PRIVATE:
        return
    owners = await owner_subs(session, app)
    if OwnerRole.ACCOUNTABLE not in owners or OwnerRole.DEPUTY not in owners:
        raise unprocessable(
            "owners_required", "Shared apps need an accountable person and a deputy."
        )
    if manifest.metadata.criticality.value == "high" and not app.emergency_contact:
        raise unprocessable(
            "emergency_contact_required", "Apps with criticality high need an emergency contact."
        )


async def _check_deputy(
    ctx: AppContext, session: AsyncSession, actor: Actor, app: App, manifest: Manifest
) -> None:
    """Apps that write, send or delete need an active deputy other than the owner (GV-18).

    Refused with ``422 deputy_required`` (``STUDIO-DEPUTY-001``) and the
    specification's wording; the refusal is on the trail as
    ``release.deputy_missing``.
    """
    if not needs_deputy(manifest):
        return
    owners = await owner_subs(session, app)
    accountable, deputy = owners.get(OwnerRole.ACCOUNTABLE), owners.get(OwnerRole.DEPUTY)
    active: set[str] = set()
    if accountable and deputy and accountable != deputy:
        active = set(
            (
                await session.execute(
                    select(PrincipalRecord.sub).where(
                        PrincipalRecord.tenant_id == app.tenant_id,
                        PrincipalRecord.sub.in_([accountable, deputy]),
                        PrincipalRecord.active.is_(True),
                    )
                )
            ).scalars()
        )
    if accountable and deputy and {accountable, deputy} <= active:
        return
    error = ProblemError(
        422,
        "deputy_required",
        "Apps that write, send or delete need an active deputy other than the owner.",
        message_key="release.deputy_required",
        extra={"error_code": DEPUTY_REQUIRED_CODE},
    )
    error.audit.append(
        {
            "tenant": app.tenant_id,
            "event_type": TrailEventType.RELEASE_DEPUTY_MISSING,
            "actor_sub": actor.sub,
            "now": ctx.clock(),
            "subject": {"app_id": str(app.id)},
            "data": {"deputy": "missing" if not deputy else "inactive_or_owner"},
        }
    )
    raise error


async def request_release(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    *,
    draft_name: str = DEFAULT_DRAFT,
    commit_sha: str | None = None,
    promote_on_approval: bool = True,
) -> Release:
    """Request publication of a draft commit (see module docstring)."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    _ensure_changeable(app)
    draft = await get_draft(session, app, draft_name)
    sha = commit_sha or draft.head_sha
    if sha != draft.head_sha and not await asyncio.to_thread(
        ctx.git.is_ancestor, app.tenant_id, str(app.id), sha, draft.head_sha
    ):
        raise not_found("commit")
    files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), sha)
    return await _new_release(
        ctx, session, actor, app, files, sha, promote_on_approval=promote_on_approval
    )


def _revert_when_late(review: Review, preset: Preset) -> bool:
    return (review.on_overdue or preset.post_review.on_overdue) == "revert_private"


#: ``pre``: a review before it goes live; ``post``: live first, its own review
#: afterwards; ``inherited``: nothing new to review, but the open review of the
#: live version passes to it; ``None``: no review.
ReviewRoute = Literal["pre", "post", "inherited"]


async def review_route(  # noqa: PLR0913 - the facts of one decision
    session: AsyncSession,
    app: App,
    digest: str,
    risk: RiskAssessment,
    requirement: ApprovalRequirement,
    preset: Preset,
    diff: CapabilityDiff,
    debts: Sequence[Review],
    now: datetime,
    *,
    waiting: bool = True,
    release: Release | None = None,
) -> tuple[ReviewRoute | None, ApprovalRequirement]:
    """Whether and when a version is reviewed, and by whom.

    The same for the preview, the request and every later way to the running
    version (:func:`_clear`). ``digest`` names the files; ``waiting``: whether a
    share that waits asks for a review; ``release``: the version itself, when it
    exists already.
    """
    route: ReviewRoute | None = "inherited" if debts else None
    if risk.tier <= RiskTier.G and requirement.mode is ApprovalMode.NONE:
        shared = await shares.is_shared(session, app, waiting=waiting)
        if not shared:
            return route, requirement
    # The same files were refused, or went live and nobody decided about them.
    unsettled = await approval_debt.unsettled(session, app, digest)
    refused = unsettled is not None and unsettled.status == "rejected"
    # After a rejection every version is reviewed before use until one is approved,
    # except going back to a good version from before it: that ends the rejected one.
    rejection = await approval_debt.last_rejection(session, app)
    if (
        rejection is not None
        and release is not None
        and await approval_debt.good_before(session, release, rejection)
    ):
        rejection = None
    owed = unsettled is not None and (refused or not debts)
    # A copy of work the original's review refused is reviewed before use as well, until
    # a version of the copy is approved: a new name is no way past the rejection.
    copied_refusal = rejection is None and await provenance.refused_origin(session, app)
    # A share that waits for "the next review" needs one, also when nothing else does;
    # so does a file from outside where nobody would have to look at it.
    asked = waiting and await shares.has_waiting(session, app)
    if not (
        diff.requires_review
        or asked
        or requirement.untrusted
        or owed
        or rejection
        or copied_refusal
    ):
        return route, requirement
    # Whoever let the period of a live version pass gets no second one: with
    # ``revert_private`` the next version is reviewed before it goes live.
    late = [r for r in debts if r.due_at < now and _revert_when_late(r, preset)]
    if (
        unsettled is not None
        and owed
        and (refused or (unsettled.due_at < now and _revert_when_late(unsettled, preset)))
    ):
        late.append(unsettled)
    if rejection is not None:
        late.append(rejection)
    if requirement.mode is ApprovalMode.LIVE_FIRST:
        # Nor does going back to an earlier version in between start a new period.
        undecided = await approval_debt.oldest_undecided(session, app)
        if undecided and undecided.due_at < now and _revert_when_late(undecided, preset):
            late.append(undecided)
    if requirement.mode is ApprovalMode.NONE:
        source = late[0] if late else unsettled if owed else None
        if source is None:
            return route, requirement
        requirement = replace(
            requirement,
            mode=ApprovalMode.BEFORE_USE if late else ApprovalMode.LIVE_FIRST,
            entries=tuple(ApprovalEntry.from_dict(e) for e in approval_rules.entries_of(source)),
            on_overdue="revert_private" if _revert_when_late(source, preset) else "notify",
            days=max(preset.post_review.days, 1),
        )
    live_first = requirement.mode is ApprovalMode.LIVE_FIRST and not late and not copied_refusal
    return "post" if live_first else "pre", requirement


async def _new_release(  # noqa: PLR0912, PLR0913, PLR0915 - the release flow is one transaction
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app: App,
    files: Mapping[str, bytes],
    sha: str,
    *,
    promote_on_approval: bool,
    restored_from: Release | None = None,
) -> Release:
    """Check, classify and record a new release of ``files`` (request or restore)."""
    now = ctx.clock()
    preset = await active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    bundle = Bundle.from_mapping(files)
    running = await session.get(Release, app.current_release_id) if app.current_release_id else None
    # The last version that met its requirement: what nobody approved yet stays visible.
    base = await approval_debt.comparison_base(session, app)
    debts = await approval_debt.open_debts(session, app)
    number = (
        (
            await session.execute(
                select(Release.number)
                .where(Release.tenant_id == app.tenant_id, Release.app_id == app.id)
                .order_by(Release.number.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        or 0
    ) + 1
    report = run_checks(
        bundle,
        CheckConfig(
            preset=preset,
            catalog=catalog,
            author=actor.principal,
            previous=await previous_snapshot(ctx, base),
            running=None if running is None else manifest_from_mapping(running.manifest),
            app_version=str(number),
            # S11: the administration's forced flag makes every change reviewable.
            force_review=app.audit_relevant_forced,
        ),
    )
    digest = release_digest(bundle.files)
    if report.blocked:
        error = unprocessable(
            "checks_blocked",
            "The bundle has blocking findings.",
            findings=[f.to_dict() for f in report.findings],
        )
        error.audit.append(
            {
                "tenant": app.tenant_id,
                "event_type": TrailEventType.RELEASE_BLOCKED,
                "actor_sub": actor.sub,
                "now": now,
                "subject": {"app_id": str(app.id)},
                "data": {"commit": sha, "codes": sorted(c.value for c in report.codes())},
            }
        )
        raise error
    manifest = _manifest_of(bundle.files)
    if manifest is None or report.diff is None:  # pragma: no cover - blocked above
        raise unprocessable("invalid_manifest", "The manifest is missing or invalid.")
    if manifest.metadata.slug != app.slug:
        raise unprocessable("slug_mismatch", "The manifest slug must match the app slug.")
    data_class = await _authorize_publish(session, actor, app, manifest, catalog, preset, now)
    await _check_owners(ctx, session, app, manifest, preset)
    await _check_deputy(ctx, session, actor, app, manifest)
    if running is None:
        # Nothing is live yet, so nobody's access changes: the record follows
        # the manifest now and the app is listed under its new team at once.
        await follow_manifest_team(ctx, session, app, manifest.metadata.team, actor.sub, now)
    audience = await audience_size(
        session, actor.tenant, manifest.metadata.team, manifest.spec.visibility
    )
    risk = classify(manifest, catalog, actor.principal, preset=preset, audience_size=audience)
    if risk.blocked:
        raise unprocessable(
            "purpose_forbidden", "The declared purpose is not allowed for employee data."
        )
    diff = report.diff
    promotion = promotion_decision(
        diff, preset, release_digest=digest, report_relevant=manifest.metadata.report_relevant
    )
    requirement = await approval_rules.requirement_for(
        ctx,
        session,
        app,
        manifest,
        sha,
        risk,
        preset,
        personal=actor.principal.is_personal_account,
    )
    route, requirement = await review_route(
        session, app, digest, risk, requirement, preset, diff, debts, now
    )
    if route == "pre":
        status, reviewed, promote_now = ReleaseStatus.PENDING_REVIEW, False, False
        review_kind: str | None = "pre"
    elif route == "post":
        status, reviewed, promote_now, review_kind = ReleaseStatus.APPROVED, False, True, "post"
    else:
        inherited = base is not None and base.reviewed and not diff.requires_review
        status, reviewed, promote_now = ReleaseStatus.APPROVED, inherited, True
        # "No approval" means none, a random check afterwards included.
        sampled = (
            promotion.sampled_for_review
            and route is None
            and requirement.mode is not ApprovalMode.NONE
        )
        review_kind = "sample" if sampled else None
    await asyncio.to_thread(ctx.bundles.write, app.tenant_id, digest, dict(bundle.files))
    release = Release(
        id=uuid.uuid4(),
        tenant_id=app.tenant_id,
        app_id=app.id,
        number=number,
        commit_sha=sha,
        digest=digest,
        bundle_digest=bundle.digest,
        manifest=manifest.model_dump(mode="json", by_alias=True, exclude_none=True),
        sbom=dict(report.sbom or {}),
        check_report={
            **{k: v for k, v in report.to_dict().items() if k != "sbom"},
            # Known only from the bundle; the catalog must not open one per card.
            "shows_only": shows_only(bundle, manifest),
        },
        risk={
            "tier": risk.tier.value,
            "triggers": [
                {"tier": t.tier.value, "code": t.code.value, "detail": t.detail}
                for t in risk.triggers
            ],
            "required_approver_roles": [r.value for r in risk.required_approver_roles],
            "sla_working_days": risk.sla_working_days,
            "post_review_allowed": risk.post_review_allowed,
            "works_council": risk.works_council.value,
            "audience_size": audience,
            approval_debt.COMPARED_WITH: str(base.id) if base is not None else None,
            # Who had to approve this version by the rules of today, for good.
            "requirement": requirement.to_dict(),
        },
        diff=[
            {
                "kind": c.kind.value,
                "op": c.op.value,
                "subject": c.subject,
                "tier": c.tier.value,
                "before": c.before,
                "after": c.after,
            }
            for c in diff.changes
        ],
        tier=risk.tier.value,
        data_class=data_class.value,
        approved_scopes=sorted(format_scope(s) for s in scopes_from_manifest(manifest)),
        tool_pins=await _tool_pins(session, app.tenant_id, manifest),
        prompt_digests=dict(snapshot_from_bundle(bundle, manifest).prompt_digests),
        dependencies=dict(snapshot_from_bundle(bundle, manifest).dependencies),
        author_snapshot=author_snapshot(actor.principal),
        reviewed=reviewed,
        self_approved=reviewed and base is not None and base.self_approved,
        sampled=promotion.sampled_for_review,
        promote_on_approval=promote_on_approval,
        status=status,
        requested_by=actor.sub,
        previous_release_id=running.id if running is not None else None,
        restored_from_release_id=restored_from.id if restored_from is not None else None,
    )
    session.add(release)
    await session.flush()
    app.name = manifest.metadata.name
    app.description = manifest.metadata.description
    app.updated_at = now
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.RELEASE_REQUESTED,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id), "release_id": str(release.id)},
        data={
            "number": number,
            "digest": digest,
            "tier": risk.tier.value,
            "diff_changes": len(diff.changes),
            "review": review_kind,
            "approval": requirement.mode.value,
            "rules_version": requirement.rules_version,
            **_not_personal_trail(manifest),
        },
    )
    await _trail_capability_changes(ctx, session, app, release, actor.sub, now)
    if risk.works_council is WorksCouncilRoute.INFO:
        await notify_role(
            session,
            app.tenant_id,
            Role.WORKS_COUNCIL_READER,
            "works_council.info",
            app_id=app.id,
            data={
                "release_id": str(release.id),
                "objection_period_days": preset.works_council.objection_period_days,
            },
        )
    if review_kind is not None:
        await _open_review(ctx, session, app, release, review_kind, requirement, preset, now)
    await works_council.publish_for_release(
        ctx, session, app, release, manifest, catalog, preset, risk.works_council, now
    )
    if promote_now and promote_on_approval:
        if await promote_unless_held(ctx, session, app, release, actor.sub, now):
            # Where nobody has to approve the shares either, nothing is left to wait for.
            await free_shares.activate(ctx, session, actor, app.id)
    elif status == ReleaseStatus.PENDING_REVIEW:
        app.state = AppState.IN_REVIEW
    await session.flush()
    return release


def _not_personal_trail(manifest: Manifest) -> dict[str, Any]:
    """The author's declarations that data is not personal, for the trail (ADR-0061).

    A private app goes live without a review, so the trail is where data owners
    and auditors find who declared a column or table not personal, and why.
    """
    declared = [
        {"table": table.name, "column": column, "reason": reason}
        for table in manifest.spec.store.tables
        for column, reason in table.not_personal_declarations
    ]
    return {"not_personal": declared} if declared else {}


async def _trail_capability_changes(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    actor_sub: str,
    now: datetime,
) -> None:
    scope_kinds = {
        ChangeKind.PERMISSION.value,
        ChangeKind.EGRESS_TARGET.value,
        ChangeKind.CONSTRAINT.value,
        # Who may read or change an app table is a permission too (STU-08-A4).
        ChangeKind.STORE_GRANT.value,
    }
    scope_changes = [c for c in release.diff if c["kind"] in scope_kinds]
    if scope_changes:
        await ctx.trail.append(
            session,
            tenant=app.tenant_id,
            event_type=TrailEventType.SCOPE_CHANGED,
            actor_sub=actor_sub,
            now=now,
            subject={"app_id": str(app.id), "release_id": str(release.id)},
            data={"changes": [{"op": c["op"], "subject": c["subject"]} for c in scope_changes]},
        )
    if any(c["kind"] == ChangeKind.VISIBILITY.value for c in release.diff):
        await ctx.trail.append(
            session,
            tenant=app.tenant_id,
            event_type=TrailEventType.VISIBILITY_CHANGED,
            actor_sub=actor_sub,
            now=now,
            subject={"app_id": str(app.id), "release_id": str(release.id)},
            data={
                "changes": [
                    {"subject": c["subject"], "before": c["before"], "after": c["after"]}
                    for c in release.diff
                    if c["kind"] == ChangeKind.VISIBILITY.value
                ]
            },
        )


async def _open_review(  # noqa: PLR0913 - review facts
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    kind: str,
    requirement: ApprovalRequirement,
    preset: Preset,
    now: datetime,
) -> Review:
    roles = list(requirement.keys)
    if kind == "post":
        due = add_working_days(now, requirement.days)
        # Going live once more does not start a new period.
        unsettled = await approval_debt.unsettled(session, app, release.digest)
        if unsettled is not None and unsettled.status != "rejected":
            due = min(due, unsettled.due_at)
        undecided = await approval_debt.oldest_undecided(session, app)
        if undecided is not None:
            due = min(due, undecided.due_at)
    else:
        due = add_working_days(now, int(release.risk["sla_working_days"]) or 1)
    review = Review(
        tenant_id=app.tenant_id,
        app_id=app.id,
        release_id=release.id,
        kind=kind,
        tier=release.tier,
        required_roles=roles,
        entries=[e.to_dict() for e in requirement.entries],
        on_overdue=requirement.on_overdue,
        status="open",
        due_at=due,
        running_release_id=app.current_release_id,
    )
    session.add(review)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.REVIEW_CREATED,
        actor_sub=None,
        now=now,
        subject={"app_id": str(app.id), "release_id": str(release.id), "review_id": str(review.id)},
        data={"kind": kind, "tier": release.tier, "roles": roles},
    )
    await notify_approvers(
        session,
        app.tenant_id,
        review.entries,
        preset.review_fallback.notify_roles,
        "review.requested",
        app_id=app.id,
        data={"review_id": str(review.id), "due_at": due.isoformat()},
    )
    return review


async def overtaken(session: AsyncSession, app: App, release: Release, review: Review) -> bool:
    """Whether another version runs than when ``review`` was opened.

    The approval then concerns a version nobody waits for any more: it must not
    replace the one that runs now. The private copy the overdue job made of the
    version that ran counts as that version.
    """
    before = review.running_release_id or release.previous_release_id
    current = await session.get(Release, app.current_release_id) if app.current_release_id else None
    while current is not None and current.id != before:
        if current.requested_by != approval_debt.POST_REVIEW_ACTOR:
            return True
        earlier = current.previous_release_id
        current = await session.get(Release, earlier) if earlier else None
    return False


async def promote_unless_held(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    actor_sub: str | None,
    now: datetime,
) -> bool:
    """Promote automatically unless the works council holds the release (M8).

    A held release stays approved; the deadline job, a withdrawn objection or a
    recorded agreement continues the promotion later (``continue_held``).
    """
    if await works_council.hold_code(session, release) is not None:
        return False
    return await _promote(ctx, session, app, release, actor_sub, now)


async def continue_held(
    ctx: AppContext, session: AsyncSession, release: Release, now: datetime
) -> bool:
    """Promote a release that waited only for the works council (M8)."""
    app = await get_app(session, release.tenant_id, release.app_id, for_update=True)
    if (
        release.status != ReleaseStatus.APPROVED
        or not release.promote_on_approval
        or release.promoted_at is not None
        or app.current_release_id == release.id
        or app.state in {AppState.KILLED, AppState.ARCHIVED}
    ):
        return False
    if app.current_release_id is not None:
        # Never replace a newer live release with an older one that was held
        # longer (for example by a works-council objection, RT-03).
        current_number = (
            await session.execute(
                select(Release.number).where(Release.id == app.current_release_id)
            )
        ).scalar_one_or_none()
        if current_number is not None and current_number > release.number:
            return False
    if not await promote_unless_held(ctx, session, app, release, release.requested_by, now):
        return False
    await _share_approved(ctx, session, app, release, release.requested_by, now)
    return True


def _set_running(app: App, release: Release, now: datetime) -> None:
    """Make ``release`` the version people run. The only assignment, for the two callers below."""
    manifest = manifest_from_mapping(release.manifest)
    app.current_release_id = release.id
    app.tier = release.tier
    app.data_class = release.data_class
    app.reach = manifest.spec.visibility.reach.value
    app.criticality = manifest.metadata.criticality.value
    app.updated_at = now


async def _go_live(
    ctx: AppContext, session: AsyncSession, app: App, release: Release, now: datetime
) -> bool:
    """The one way to a running version: request, approval, promotion, rollback, restore.

    Whatever the version was accepted under, today's rules decide whether it may
    run (:func:`_clear`); ``False``: a review was opened instead, or a review
    refused the version. New ways to a running version call this function.
    """
    if not await _clear(ctx, session, app, release, now):
        return False
    _set_running(app, release, now)
    return True


async def turn_private(
    ctx: AppContext, session: AsyncSession, app: App, private: Release, now: datetime
) -> int:
    """Replace the running version by its private copy, for its owners only (overdue review).

    The way out, not in: nobody may be left who opens the app, so the shares in
    force wait for a review again. Returns how many did.
    """
    if (
        private.requested_by != approval_debt.POST_REVIEW_ACTOR
        or manifest_from_mapping(private.manifest).spec.visibility.reach is not Reach.PRIVATE
    ):  # pragma: no cover - programming error
        raise ValueError("only the private copy of an overdue version")
    suspended = await shares.suspend(session, app)
    _set_running(app, private, now)
    return suspended


async def _clear(
    ctx: AppContext, session: AsyncSession, app: App, release: Release, now: datetime
) -> bool:
    """Whether today's rules let ``release`` run, asked like a request for the same files.

    * A version a review refused never runs (again).
    * What needs no review today, compared with the last version that met its
      requirement, runs.
    * What needs one runs when a review of the version already has everybody
      today's rules ask for.
    * "Live first" runs with an open review: its own with its deadline, or a new one.
    * Otherwise a review before use is opened and the running version stays.
    """
    if await approval_debt.refused(session, release):
        return False
    if release.requested_by == approval_debt.POST_REVIEW_ACTOR and not await shares.is_shared(
        session, app
    ):
        return True  # the private copy, for its owners
    preset = await active_preset(ctx, session, app.tenant_id)
    own = (
        (
            await session.execute(
                select(Review)
                .where(
                    Review.tenant_id == app.tenant_id,
                    Review.release_id == release.id,
                    Review.kind.in_(("pre", "post")),
                )
                .order_by(Review.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    route, needed = await _route_today(ctx, session, app, release, preset, now, waiting=False)
    if (
        route is None
        and own is None
        and needed.mode is not ApprovalMode.NONE
        and not await approval_debt.met_requirement(session, release)
    ):
        # From an earlier release of Studio: live after a version that still owed its review.
        route = "post" if needed.mode is ApprovalMode.LIVE_FIRST else "pre"
    if route in {None, "inherited"} or _has(own, route, needed):
        return True
    if await shares.has_waiting(session, app):
        # The review of a version with a waiting share asked for the wider audience.
        wider = await _route_today(ctx, session, app, release, preset, now, waiting=True)
        if _has(own, *wider):
            return True
    if own is not None and own.status == "open":
        own.status = "superseded"
        own.closed_at = now
    release.reviewed = release.self_approved = False
    release.risk = {**release.risk, "requirement": needed.to_dict()}
    if route == "post":
        await _open_review(ctx, session, app, release, "post", needed, preset, now)
        return True
    release.status = ReleaseStatus.PENDING_REVIEW
    # Whoever asked for this version gets it with the approval.
    release.promote_on_approval = True
    release.promoted_at = None
    if app.state in {AppState.RELEASED, AppState.DRAFT}:
        app.state = AppState.IN_REVIEW
    await _open_review(ctx, session, app, release, "pre", needed, preset, now)
    return False


def _has(own: Review | None, route: ReviewRoute | None, needed: ApprovalRequirement) -> bool:
    """Whether the version's own review is what ``route`` asks for."""
    if own is None or route not in {"pre", "post"}:
        return False
    decided = own.status == "approved" or (route == "post" and own.status == "open")
    return decided and approval_rules.covers(own, needed)


async def _route_today(  # noqa: PLR0913 - the facts of one decision
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    preset: Preset,
    now: datetime,
    *,
    waiting: bool,
) -> tuple[ReviewRoute | None, ApprovalRequirement]:
    """:func:`review_route` for a version that exists already."""
    catalog = await load_catalog(session, app.tenant_id)
    base = await approval_debt.comparison_base(session, app)
    itself = await previous_snapshot(ctx, release)
    assert itself is not None  # noqa: S101 - there is a release
    diff = capability_diff(
        await previous_snapshot(ctx, base),
        itself,
        catalog=catalog,
        force_review=app.audit_relevant_forced,
    )
    risk = approval_rules.stored_assessment(release, preset)
    account = (release.author_snapshot or {}).get("account_type", AccountType.PERSONAL.value)
    requirement = await approval_rules.requirement_for(
        ctx,
        session,
        app,
        manifest_from_mapping(release.manifest),
        release.commit_sha,
        risk,
        preset,
        personal=account == AccountType.PERSONAL.value,
        waiting=waiting,
    )
    debts = await approval_debt.open_debts(session, app)
    return await review_route(
        session,
        app,
        release.digest,
        risk,
        requirement,
        preset,
        diff,
        debts,
        now,
        waiting=waiting,
        release=release,
    )


async def _share_approved(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    actor_sub: str | None,
    now: datetime,
) -> None:
    """Waiting shares take effect with a version approved earlier that runs only now."""
    review = (
        (
            await session.execute(
                select(Review)
                .where(
                    Review.tenant_id == app.tenant_id,
                    Review.release_id == release.id,
                    Review.status == "approved",
                )
                .order_by(Review.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if review is None:
        return
    activated = await free_shares.put_in_force(ctx, session, app, release, review, actor_sub, now)
    by = actor_sub or release.requested_by
    await studio_notices.queue_app_shared(session, app, release, by, activated)


async def _promote(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    actor_sub: str | None,
    now: datetime,
) -> bool:
    manifest = manifest_from_mapping(release.manifest)
    debts = await _debts_for(session, app, release)
    if not await _go_live(ctx, session, app, release, now):
        return False
    release.promoted_at = now
    app.state = AppState.RELEASED
    await follow_manifest_team(ctx, session, app, manifest.metadata.team, actor_sub, now)
    if app.next_recert_due_at is None:
        app.next_recert_due_at = add_months(now, recert_interval(RiskTier(release.tier)))
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.RELEASE_PROMOTED,
        actor_sub=actor_sub,
        now=now,
        subject={"app_id": str(app.id), "release_id": str(release.id)},
        data={"number": release.number, "digest": release.digest},
    )
    await approval_debt.pass_on(ctx, session, app, release, debts, now)
    owners = await owner_subs(session, app)
    for sub in sorted(set(owners.values())):
        await notify(
            session,
            app.tenant_id,
            sub,
            "release.promoted",
            app_id=app.id,
            data={"release_id": str(release.id), "number": release.number},
        )
    return True


async def _debts_for(session: AsyncSession, app: App, release: Release) -> list[Review]:
    """The open reviews that pass to ``release`` when it replaces the running version.

    None when an earlier version that met its requirement comes back: it contains
    nothing of the later ones, and their reviews wait with them.
    """
    debts = await approval_debt.open_debts(session, app)
    running = await session.get(Release, app.current_release_id) if app.current_release_id else None
    if (
        running is not None
        and release.number < running.number
        and await approval_debt.met_requirement(session, release)
    ):
        return []
    return debts


async def get_release(
    session: AsyncSession, app: App, release_id: uuid.UUID, *, for_update: bool = False
) -> Release:
    """Release of ``app`` or 404."""
    query = select(Release).where(
        Release.tenant_id == app.tenant_id, Release.app_id == app.id, Release.id == release_id
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    release = (await session.execute(query)).scalar_one_or_none()
    if release is None:
        raise not_found("release")
    return release


async def promote_release(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, release_id: uuid.UUID
) -> Release:
    """Make an approved release current (owner click; qualification re-checked).

    Today's rules decide (:func:`_go_live`): when they ask for more than the
    version has, it waits for a review instead (``pending_review``).
    """
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    _ensure_changeable(app)
    release = await get_release(session, app, release_id, for_update=True)
    if release.status != ReleaseStatus.APPROVED:
        raise conflict("release_not_approved", "Only approved releases can be promoted.")
    await _ensure_not_refused(session, release)
    if app.current_release_id == release.id:
        return release
    preset = await active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    manifest = manifest_from_mapping(release.manifest)
    now = ctx.clock()
    await _authorize_publish(session, actor, app, manifest, catalog, preset, now)
    await _ensure_not_held(session, release)
    if await _promote(ctx, session, app, release, actor.sub, now):
        await _share_approved(ctx, session, app, release, actor.sub, now)
    await session.flush()
    return release


async def _ensure_not_refused(session: AsyncSession, release: Release) -> None:
    if await approval_debt.refused(session, release):
        raise conflict(
            "release_rejected", "A review rejected this version. Publish a corrected version."
        )


async def _ensure_not_held(session: AsyncSession, release: Release) -> None:
    hold = await works_council.hold_code(session, release)
    if hold == "works_council_objection":
        raise conflict(hold, "The works council objected; only it can lift the objection.")
    if hold is not None:
        raise conflict(hold, "The works council's objection period has not ended yet.")


async def rollback_release(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, release_id: uuid.UUID
) -> Release:
    """Roll the current release back to the previous promoted, approved release.

    Versions a review rejected are passed over. The answer is the earlier
    version: running now, or ``pending_review`` when today's rules ask for an
    approval it does not have; the current version then stays.
    """
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    _ensure_changeable(app)
    current = await get_release(session, app, release_id)
    if app.current_release_id != current.id:
        raise conflict("not_current", "Only the current release can be rolled back.")
    target = (
        await session.execute(
            select(Release)
            .where(
                Release.tenant_id == app.tenant_id,
                Release.app_id == app.id,
                Release.number < current.number,
                Release.status == ReleaseStatus.APPROVED,
                Release.promoted_at.is_not(None),
                ~select(Review.id)
                .where(Review.release_id == Release.id, Review.status == "rejected")
                .exists(),
            )
            .order_by(Release.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if target is None:
        raise conflict("no_rollback_target", "There is no earlier approved release.")
    now = ctx.clock()
    await _ensure_not_held(session, target)
    debts = await _debts_for(session, app, target)
    if not await _go_live(ctx, session, app, target, now):
        await session.flush()
        return target
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.RELEASE_ROLLED_BACK,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id), "release_id": str(current.id)},
        data={"to_release_id": str(target.id), "to_number": target.number},
    )
    await approval_debt.pass_on(ctx, session, app, target, debts, now)
    await session.flush()
    return target


async def restore_release(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, release_id: uuid.UUID
) -> Release:
    """Restore an earlier version as a new version (spec S-12 no. 1 and 2, STU-10).

    The new release carries the old bundle and manifest and records where it
    came from; nothing older is changed and the app's data stays as it is.
    It goes through the same checks and review decision as any request,
    compared with the running release: with no more rights it goes live at
    once; with more rights it waits for a new review and the running release
    stays (STU-10-A3).
    """
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    _ensure_changeable(app)
    target = await get_release(session, app, release_id)
    if target.status != ReleaseStatus.APPROVED:
        raise conflict(
            "release_not_restorable", "Only versions that were approved can be restored."
        )
    await _ensure_not_refused(session, target)
    if app.current_release_id == target.id:
        raise conflict("release_is_current", "This version is already running.")
    files = await asyncio.to_thread(_verified_bundle, ctx, app.tenant_id, target.digest)
    release = await _new_release(
        ctx,
        session,
        actor,
        app,
        files,
        target.commit_sha,
        promote_on_approval=True,
        restored_from=target,
    )
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.RELEASE_RESTORED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"app_id": str(app.id), "release_id": str(release.id)},
        data={
            "number": release.number,
            "from_release_id": str(target.id),
            "from_number": target.number,
            "status": release.status,
        },
    )
    await session.flush()
    return release


def _verified_bundle(ctx: AppContext, tenant: str, digest: str) -> dict[str, bytes]:
    """The stored bundle of a release, checked against its digest."""
    if not ctx.bundles.exists(tenant, digest):
        raise conflict("bundle_missing", "The files of this version are no longer available.")
    files = ctx.bundles.read(tenant, digest)
    if release_digest(files) != digest:
        raise conflict("bundle_missing", "The files of this version are no longer available.")
    return files


@dataclass(frozen=True, slots=True)
class FileChangeSummary:
    """One file that differs between two versions."""

    path: str
    op: Literal["added", "removed", "changed"]


@dataclass(frozen=True, slots=True)
class ReleaseComparison:
    """Capability changes and changed files from one version to another (spec S-12 no. 3)."""

    base: Release
    other: Release
    changes: list[dict[str, Any]]
    files: list[FileChangeSummary]


def _file_changes(old: Mapping[str, bytes], new: Mapping[str, bytes]) -> list[FileChangeSummary]:
    result: list[FileChangeSummary] = []
    for path in sorted(set(old) | set(new)):
        if path not in old:
            result.append(FileChangeSummary(path, "added"))
        elif path not in new:
            result.append(FileChangeSummary(path, "removed"))
        elif old[path] != new[path]:
            result.append(FileChangeSummary(path, "changed"))
    return result


async def compare_releases(
    ctx: AppContext, session: AsyncSession, app: App, base_id: uuid.UUID, other_id: uuid.UUID
) -> ReleaseComparison:
    """What changes from ``base`` to ``other``: capabilities as text, files by path.

    The caller has checked that the actor may read the app's history.
    """
    base = await get_release(session, app, base_id)
    other = await get_release(session, app, other_id)
    catalog = await load_catalog(session, app.tenant_id)
    old_files = await asyncio.to_thread(_verified_bundle, ctx, app.tenant_id, base.digest)
    new_files = await asyncio.to_thread(_verified_bundle, ctx, app.tenant_id, other.digest)
    diff = capability_diff(_snapshot(base, old_files), _snapshot(other, new_files), catalog=catalog)
    return ReleaseComparison(
        base=base,
        other=other,
        changes=[
            {
                "kind": c.kind.value,
                "op": c.op.value,
                "subject": c.subject,
                "tier": c.tier.value,
                "before": c.before,
                "after": c.after,
            }
            for c in diff.changes
        ],
        files=_file_changes(old_files, new_files),
    )


#: Fixed timestamp of every archive entry, so one version always exports to
#: the same bytes (the archive's hash can be compared with an earlier export).
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)


def release_archive(files: Mapping[str, bytes]) -> bytes:
    """Deterministic ZIP archive of a bundle, in the shape ``POST /apps:import`` reads."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            info = zipfile.ZipInfo(path, date_time=_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[path])
    return buffer.getvalue()


@dataclass(frozen=True, slots=True)
class ReleaseExport:
    """An exported app version."""

    filename: str
    content: bytes


async def export_release(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, release_id: uuid.UUID
) -> ReleaseExport:
    """The files of one app version as a ZIP archive (owners only, on the trail).

    The archive is the app, not its data: table rows stay in the gateway and
    leave only through the data export with its own rules.
    """
    app = await get_app(session, actor.tenant, app_id)
    await _ensure_owner(session, actor, app)
    release = await get_release(session, app, release_id)
    files = await asyncio.to_thread(_verified_bundle, ctx, app.tenant_id, release.digest)
    content = await asyncio.to_thread(release_archive, files)
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.APP_EXPORTED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"app_id": str(app.id), "release_id": str(release.id)},
        data={"number": release.number, "digest": release.digest, "files": len(files)},
    )
    await session.flush()
    return ReleaseExport(filename=f"{app.slug}-v{release.number}.zip", content=content)


async def withdraw_release(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, release_id: uuid.UUID
) -> Release:
    """Withdraw a release request that still waits for its review (an owner's own step).

    Withdrawing only narrows: the release never goes live, its open pre-release
    review leaves the reviewers' queue, and the app returns to its live release
    (or to draft). The release row stays as an immutable record with status
    ``withdrawn``. Releases already decided or live cannot be withdrawn; that
    is what rollback and freeze are for.
    """
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    release = await get_release(session, app, release_id)
    if release.status != ReleaseStatus.PENDING_REVIEW:
        raise conflict(
            "release_not_pending", "Only a release that waits for review can be withdrawn."
        )
    now = ctx.clock()
    reviews = (
        (
            await session.execute(
                select(Review).where(
                    Review.tenant_id == app.tenant_id,
                    Review.release_id == release.id,
                    Review.kind == "pre",
                    Review.status == "open",
                )
            )
        )
        .scalars()
        .all()
    )
    for review in reviews:
        review.status = "withdrawn"
        review.closed_at = now
    release.status = ReleaseStatus.WITHDRAWN
    if app.state == AppState.IN_REVIEW:
        app.state = AppState.RELEASED if app.current_release_id else AppState.DRAFT
    app.updated_at = now
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.RELEASE_WITHDRAWN,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id), "release_id": str(release.id)},
        data={"number": release.number, "reviews": [str(r.id) for r in reviews]},
    )
    await session.flush()
    return release


# ---------------------------------------------------------------------------
# owners and lifecycle
# ---------------------------------------------------------------------------


async def set_owners(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    accountable: str,
    deputy: str | None,
    *,
    authorized: bool = False,
    via: str | None = None,
) -> dict[str, str]:
    """Replace accountable person and deputy (both active and qualified, distinct people).

    ``authorized`` is set by the handover flow, which has already checked that
    the caller belongs to the owning team. ``via`` names the console flow that
    chose the people (recorded in the trail).
    """
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    current = await owner_subs(session, app)
    if (
        not authorized
        and actor.sub not in current.values()
        and not actor.has_role(Role.INVENTORY_ADMIN)
    ):
        raise not_found("app")
    if deputy is not None and deputy == accountable:
        raise unprocessable("owners_not_distinct", "Accountable person and deputy must differ.")
    preset = await active_preset(ctx, session, actor.tenant)
    now = ctx.clock()
    needed = app_owner_level(app)
    people: list[Principal] = []
    for sub in [accountable, *([deputy] if deputy else [])]:
        principal = await principal_from_cache(session, ctx.signer, actor.tenant, sub)
        if principal is None:
            raise unprocessable("owner_unknown", "Owners must be active, known accounts.")
        decision = authorize_author_action(
            principal,
            AuthorAction(
                AuthorActionKind.REQUEST_PUBLISH,
                data_class=parse_data_class(app.data_class) if app.data_class else DataClass.PUBLIC,
                reach=Reach(app.reach),
            ),
            preset.author_context(now),
        )
        if not decision.allow:
            raise denied(decision.reason_code, status=422, required_level=needed.name)
        people.append(principal)
    if len(people) == 2 and people[0].identity_key == people[1].identity_key:  # noqa: PLR2004
        raise unprocessable("owners_not_distinct", "Accountable person and deputy must differ.")
    await session.execute(
        delete(AppOwner).where(AppOwner.tenant_id == app.tenant_id, AppOwner.app_id == app.id)
    )
    session.add(
        AppOwner(
            tenant_id=app.tenant_id, app_id=app.id, sub=accountable, role=OwnerRole.ACCOUNTABLE
        )
    )
    if deputy:
        session.add(
            AppOwner(tenant_id=app.tenant_id, app_id=app.id, sub=deputy, role=OwnerRole.DEPUTY)
        )
    await session.execute(
        update(HandoverTask)
        .where(
            HandoverTask.tenant_id == app.tenant_id,
            HandoverTask.app_id == app.id,
            HandoverTask.status == "open",
        )
        .values(status="completed", completed_by=actor.sub, completed_at=now)
    )
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.OWNER_CHANGED,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id)},
        data={
            # pseudonymize() stores the encrypted mapping, so break-glass
            # re-identification of these pseudonyms remains possible.
            "accountable": await ctx.trail.pseudonymize(session, app.tenant_id, accountable),
            "deputy": (
                await ctx.trail.pseudonymize(session, app.tenant_id, deputy) if deputy else None
            ),
            **({"via": via} if via else {}),
        },
    )
    if app.state == AppState.FROZEN and app.frozen_at is not None:
        await set_frozen(
            ctx,
            session,
            app,
            frozen=False,
            actor_sub=actor.sub,
            reason="owners",
            lifts={"handover_expired"},
        )
    await session.flush()
    result = {OwnerRole.ACCOUNTABLE: accountable}
    if deputy:
        result[OwnerRole.DEPUTY] = deputy
    return result


async def set_frozen(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    *,
    frozen: bool,
    actor_sub: str | None,
    reason: str,
    lifts: Collection[str] | None = None,
) -> None:
    """Freeze (read-only, change and publish blocked) or lift freeze reasons.

    Freezing records ``reason``. Unfreezing removes the reasons in ``lifts``
    (``None``: every reason, used by the administrators' explicit
    ``:unfreeze``) and thaws the app only when no reason remains. A
    recertification therefore cannot undo an administrator's freeze or a
    freeze caused by a rejected post-release review.
    """
    now = ctx.clock()
    reasons = {str(r) for r in (app.freeze_reasons or [])}
    if frozen:
        app.freeze_reasons = sorted(reasons | {reason})
        if app.state == AppState.FROZEN:
            if reason not in reasons:
                app.updated_at = now
            return
        app.state = AppState.FROZEN
        app.frozen_at = now
        event = TrailEventType.APP_FROZEN
    else:
        if app.state != AppState.FROZEN:
            return
        remaining = set() if lifts is None else reasons - set(lifts)
        app.freeze_reasons = sorted(remaining)
        if remaining:
            app.updated_at = now
            return
        app.state = AppState.RELEASED if app.current_release_id else AppState.DRAFT
        app.frozen_at = None
        event = TrailEventType.APP_UNFROZEN
    app.updated_at = now
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=event,
        actor_sub=actor_sub,
        now=now,
        subject={"app_id": str(app.id)},
        data={"reason": reason},
    )


async def set_archived(
    ctx: AppContext, session: AsyncSession, app: App, *, archived: bool, actor_sub: str | None
) -> None:
    """Archive (not runnable, restorable by the owner) or restore."""
    now = ctx.clock()
    if archived and app.state != AppState.ARCHIVED:
        app.state = AppState.ARCHIVED
        app.archived_at = now
        event = TrailEventType.APP_ARCHIVED
    elif not archived and app.state == AppState.ARCHIVED:
        app.state = AppState.RELEASED if app.current_release_id else AppState.DRAFT
        app.archived_at = None
        app.inactivity_reminders = 0
        app.last_used_at = now
        event = TrailEventType.APP_RESTORED
    else:
        return
    app.updated_at = now
    await session.execute(
        update(Recertification)
        .where(
            Recertification.tenant_id == app.tenant_id,
            Recertification.app_id == app.id,
            Recertification.status == "open",
        )
        .values(status="cancelled")
    )
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=event,
        actor_sub=actor_sub,
        now=now,
        subject={"app_id": str(app.id)},
    )


async def erase(ctx: AppContext, session: AsyncSession, app: App, *, actor_sub: str) -> int:
    """Delete an archived app for good: its store rows, then the app (STU-09-A2).

    After the commit its version history and its release and preview bundles
    leave the volumes too (:func:`erasure.erase_app_data`).

    The erasure journal gets its line first (sicherheit §4.9), so a restore of
    an older backup deletes the app again before Studio serves anything. The
    trail keeps the event; the app's id is all it names. Returns the number of
    store rows deleted.
    """
    if app.state != AppState.ARCHIVED:
        raise conflict("app_not_archived", "Only an archived app can be deleted.")
    await erasure.record(
        ctx, session, erasure.app_ref(app.tenant_id, app.id), sub=actor_sub, reason="owner_request"
    )
    tenant, app_id = app.tenant_id, app.id
    rows, _apps = await erasure.erase_app_data(ctx, session, tenant, app_id)
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.APP_ERASED,
        actor_sub=actor_sub,
        now=ctx.clock(),
        subject={"app_id": str(app_id)},
        data={"rows": rows},
    )
    return rows
