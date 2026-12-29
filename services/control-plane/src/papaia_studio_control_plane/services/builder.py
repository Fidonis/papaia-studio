"""Builder support: draft files, previews, publish preview, diffs and restore (ADR-0023).

Everything here works on the same internal Git repository and commit index
as the console editor, the CLI and the builder clients (one history, spec
section 8). Writes go through :func:`papaia_studio_control_plane.services.apps.commit_changes`,
so ownership, freeze state, bundle size and the author's qualification are
checked exactly once, in one place.

Publish preview
---------------

``GET .../publish-preview`` answers "what happens if I click publish now?"
without writing anything: the check report, the capability diff against the
current release, the risk tier with its approvers and SLA, whether a review
is needed and the data sheet, plus whether the caller's qualification allows
the request. It runs the same functions as the release request; refusals of
the authorization step are reported in ``authorization`` instead of being
raised, so the author sees every problem at once.

Preview builds
--------------

``POST .../preview`` writes the draft head to the bundle store (content
addressed, so a later release of the same files reuses it) and records a
:class:`~papaia_studio_control_plane.models.Preview` that expires after
``preview_ttl_minutes``. The gateway resolves previews through
``/internal/v1/previews/{id}`` and must serve them against demo data only:
a preview is unreviewed code and may never touch production connectors.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import difflib
import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.bundlestore import release_digest
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, conflict, not_found, unprocessable
from papaia_studio_control_plane.gitstore import FileChange
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    Commit,
    Draft,
    Preview,
    PrincipalRecord,
    Release,
    Review,
)
from papaia_studio_control_plane.services import (
    approval_debt,
    approval_rules,
    four_eyes,
    provenance,
)
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.common import OwnerRole, get_app, owner_subs
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.principals import audience_size
from papaia_studio_core.approvals import ApprovalMode, ApprovalRequirement
from papaia_studio_core.checks import Bundle, CheckConfig, run_checks
from papaia_studio_core.manifest import Manifest, Reach, manifest_from_mapping
from papaia_studio_core.risk import RiskTier, WorksCouncilRoute, classify
from papaia_studio_core.scopes import ScopeKind, format_scope, scopes_from_manifest

__all__ = [
    "CURRENT_DRAFT",
    "DraftState",
    "PublishPreview",
    "cli_commit",
    "changed_files",
    "commit_diff",
    "create_preview",
    "draft_state",
    "publish_preview",
    "restore_commit",
    "save_file",
]

#: Alias the console uses for "the draft I am working on" (``main``).
CURRENT_DRAFT = "current"
_MAX_DIFF_BYTES = 512 * 1024


def _draft_name(name: str) -> str:
    return app_service.DEFAULT_DRAFT if name == CURRENT_DRAFT else name


@dataclass(frozen=True, slots=True)
class DraftState:
    """A draft with its files at the head."""

    app: App
    draft: Draft
    files: dict[str, bytes]


async def _owned_app(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> App:
    app = await get_app(session, actor.tenant, app_id)
    await app_service._ensure_owner(session, actor, app)  # noqa: SLF001 - same package
    return app


async def draft_state(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, name: str
) -> DraftState:
    """Draft (``current`` = ``main``) and its files; owners only (others get 404)."""
    app = await _owned_app(session, actor, app_id)
    draft = await app_service.get_draft(session, app, _draft_name(name))
    files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), draft.head_sha)
    return DraftState(app, draft, files)


def file_entries(files: dict[str, bytes]) -> list[dict[str, Any]]:
    """Path, size and SHA-256 per file, sorted by path."""
    return [
        {"path": path, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        for path, content in sorted(files.items())
    ]


async def save_file(  # noqa: PLR0913 - one parameter per edit fact
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    name: str,
    path: str,
    content: bytes,
    base_commit_id: str,
    note: str,
) -> str:
    """Commit one file (optimistic concurrency on ``base_commit_id``)."""
    return await app_service.commit_changes(
        ctx,
        session,
        actor,
        app_id,
        draft_name=_draft_name(name),
        parent=base_commit_id,
        changes=[FileChange(path, content)],
        message=note,
        via="ui",
    )


@dataclass(frozen=True, slots=True)
class CliChange:
    """One change of a CLI commit (decoded)."""

    path: str
    op: str
    content_b64: str | None = None
    sha256: str | None = None


async def cli_commit(  # noqa: PLR0913 - one parameter per commit fact
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    name: str,
    parent: str,
    message: str,
    source: str,
    changes: list[CliChange],
) -> str:
    """Commit CLI/builder changes; every ``put`` must match its declared SHA-256."""
    decoded: list[FileChange] = []
    for change in changes:
        if change.op == "delete":
            decoded.append(FileChange(change.path, None))
            continue
        try:
            content = base64.b64decode(change.content_b64 or "", validate=True)
        except (binascii.Error, ValueError) as exc:
            raise unprocessable("invalid_base64", "File content must be base64.") from exc
        if change.sha256 is not None and hashlib.sha256(content).hexdigest() != change.sha256:
            raise unprocessable(
                "checksum_mismatch", f"The content of {change.path} does not match its sha256."
            )
        decoded.append(FileChange(change.path, content))
    return await app_service.commit_changes(
        ctx,
        session,
        actor,
        app_id,
        draft_name=_draft_name(name),
        parent=parent,
        changes=decoded,
        message=message,
        via=source if source in {"ui", "cli", "builder", "api"} else "api",
    )


async def create_preview(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, name: str
) -> Preview:
    """Build the draft head for the preview frame (demo data only, see module docs)."""
    state = await draft_state(ctx, session, actor, app_id, name)
    manifest = app_service._manifest_of(state.files)  # noqa: SLF001 - same package
    if manifest is None:
        raise unprocessable("invalid_manifest", "The manifest is missing or invalid.")
    bundle = Bundle.from_mapping(state.files)
    digest = release_digest(bundle.files)
    await asyncio.to_thread(ctx.bundles.write, state.app.tenant_id, digest, dict(bundle.files))
    now = ctx.clock()
    row = Preview(
        tenant_id=state.app.tenant_id,
        app_id=state.app.id,
        draft=state.draft.name,
        commit_sha=state.draft.head_sha,
        digest=digest,
        manifest=manifest.model_dump(mode="json", by_alias=True, exclude_none=True),
        created_by=actor.sub,
        expires_at=now + timedelta(minutes=ctx.settings.preview_ttl_minutes),
    )
    session.add(row)
    await session.flush()
    return row


@dataclass(slots=True)
class PublishPreview:
    """Result of :func:`publish_preview` (wire shape in ``PublishPreviewOut``)."""

    commit_id: str
    check_report: dict[str, Any]
    capability_diff: list[dict[str, Any]] = field(default_factory=list)
    tier: str = "G"
    approvers: list[str] = field(default_factory=list)
    #: Wire shape of ``ApprovalOut``.
    approval: dict[str, Any] | None = None
    sla_working_days: int = 0
    review_required: bool = False
    outcome: str = "blocked"
    data_sheet: dict[str, Any] = field(default_factory=dict)
    purpose_required: bool = False
    retention_required: bool = False
    forbidden_purpose: bool = False
    works_council: str = "not_required"
    authorization: dict[str, Any] = field(default_factory=dict)
    triggers: list[str] = field(default_factory=list)
    owners: dict[str, Any] = field(default_factory=dict)
    team_change: dict[str, str] | None = None


def _authorization(error: ProblemError | None) -> dict[str, Any]:
    if error is None:
        return {
            "allowed": True,
            "reason_code": "ok",
            "message_key": "publish.allowed",
            "required_level": None,
        }
    extra = error.extra
    return {
        "allowed": False,
        "reason_code": error.code,
        "message_key": f"reason.{error.code}",
        "required_level": extra.get("required_level"),
    }


async def _owners_status(
    session: AsyncSession, actor: Actor, app: App, manifest: Manifest
) -> dict[str, Any]:
    """What the owner rule of a release request (spec 6.4) still needs, checked up front.

    The release request stops at the first refusal; the share dialog shows
    the missing deputy next to the qualification result instead, so the
    author can fix both in one go (ADR-0060). Only the current deputy's
    display name is returned (the caller is an owner of the app).
    """
    owners = await owner_subs(session, app)
    shared = manifest.spec.visibility.reach is not Reach.PRIVATE
    deputy = owners.get(OwnerRole.DEPUTY)
    name = None
    if deputy is not None:
        name = (
            await session.execute(
                select(PrincipalRecord.display_name).where(
                    PrincipalRecord.tenant_id == app.tenant_id, PrincipalRecord.sub == deputy
                )
            )
        ).scalar_one_or_none()
    return {
        "required": shared,
        "accountable_missing": shared and OwnerRole.ACCOUNTABLE not in owners,
        "deputy_missing": shared and deputy is None,
        "deputy": name if deputy is not None else None,
        "emergency_contact_missing": shared
        and manifest.metadata.criticality.value == "high"
        and not app.emergency_contact,
        "may_choose_deputy": owners.get(OwnerRole.ACCOUNTABLE) == actor.sub,
    }


def _approval(
    route: app_service.ReviewRoute | None,
    requirement: ApprovalRequirement,
    debts: Sequence[Review],
    tier: RiskTier,
    *,
    distinct: bool,
    rejected: bool = False,
) -> dict[str, Any]:
    """The answer to "who approves this, and when" for the preview."""
    entries: list[dict[str, Any]] = [e.to_dict() for e in requirement.entries]
    when, reason, days = "before_use", "required", requirement.days
    if route is None:
        when, entries, days = "none", [], 0
        if tier is RiskTier.G:
            reason = "harmless"
        else:
            reason = "rule" if requirement.mode is ApprovalMode.NONE else "unchanged"
    elif route == "inherited":
        when, reason = "live_first", "owed"
        entries = approval_rules.entries_of(debts[0])
    elif route == "post":
        when = "live_first"
    elif rejected:
        reason = "rejected"
    elif requirement.untrusted is not None:
        reason = requirement.untrusted
    return {
        "when": when,
        "reason": reason,
        "entries": approval_rules.entries_out(entries),
        "days": days,
        "distinct_people": distinct,
        "rules_version": requirement.rules_version,
    }


async def publish_preview(  # noqa: PLR0915 - mirrors the release flow step by step
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, name: str
) -> PublishPreview:
    """What a release request of the draft head would do; writes nothing."""
    state = await draft_state(ctx, session, actor, app_id, name)
    app = state.app
    now = ctx.clock()
    preset = await active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    bundle = Bundle.from_mapping(state.files)
    running = await session.get(Release, app.current_release_id) if app.current_release_id else None
    base = await approval_debt.comparison_base(session, app)
    report = run_checks(
        bundle,
        CheckConfig(
            preset=preset,
            catalog=catalog,
            author=actor.principal,
            previous=await app_service.previous_snapshot(ctx, base),
            running=None if running is None else manifest_from_mapping(running.manifest),
            app_version="preview",
            force_review=app.audit_relevant_forced,
        ),
    )
    report_dict = {k: v for k, v in report.to_dict().items() if k != "sbom"}
    result = PublishPreview(commit_id=state.draft.head_sha, check_report=report_dict)
    manifest = app_service._manifest_of(bundle.files)  # noqa: SLF001
    if manifest is None or report.diff is None:
        result.authorization = _authorization(
            unprocessable("invalid_manifest", "The manifest is missing or invalid.")
        )
        return result
    error: ProblemError | None = None
    try:
        await app_service._authorize_publish(  # noqa: SLF001
            session, actor, app, manifest, catalog, preset, now
        )
        await app_service._check_owners(ctx, session, app, manifest, preset)  # noqa: SLF001
    except ProblemError as exc:
        error = exc
    audience = await audience_size(
        session, actor.tenant, manifest.metadata.team, manifest.spec.visibility
    )
    risk = classify(manifest, catalog, actor.principal, preset=preset, audience_size=audience)
    result.owners = await _owners_status(session, actor, app, manifest)
    if manifest.metadata.team != app.team:
        result.team_change = {"before": app.team, "after": manifest.metadata.team}
    diff = report.diff
    # Sampling is decided at request time; the preview never samples.
    debts = await approval_debt.open_debts(session, app)
    requirement = await approval_rules.requirement_for(
        ctx,
        session,
        app,
        manifest,
        state.draft.head_sha,
        risk,
        preset,
        personal=actor.principal.is_personal_account,
    )
    route, requirement = await app_service.review_route(
        session,
        app,
        release_digest(bundle.files),
        risk,
        requirement,
        preset,
        diff,
        debts,
        now,
    )
    if report.blocked or risk.blocked or error is not None:
        outcome = "blocked"
    elif route == "pre":
        outcome = "review"
    elif route is not None:
        outcome = "post_review"
    else:
        outcome = "auto_promote"
    scopes = sorted(scopes_from_manifest(manifest))
    data_class = catalog.data_class_of_manifest(manifest)
    personal = data_class.value not in {"public", "internal"}
    result.capability_diff = [
        {
            "kind": c.kind.value,
            "op": c.op.value,
            "subject": c.subject,
            "tier": c.tier.value,
            "before": c.before,
            "after": c.after,
        }
        for c in diff.changes
    ]
    result.tier = risk.tier.value
    result.approvers = list(requirement.keys)
    result.approval = _approval(
        route,
        requirement,
        debts,
        risk.tier,
        distinct=risk.tier is RiskTier.K or four_eyes.current(ctx.settings).required,
        # A copy of refused work waits for the same reason as the original (``review_route``).
        rejected=await approval_debt.last_rejection(session, app) is not None
        or await provenance.refused_origin(session, app),
    )
    result.sla_working_days = requirement.days if route == "post" else risk.sla_working_days
    result.review_required = route is not None
    result.outcome = outcome
    # The same rule as the check `manifest.purpose_missing`, or the dialog lets a missing
    # purpose pass and the last step refuses it.
    result.purpose_required = (
        personal or risk.tier >= RiskTier.T
    ) and not manifest.metadata.purpose
    result.retention_required = (
        bool(manifest.spec.store.tables) and personal and manifest.metadata.retention_days is None
    )
    result.forbidden_purpose = risk.works_council is WorksCouncilRoute.FORBIDDEN
    result.works_council = risk.works_council.value
    result.authorization = _authorization(error)
    result.triggers = sorted({t.code.value for t in risk.triggers})
    result.data_sheet = {
        "purpose": manifest.metadata.purpose,
        "retention_days": manifest.metadata.retention_days,
        "data_classes": sorted(
            {
                catalog.class_of(s, manifest).value
                for s in scopes
                if s.kind in {ScopeKind.TOOL, ScopeKind.VIEW, ScopeKind.STORE}
            }
        ),
        "personal_data": personal,
        "reach": manifest.spec.visibility.reach.value,
        "audience_size": audience,
        # A recording goes to a speech model as soon as one is set up.
        "llm_with_data": any(
            (s.kind is ScopeKind.LLM and s.with_data)
            or (s.kind is ScopeKind.MEDIA and s.resource == "speech")
            for s in scopes
        ),
        "export_formats": sorted(s.resource for s in scopes if s.kind is ScopeKind.EXPORT),
        "egress_targets": sorted(s.resource for s in scopes if s.kind is ScopeKind.EGRESS),
        "sources": sorted(
            format_scope(s) for s in scopes if s.kind in {ScopeKind.TOOL, ScopeKind.VIEW}
        ),
    }
    return result


# -- diffs and restore -------------------------------------------------------------------------


def _hunks(before: bytes | None, after: bytes | None) -> tuple[bool, list[dict[str, Any]]]:
    """Unified-diff hunks of two file versions (``binary`` when not UTF-8 text)."""
    try:
        old = (before or b"").decode("utf-8").splitlines()
        new = (after or b"").decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return True, []
    if len(before or b"") + len(after or b"") > _MAX_DIFF_BYTES:
        return True, []
    hunks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in difflib.unified_diff(old, new, lineterm="", n=3):
        if line.startswith(("---", "+++")):
            continue
        if line.startswith("@@"):
            current = {"header": line, "lines": []}
            hunks.append(current)
            continue
        if current is not None:
            current["lines"].append({"op": line[:1] or " ", "text": line[1:]})
    return False, hunks


async def _commit_row(session: AsyncSession, app: App, sha: str) -> Commit:
    row = (
        await session.execute(
            select(Commit).where(
                Commit.tenant_id == app.tenant_id, Commit.app_id == app.id, Commit.sha == sha
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("commit")
    return row


async def commit_diff(
    ctx: AppContext, app: App, session: AsyncSession, sha: str
) -> tuple[str | None, list[dict[str, Any]]]:
    """Per-file changes of commit ``sha`` against its parent (caller authorizes)."""
    row = await _commit_row(session, app, sha)
    base = row.parent_sha
    return base, await changed_files(ctx, app, sha, base)


async def changed_files(
    ctx: AppContext, app: App, sha: str, base: str | None
) -> list[dict[str, Any]]:
    """Per-file changes from commit ``base`` (``None``: nothing) to ``sha`` (caller authorizes)."""
    after = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), sha)
    before: dict[str, bytes] = (
        await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), base) if base else {}
    )
    files: list[dict[str, Any]] = []
    for path in sorted(set(before) | set(after)):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        status = "added" if old is None else "removed" if new is None else "modified"
        binary, hunks = _hunks(old, new)
        files.append({"path": path, "status": status, "binary": binary, "hunks": hunks})
    return files


async def restore_commit(  # noqa: PLR0913 - restore facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    sha: str,
    note: str,
    draft_name: str,
) -> str:
    """Make the files of commit ``sha`` the new head of a draft (history is kept)."""
    app = await _owned_app(session, actor, app_id)
    await _commit_row(session, app, sha)
    draft = await app_service.get_draft(session, app, _draft_name(draft_name))
    target = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), sha)
    head = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), draft.head_sha)
    changes = [FileChange(p, None) for p in sorted(set(head) - set(target))]
    changes += [FileChange(p, c) for p, c in sorted(target.items()) if head.get(p) != c]
    if not changes:
        raise conflict("nothing_to_restore", "The draft already has the files of this commit.")
    new_sha = await app_service.commit_changes(
        ctx,
        session,
        actor,
        app_id,
        draft_name=draft.name,
        parent=draft.head_sha,
        changes=changes,
        message=f"Restore {sha[:12]}: {note}",
        via="ui",
    )
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.COMMIT_RESTORED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"app_id": str(app.id), "commit": new_sha},
        data={"restored": sha, "draft": draft.name},
    )
    return new_sha


def expired(row: Preview, now: datetime) -> bool:
    """True when a preview may no longer be served."""
    return row.expires_at <= now
