"""ZIP and folder imports with a check report and guided fixes (M5, ADR-0038).

People who build an app with a chat assistant end up with a folder or a
single HTML file. This module turns such an upload into an ordinary commit:

* the archive or file set is read by :mod:`papaia_studio_core.importing`, the
  same code the CLI uses, so both refuse the same hostile uploads (zip bombs,
  path tricks, case duplicates) with the same problem codes;
* the result is committed like every other change (``via = "upload"``, author
  = caller, owner check, bundle limits, edit authorization); nothing is
  released, the normal publish flow still applies;
* every check of the pipeline runs on the new head, and the core fix engine
  proposes fixes for the findings. Automatic fixes are only applied when the
  author picks them (``:apply-fixes``), as a further commit, because a
  server that rewrites code on its own would hide what changed.

The import row (``bundle_imports``) keeps the archive digest, the file count
and the proposed fix ids, never file contents or names: it exists so a later
``:apply-fixes`` can verify that the draft is still at the commit the fixes
were proposed for. Rows are purged after 30 days by the jobs runner.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import unicodedata
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, conflict, not_found, unprocessable
from papaia_studio_control_plane.gitstore import FileChange
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, BundleImport, Release
from papaia_studio_control_plane.services import approval_debt
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.common import get_app
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.checks import Bundle, CheckConfig, CheckReport, run_checks
from papaia_studio_core.checks.findings import CheckCode, Finding
from papaia_studio_core.checks.fixes import FixError, FixHint, apply_fixes, propose_fixes
from papaia_studio_core.importing import (
    ImportRefusedError,
    ManifestDefaults,
    PreparedImport,
    UploadedFiles,
    prepare_import,
    read_archive,
    read_files,
)
from papaia_studio_core.manifest import MANIFEST_FILENAME, manifest_from_mapping
from papaia_studio_core.vetted import DirectoryVendorStore, VendorStore

__all__ = [
    "IMPORT_RETENTION_DAYS",
    "ImportOutcome",
    "Upload",
    "apply_import_fixes",
    "resolve_draft",
    "import_into_draft",
    "import_new_app",
    "purge_imports",
    "slug_from_name",
]

#: Import rows are only needed while the author works through the fixes.
IMPORT_RETENTION_DAYS: Final = 30
_VIA: Final = "upload"
_CURRENT = "current"
#: Too-large uploads are 413 like the bundle limit; the other refusals are 422.
_STATUS: Final[Mapping[str, int]] = {"import_too_large": 413}
_SLUG_MAX: Final = 40
_SLUG_SUFFIX: Final = 6

_REFUSAL_DETAIL: Final[Mapping[str, str]] = {
    "import_too_large": "The upload is larger than 10 MiB compressed or 25 MiB unpacked.",
    "import_too_many_files": "The upload has more than 500 files.",
    "import_compression_ratio": "A file in the archive is compressed suspiciously strongly.",
    "import_path_invalid": (
        "The upload contains a path that is not allowed (absolute, '..', links, devices, "
        "encrypted entries) or is not a readable ZIP archive."
    ),
    "import_duplicate_path": "Two files in the upload have the same name apart from case.",
}


@dataclass(frozen=True, slots=True)
class Upload:
    """What the client sent: one ZIP archive or files with relative paths."""

    archive: bytes | None = None
    files: tuple[tuple[str, bytes], ...] = ()

    @property
    def digest(self) -> str:
        """SHA-256 of the upload (archive bytes, or the sorted file set)."""
        if self.archive is not None:
            return hashlib.sha256(self.archive).hexdigest()
        h = hashlib.sha256()
        for path, content in sorted(self.files):
            h.update(path.encode("utf-8") + b"\0" + hashlib.sha256(content).digest())
        return h.hexdigest()


@dataclass(frozen=True, slots=True)
class ImportOutcome:
    """Everything ``ImportResultOut`` reports (plus the app for ``apps:import``)."""

    import_id: uuid.UUID
    commit_sha: str
    files_added: int
    files_replaced: int
    files_removed: int
    manifest_generated: bool
    entry: str
    report: dict[str, Any]
    fixes: tuple[FixHint, ...]
    app: App


def _read(upload: Upload) -> UploadedFiles:
    if (upload.archive is None) == (not upload.files):
        raise unprocessable(
            "import_payload_invalid", "Send either one 'archive' or one or more 'files'."
        )
    try:
        if upload.archive is not None:
            return read_archive(upload.archive)
        return read_files(upload.files)
    except ImportRefusedError as exc:
        raise ProblemError(
            _STATUS.get(exc.code, 422), exc.code, _REFUSAL_DETAIL.get(exc.code, exc.detail)
        ) from exc


def _vendor_store(ctx: AppContext) -> VendorStore | None:
    """Vetted library copies for the CDN fix; without them the fix stays guided."""
    root = ctx.settings.vendor_libs_dir
    return DirectoryVendorStore(root) if root is not None and root.is_dir() else None


def slug_from_name(name: str, suffix: str) -> str:
    """A manifest slug for an app created from an upload (the form has no slug field).

    The suffix keeps two uploads with the same name apart; it is random, so
    slugs do not reveal how many apps exist.
    """
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "app"
    base = base[: _SLUG_MAX - _SLUG_SUFFIX - 1].strip("-") or "app"
    return f"{base}-{suffix}"


async def _report(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app: App,
    files: Mapping[str, bytes],
    extra: Sequence[Finding] = (),
) -> tuple[CheckReport, dict[str, Any]]:
    """Run the whole pipeline on ``files`` and add the import's own info findings."""
    preset = await active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    running = await session.get(Release, app.current_release_id) if app.current_release_id else None
    base = await approval_debt.comparison_base(session, app)
    report = run_checks(
        Bundle.from_mapping(files),
        CheckConfig(
            preset=preset,
            catalog=catalog,
            author=actor.principal,
            previous=await app_service.previous_snapshot(ctx, base),
            running=None if running is None else manifest_from_mapping(running.manifest),
            app_version="import",
        ),
    )
    if extra:
        report = CheckReport.build(
            (*report.findings, *extra),
            sbom=report.sbom,
            risk=report.risk,
            diff=report.diff,
            bundle_digest=report.bundle_digest,
        )
    as_dict = {k: v for k, v in report.to_dict().items() if k != "sbom"}
    return report, as_dict


def _defaults(app: App, purpose: str | None = None) -> ManifestDefaults:
    return ManifestDefaults(slug=app.slug, name=app.name[:120], team=app.team, purpose=purpose)


async def _record(  # noqa: PLR0913 - one parameter per import fact
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app: App,
    *,
    draft: str,
    sha: str,
    digest: str,
    files: Mapping[str, bytes],
    counts: tuple[int, int, int],
    extra: Sequence[Finding],
    trail_data: Mapping[str, Any],
) -> tuple[BundleImport, CheckReport, dict[str, Any], tuple[FixHint, ...]]:
    report, report_dict = await _report(ctx, session, actor, app, files, extra)
    fixes = propose_fixes(
        Bundle.from_mapping(files),
        report,
        vendor_store=_vendor_store(ctx),
        manifest_defaults=_defaults(app),
    )
    row = BundleImport(
        id=uuid.uuid4(),
        tenant_id=app.tenant_id,
        app_id=app.id,
        draft=draft,
        commit_sha=sha,
        created_by=actor.sub,
        archive_sha256=digest,
        file_count=len(files),
        fixes=[hint.id for hint in fixes],
    )
    session.add(row)
    added, replaced, removed = counts
    # File counts and the digest only: file names can carry personal data.
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.DRAFT_IMPORTED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"app_id": str(app.id), "draft": draft},
        data={
            "commit": sha,
            "archive_sha256": digest,
            "files_added": added,
            "files_replaced": replaced,
            "files_removed": removed,
            **trail_data,
        },
    )
    await session.flush()
    return row, report, report_dict, fixes


async def import_new_app(  # noqa: PLR0913 - form fields
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    name: str,
    team: str,
    purpose: str | None,
    upload: Upload,
    slug: str | None = None,
    trail_data: Mapping[str, Any] | None = None,
) -> ImportOutcome:
    """``POST /apps:import``: a new private app whose first commit is the upload.

    ``slug`` and ``trail_data`` are set by the app catalog (ADR-0116), which
    writes the slug into the bundle's manifest before the import.
    """
    uploaded = _read(upload)
    slug = slug or slug_from_name(name, uuid.uuid4().hex[:_SLUG_SUFFIX])
    prepared = prepare_import(
        uploaded, ManifestDefaults(slug=slug, name=name, team=team, purpose=purpose)
    )
    app = await app_service.create_app(
        ctx,
        session,
        actor,
        app_service.NewApp(
            slug=slug,
            name=name,
            team=team,
            description=purpose or "",
            files=prepared.files,
            via=_VIA,
        ),
    )
    draft = await app_service.get_draft(session, app, app_service.DEFAULT_DRAFT)
    row, _report_obj, report, fixes = await _record(
        ctx,
        session,
        actor,
        app,
        draft=draft.name,
        sha=draft.head_sha,
        digest=upload.digest,
        files=prepared.files,
        counts=(len(prepared.files), 0, 0),
        extra=prepared.findings,
        trail_data={
            "mode": "new_app",
            "manifest_generated": prepared.manifest_generated,
            **(trail_data or {}),
        },
    )
    return ImportOutcome(
        import_id=row.id,
        commit_sha=draft.head_sha,
        files_added=len(prepared.files),
        files_replaced=0,
        files_removed=0,
        manifest_generated=prepared.manifest_generated,
        entry=prepared.entry,
        report=report,
        fixes=fixes,
        app=app,
    )


def _keep_existing_manifest(
    prepared: PreparedImport, current: Mapping[str, bytes]
) -> PreparedImport:
    """An upload into an existing draft keeps the draft's manifest when it has none.

    A generated manifest would reset reach and permissions to "private, no
    data" and silently drop what the owners declared; the existing manifest
    is the better default and the check report shows if it no longer fits.
    """
    if not prepared.manifest_generated or MANIFEST_FILENAME not in current:
        return prepared
    files = dict(prepared.files)
    files[MANIFEST_FILENAME] = current[MANIFEST_FILENAME]
    findings = tuple(
        f for f in prepared.findings if f.code is not CheckCode.IMPORT_MANIFEST_GENERATED
    )
    return PreparedImport(dict(sorted(files.items())), prepared.entry, False, findings)


def _changes(
    current: Mapping[str, bytes], new: Mapping[str, bytes], mode: Literal["replace", "merge"]
) -> tuple[list[FileChange], tuple[int, int, int]]:
    changes: list[FileChange] = []
    added = replaced = removed = 0
    for path, content in sorted(new.items()):
        if path not in current:
            added += 1
        elif current[path] != content:
            replaced += 1
        else:
            continue
        changes.append(FileChange(path, content))
    if mode == "replace":
        for path in sorted(set(current) - set(new)):
            changes.append(FileChange(path, None))
            removed += 1
    return changes, (added, replaced, removed)


def resolve_draft(name: str) -> str:
    """``current`` is the console's name of the ``main`` draft."""
    return app_service.DEFAULT_DRAFT if name == _CURRENT else name


async def import_into_draft(  # noqa: PLR0913 - path and form fields
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    draft_name: str,
    *,
    mode: Literal["replace", "merge"],
    message: str | None,
    upload: Upload,
    trail_data: Mapping[str, Any] | None = None,
) -> ImportOutcome:
    """``POST /apps/{id}/drafts/{draft}:import``: the upload as a commit on the draft."""
    app = await get_app(session, actor.tenant, app_id)
    await app_service._ensure_owner(session, actor, app)  # noqa: SLF001 - same package
    draft = await app_service.get_draft(session, app, resolve_draft(draft_name))
    uploaded = _read(upload)
    current = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), draft.head_sha)
    prepared = _keep_existing_manifest(prepare_import(uploaded, _defaults(app)), current)
    changes, counts = _changes(current, prepared.files, mode)
    if not changes:
        raise conflict("import_no_changes", "The upload is identical to the draft.")
    sha = await app_service.commit_changes(
        ctx,
        session,
        actor,
        app.id,
        draft_name=draft.name,
        parent=draft.head_sha,
        changes=changes,
        message=(message or f"Upload ({mode})")[:500],
        via=_VIA,
    )
    files = dict(current)
    for change in changes:
        if change.content is None:
            files.pop(change.path, None)
        else:
            files[change.path] = change.content
    row, _report_obj, report, fixes = await _record(
        ctx,
        session,
        actor,
        app,
        draft=draft.name,
        sha=sha,
        digest=upload.digest,
        files=files,
        counts=counts,
        extra=prepared.findings,
        trail_data={
            "mode": mode,
            "manifest_generated": prepared.manifest_generated,
            **(trail_data or {}),
        },
    )
    added, replaced, removed = counts
    return ImportOutcome(
        import_id=row.id,
        commit_sha=sha,
        files_added=added,
        files_replaced=replaced,
        files_removed=removed,
        manifest_generated=prepared.manifest_generated,
        entry=prepared.entry,
        report=report,
        fixes=fixes,
        app=app,
    )


async def apply_import_fixes(  # noqa: PLR0913 - path and body fields
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    draft_name: str,
    import_id: uuid.UUID,
    *,
    fix_ids: Sequence[str],
    message: str | None,
) -> ImportOutcome:
    """``:apply-fixes``: the chosen automatic fixes as one commit, then a fresh report.

    Fixes are tied to the commit they were proposed for. When the draft moved
    on in the meantime, the line numbers and patches no longer describe the
    files, so the request is refused (409) instead of guessing.
    """
    app = await get_app(session, actor.tenant, app_id)
    await app_service._ensure_owner(session, actor, app)  # noqa: SLF001 - same package
    draft = await app_service.get_draft(session, app, resolve_draft(draft_name))
    row = (
        await session.execute(
            select(BundleImport).where(
                BundleImport.tenant_id == actor.tenant,
                BundleImport.app_id == app.id,
                BundleImport.id == import_id,
                BundleImport.draft == draft.name,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("import")
    if draft.head_sha != row.commit_sha:
        raise conflict("draft_moved", "The draft changed since the upload; upload again.")
    unknown = sorted(set(fix_ids) - set(row.fixes))
    if unknown or not fix_ids:
        raise unprocessable(
            "fix_not_available", "Choose fixes from the report of this upload.", fix_ids=unknown
        )
    current = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), draft.head_sha)
    try:
        fixed = apply_fixes(
            Bundle.from_mapping(current),
            list(fix_ids),
            vendor_store=_vendor_store(ctx),
            manifest_defaults=_defaults(app),
        )
    except FixError as exc:
        raise unprocessable(
            "fix_not_available", "One of the chosen fixes cannot be applied automatically."
        ) from exc
    changes, counts = _changes(current, dict(fixed.files), "replace")
    if not changes:
        raise conflict("import_no_changes", "The chosen fixes change nothing.")
    sha = await app_service.commit_changes(
        ctx,
        session,
        actor,
        app.id,
        draft_name=draft.name,
        parent=draft.head_sha,
        changes=changes,
        message=(message or "Apply automatic fixes")[:500],
        via=_VIA,
    )
    new_row, _report_obj, report, fixes = await _record(
        ctx,
        session,
        actor,
        app,
        draft=draft.name,
        sha=sha,
        digest=row.archive_sha256,
        files=dict(fixed.files),
        counts=counts,
        extra=(),
        trail_data={"mode": "fixes", "fixes_applied": len(fix_ids)},
    )
    added, replaced, removed = counts
    entry = _entry_of(dict(fixed.files))
    return ImportOutcome(
        import_id=new_row.id,
        commit_sha=sha,
        files_added=added,
        files_replaced=replaced,
        files_removed=removed,
        manifest_generated=False,
        entry=entry,
        report=report,
        fixes=fixes,
        app=app,
    )


def _entry_of(files: Mapping[str, bytes]) -> str:
    manifest = app_service._manifest_of(files)  # noqa: SLF001 - same package
    return manifest.spec.entry if manifest is not None else "index.html"


async def purge_imports(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Jobs runner: drop import rows older than :data:`IMPORT_RETENTION_DAYS`."""
    del ctx  # same signature as every job
    cutoff = now - timedelta(days=IMPORT_RETENTION_DAYS)
    result = await session.execute(delete(BundleImport).where(BundleImport.created_at < cutoff))
    return int(getattr(result, "rowcount", 0) or 0)
