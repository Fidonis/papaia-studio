"""Server-side author workflows of the CLI.

``push``, ``pull``, ``diff``, ``restore``, ``log``, ``drafts``,
``versions``, the rollback preview and the review preview behind
``request-review``. Each function takes an :class:`~papaia_studio_cli.api.ApiClient`
and returns plain data; rendering lives in :mod:`papaia_studio_cli.main`.
Authorisation is the server's job (qualification, ownership, admin roles,
four-eyes); the CLI never decides on its own that something is allowed.

Publishing and rolling back are not here on purpose: making a version live
is always a human click in the console (spec principle 8), and the gateway
refuses those routes for command-line tokens (ADR-0022). The control
plane's release request can promote automatically when the capability diff
is empty, so the CLI must not call it at all. ``request-review`` therefore
computes the same capability diff locally, shows it, and hands the person a
console link where they submit the request themselves.
"""

from __future__ import annotations

import difflib
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote, urlencode

from papaia_studio_cli.api import (
    DEFAULT_DRAFT,
    ApiClient,
    AppRef,
    Commit,
    Draft,
    FileChange,
    Release,
)
from papaia_studio_cli.errors import EXIT_NEGATIVE, ApiError, CliError
from papaia_studio_core.checks import Bundle, CheckConfig, CheckReport, run_checks
from papaia_studio_core.checks.bundle import normalize_bundle_path
from papaia_studio_core.checks.pipeline import snapshot_from_bundle
from papaia_studio_core.diff import ReleaseSnapshot
from papaia_studio_core.manifest import (
    MANIFEST_FILENAME,
    Manifest,
    ManifestError,
    load_manifest,
    manifest_from_mapping,
)

__all__ = [
    "SOURCE_CLI",
    "ChangeStatus",
    "FileDiff",
    "PushResult",
    "ReviewPreview",
    "RollbackPlan",
    "changes_between",
    "console_link",
    "diff_commits",
    "diff_local",
    "manifest_of",
    "plan_rollback",
    "pull_draft",
    "push_bundle",
    "resolve_app",
    "restore_commit",
    "review_preview",
    "rollback_link",
    "write_files",
]

SOURCE_CLI: Final = "cli"
_MAX_TEXT_DIFF_BYTES: Final = 512 * 1024
_MAX_MESSAGE_CHARS: Final = 2000

RemoteReader = Callable[[Sequence[str]], Awaitable[Mapping[str, bytes]]]


class ChangeStatus(StrEnum):
    """How a file differs between two states."""

    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"


@dataclass(frozen=True, slots=True)
class FileDiff:
    """One changed file; ``patch`` is a unified diff for text files, else ``None``."""

    path: str
    status: ChangeStatus
    patch: str | None

    def to_dict(self) -> dict[str, Any]:
        """JSON form for ``--json`` output."""
        return {"path": self.path, "status": self.status.value, "patch": self.patch}


@dataclass(frozen=True, slots=True)
class PushResult:
    """What a push created."""

    app: AppRef
    draft: str
    commit: str | None
    created_app: bool
    created_draft: bool
    changes: tuple[FileDiff, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """JSON form for ``--json`` output."""
        return {
            "app": {"id": self.app.id, "slug": self.app.slug},
            "draft": self.draft,
            "commit": self.commit,
            "created_app": self.created_app,
            "created_draft": self.created_draft,
            "changes": [{"path": c.path, "status": c.status.value} for c in self.changes],
        }


@dataclass(frozen=True, slots=True)
class RollbackPlan:
    """The live release and the one that becomes live after a rollback."""

    current: Release
    target: Release


@dataclass(frozen=True, slots=True)
class ReviewPreview:
    """What a review request for a draft would contain, computed locally."""

    app: AppRef
    draft: Draft
    report: CheckReport
    base_release: Release | None
    link: str
    changes: list[dict[str, Any]] = field(default_factory=list)
    #: The server's tier and blocking verdict (tenant catalog and preset);
    #: ``None`` when the server preview was not available.
    server_tier: str | None = None
    server_blocked: bool | None = None

    @property
    def risk_tier(self) -> str | None:
        """The server's tier when known, else the local estimate."""
        if self.server_tier is not None:
            return self.server_tier
        return self.report.risk.tier.value if self.report.risk is not None else None

    @property
    def blocked(self) -> bool:
        """Blocked locally or on the server."""
        return self.report.blocked or bool(self.server_blocked)

    def to_dict(self) -> dict[str, Any]:
        """JSON form for ``--json`` output."""
        report = self.report
        return {
            "app": {"id": self.app.id, "slug": self.app.slug},
            "draft": self.draft.name,
            "commit": self.draft.head_sha,
            "base_release": self.base_release.number if self.base_release else None,
            "blocked": self.blocked,
            "risk_tier": self.risk_tier,
            "risk_tier_source": "server" if self.server_tier is not None else "local",
            "review_required": report.diff.requires_review if report.diff is not None else True,
            "capability_changes": self.changes,
            "console_url": self.link,
            "published": False,
        }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def manifest_of(files: Mapping[str, bytes]) -> Manifest:
    """Parse the manifest of a bundle or fail with guidance."""
    raw = files.get(MANIFEST_FILENAME)
    if raw is None:
        raise CliError(
            f"No {MANIFEST_FILENAME} found. Run the command inside an app directory.",
            code="manifest_missing",
        )
    try:
        return load_manifest(raw.decode("utf-8"))
    except (ManifestError, UnicodeDecodeError) as exc:
        raise CliError(
            f"{MANIFEST_FILENAME} is not valid. Run 'papaia-studio check' for details.",
            EXIT_NEGATIVE,
            code="invalid_manifest",
        ) from exc


async def resolve_app(api: ApiClient, slug: str) -> AppRef:
    """The caller's app with ``slug`` or a plain-language error."""
    app = await api.find_app(slug)
    if app is None:
        raise CliError(
            "This app does not exist on the server yet, or you are not one of its owners. "
            "Push it first with 'papaia-studio push'.",
            EXIT_NEGATIVE,
            code="app_not_found",
        )
    return app


def _message(text: str) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        raise CliError("Describe the change in a short message (-m).", EXIT_NEGATIVE)
    return cleaned[:_MAX_MESSAGE_CHARS]


def _text(content: bytes) -> list[str] | None:
    if len(content) > _MAX_TEXT_DIFF_BYTES or b"\0" in content:
        return None
    try:
        return content.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return None


def _patch(path: str, old: bytes | None, new: bytes | None) -> str | None:
    before = _text(old) if old is not None else []
    after = _text(new) if new is not None else []
    if before is None or after is None:
        return None
    lines = difflib.unified_diff(
        before,
        after,
        fromfile=f"a/{path}" if old is not None else "/dev/null",
        tofile=f"b/{path}" if new is not None else "/dev/null",
    )
    return "".join(line if line.endswith("\n") else line + "\n" for line in lines)


def _file_diffs(old: Mapping[str, bytes], new: Mapping[str, bytes]) -> list[FileDiff]:
    result: list[FileDiff] = []
    for path in sorted(set(old) | set(new)):
        before, after = old.get(path), new.get(path)
        if before == after:
            continue
        if before is None:
            status = ChangeStatus.ADDED
        elif after is None:
            status = ChangeStatus.DELETED
        else:
            status = ChangeStatus.MODIFIED
        result.append(FileDiff(path, status, _patch(path, before, after)))
    return result


async def changes_between(
    local: Mapping[str, bytes], remote_sizes: Mapping[str, int], read_remote: RemoteReader
) -> tuple[list[FileChange], dict[str, bytes]]:
    """Minimal change set turning the remote state into ``local``.

    The control plane lists paths with sizes only. Files whose size differs
    are changed for certain; files of equal size are fetched and compared,
    so an unchanged file never produces a commit entry. Returns the changes
    and the remote contents that were fetched (for diffs).
    """
    same_size = [p for p, c in local.items() if remote_sizes.get(p) == len(c)]
    fetched = dict(await read_remote(same_size)) if same_size else {}
    changes = [
        FileChange(path, content)
        for path, content in sorted(local.items())
        if path not in remote_sizes or fetched.get(path) != content
    ]
    changes.extend(FileChange(path, None) for path in sorted(set(remote_sizes) - set(local)))
    return changes, fetched


def rollback_link(server: str, app: AppRef) -> str:
    """Console page where an owner rolls the live release back (with a fresh sign-in)."""
    return f"{server.rstrip('/')}/apps/{quote(app.id, safe='')}/versions?action=rollback"


def console_link(server: str, app: AppRef, draft: str) -> str:
    """Console page where the signed-in person reviews and requests publishing."""
    query = urlencode({"draft": draft, "action": "request-publish"})
    return f"{server.rstrip('/')}/build/{quote(app.id, safe='')}?{query}"


# ---------------------------------------------------------------------------
# push / pull
# ---------------------------------------------------------------------------
async def push_bundle(
    api: ApiClient,
    files: Mapping[str, bytes],
    report: CheckReport,
    *,
    message: str,
    draft: str = DEFAULT_DRAFT,
) -> PushResult:
    """Upload checked bundle files as a commit to ``draft`` (created when missing).

    A bundle with blocking findings is not pushed: the server would refuse to
    release it anyway, and pushing secrets into an immutable history cannot
    be undone.
    """
    if report.blocked:
        raise CliError(
            "The app has blocking findings and was not pushed. Run 'papaia-studio check' and fix "
            "them first.",
            EXIT_NEGATIVE,
            code="checks_blocked",
        )
    note = _message(message)
    manifest = manifest_of(files)
    meta = manifest.metadata
    app = await api.find_app(meta.slug)
    if app is None:
        app = await api.create_app(
            slug=meta.slug,
            name=meta.name,
            team=meta.team,
            description=meta.description,
            files=files if draft == DEFAULT_DRAFT else None,
            via=SOURCE_CLI,
        )
        if draft == DEFAULT_DRAFT:
            head = await api.get_draft(app.id, DEFAULT_DRAFT)
            added = tuple(FileDiff(p, ChangeStatus.ADDED, None) for p in sorted(files))
            return PushResult(app, draft, head.head_sha, True, False, added)
        created_app = True
    else:
        created_app = False
    drafts = {d.name: d for d in await api.list_drafts(app.id)}
    created_draft = draft not in drafts
    head = drafts.get(draft) or await api.create_draft(app.id, draft)
    sizes = await api.list_files(app.id, head.head_sha)
    changes, _ = await changes_between(
        files, sizes, lambda paths: api.read_files(app.id, head.head_sha, paths)
    )
    if not changes:
        return PushResult(app, draft, head.head_sha, created_app, created_draft)
    commit = await api.commit(
        app.id, draft=draft, parent=head.head_sha, message=note, changes=changes, via=SOURCE_CLI
    )
    summary = tuple(
        FileDiff(
            c.path,
            ChangeStatus.DELETED
            if c.content is None
            else ChangeStatus.MODIFIED
            if c.path in sizes
            else ChangeStatus.ADDED,
            None,
        )
        for c in changes
    )
    return PushResult(app, draft, commit.sha, created_app, created_draft, summary)


async def pull_draft(
    api: ApiClient, slug: str, draft: str = DEFAULT_DRAFT
) -> tuple[AppRef, Draft, dict[str, bytes]]:
    """All files at the head of a draft."""
    app = await resolve_app(api, slug)
    head = await api.get_draft(app.id, draft)
    return app, head, await api.snapshot(app.id, head.head_sha)


def write_files(target: Path, files: Mapping[str, bytes], *, overwrite: bool) -> list[Path]:
    """Write pulled files below ``target``; paths are re-validated, symlinks refused.

    Paths come from the server, so each one is normalised again and must stay
    inside ``target``; an existing symbolic link on the way is never followed.
    """
    root = target.resolve()
    if root.exists() and any(root.iterdir()) and not overwrite:
        raise CliError(
            f"{target} is not empty. Choose an empty directory or pass --force.",
            EXIT_NEGATIVE,
            code="target_not_empty",
        )
    written: list[Path] = []
    for rel, content in sorted(files.items()):
        safe = normalize_bundle_path(rel)
        if safe is None:
            raise CliError("The server sent a file with an invalid path; nothing more written.")
        path = root / safe
        for parent in [*reversed(path.relative_to(root).parents)][1:]:
            if (root / parent).is_symlink():
                raise CliError(f"{root / parent} is a symbolic link; refusing to write into it.")
        if path.is_symlink():
            raise CliError(f"{path} is a symbolic link; refusing to overwrite it.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        written.append(path)
    return written


# ---------------------------------------------------------------------------
# diff / restore / history
# ---------------------------------------------------------------------------
async def diff_local(
    api: ApiClient, files: Mapping[str, bytes], draft: str = DEFAULT_DRAFT
) -> tuple[AppRef, Draft, list[FileDiff]]:
    """Differences between the local directory and the head of ``draft``."""
    app = await resolve_app(api, manifest_of(files).metadata.slug)
    head = await api.get_draft(app.id, draft)
    sizes = await api.list_files(app.id, head.head_sha)
    changes, fetched = await changes_between(
        files, sizes, lambda paths: api.read_files(app.id, head.head_sha, paths)
    )
    missing = [c.path for c in changes if c.path in sizes and c.path not in fetched]
    remote = dict(fetched)
    remote.update(await api.read_files(app.id, head.head_sha, missing) if missing else {})
    touched = {c.path for c in changes}
    old = {p: remote[p] for p in touched if p in remote}
    new = {p: files[p] for p in touched if p in files}
    return app, head, _file_diffs(old, new)


async def diff_commits(api: ApiClient, app: AppRef, old_sha: str, new_sha: str) -> list[FileDiff]:
    """Differences between two commits of an app."""
    return _file_diffs(await api.snapshot(app.id, old_sha), await api.snapshot(app.id, new_sha))


async def restore_commit(
    api: ApiClient, app: AppRef, sha: str, *, draft: str = DEFAULT_DRAFT, message: str | None = None
) -> tuple[Commit | None, list[FileDiff]]:
    """Make ``draft`` look like commit ``sha`` again, as a new commit on top.

    History is never rewritten: the restore is an ordinary commit by the
    caller, so the review sees it like any other change.
    """
    head = await api.get_draft(app.id, draft)
    target = await api.snapshot(app.id, sha)
    current = await api.snapshot(app.id, head.head_sha)
    diffs = _file_diffs(current, target)
    if not diffs:
        return None, []
    changes = [FileChange(d.path, target.get(d.path)) for d in diffs]
    commit = await api.commit(
        app.id,
        draft=draft,
        parent=head.head_sha,
        message=_message(message or f"Restore state of commit {sha[:12]}"),
        changes=changes,
        via=SOURCE_CLI,
    )
    return commit, diffs


# ---------------------------------------------------------------------------
# releases
# ---------------------------------------------------------------------------
async def plan_rollback(api: ApiClient, slug: str) -> tuple[AppRef, RollbackPlan]:
    """The live release and the earlier approved release a rollback returns to.

    Mirrors the control plane's rule (highest promoted, approved release
    below the current number) so the person sees which version would become
    live. The rollback itself is a console action: it changes what every user
    runs, so it needs a recent interactive sign-in (ADR-0022).
    """
    app = await resolve_app(api, slug)
    releases = await api.list_releases(app.id, app.current_release_id)
    current = next((r for r in releases if r.current), None)
    if current is None:
        raise CliError("This app has no live release yet.", EXIT_NEGATIVE, code="no_release")
    target = next(
        (
            r
            for r in releases
            if r.number < current.number and r.status == "approved" and r.promoted_at
        ),
        None,
    )
    if target is None:
        raise CliError(
            "There is no earlier approved release to return to.",
            EXIT_NEGATIVE,
            code="no_rollback_target",
        )
    return app, RollbackPlan(current, target)


def _snapshot(files: Mapping[str, bytes], manifest: Manifest) -> ReleaseSnapshot:
    return snapshot_from_bundle(Bundle.from_mapping(files), manifest)


async def review_preview(
    api: ApiClient, server: str, slug: str, draft: str = DEFAULT_DRAFT
) -> ReviewPreview:
    """Capability diff and risk tier of ``draft`` against the live release.

    Uses the same core pipeline as the control plane. The server's own
    computation (with the tenant's catalog and preset) is authoritative and
    shown in the console before the person submits the request.
    """
    app = await resolve_app(api, slug)
    head = await api.get_draft(app.id, draft)
    files = await api.snapshot(app.id, head.head_sha)
    previous: ReleaseSnapshot | None = None
    base: Release | None = None
    if app.current_release_id:
        detail = await api.get_release(app.id, app.current_release_id)
        base = detail.release
        try:
            old_manifest = manifest_from_mapping(dict(detail.manifest))
        except ManifestError:
            old_manifest = None
        if old_manifest is not None:
            old_files = await api.snapshot(app.id, base.commit_sha)
            previous = _snapshot(old_files, old_manifest)
    report = run_checks(Bundle.from_mapping(files), CheckConfig(previous=previous))
    changes = [
        {
            "kind": c.kind.value,
            "op": c.op.value,
            "subject": c.subject,
            "tier": c.tier.value,
        }
        for c in (report.diff.changes if report.diff is not None else ())
    ]
    server_tier: str | None = None
    server_blocked: bool | None = None
    try:
        verdict = await api.publish_preview(app.id, draft)
    except (ApiError, CliError):
        # Older servers or missing rights: fall back to the local estimate,
        # which treats unknown tools and views as the highest class.
        verdict = {}
    tier = verdict.get("tier")
    if isinstance(tier, str):
        server_tier = tier
    check_report = verdict.get("check_report")
    if isinstance(check_report, dict) and isinstance(check_report.get("blocked"), bool):
        server_blocked = check_report["blocked"]
    return ReviewPreview(
        app,
        head,
        report,
        base,
        console_link(server, app, draft),
        changes,
        server_tier=server_tier,
        server_blocked=server_blocked,
    )
