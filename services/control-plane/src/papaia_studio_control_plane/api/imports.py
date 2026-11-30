"""``/api/v1/apps:import`` and draft imports with guided fixes (M5, ADR-0038).

Uploads are ``multipart/form-data``: one ``archive`` (a ``.zip``) or repeated
``files`` parts whose filename is the relative path. The service layer
(:mod:`papaia_studio_control_plane.services.imports`) applies the limits, the
commit and the checks; this module only maps form fields and responses.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile, status
from pydantic import Field

from papaia_studio_control_plane.api.schemas import AppOut, Input, Output
from papaia_studio_control_plane.api.schemas_console import CheckFindingOut, CheckReportOut
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.services import imports as service

router = APIRouter(prefix="/apps", tags=["builder"])

#: The archive limit of the contract; checked again (and exactly) by the core reader.
_MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
_MAX_UPLOAD_BYTES = 25 * 1024 * 1024


class FixHintOut(Output):
    """One proposed fix; ``patch`` is a unified diff for automatic fixes."""

    id: str
    code: str
    file: str | None
    line: int | None
    kind: Literal["auto", "guided"]
    title_key: str
    explain_key: str
    patch: str | None
    #: Vendored files an automatic fix adds (not spelled out in ``patch``).
    adds_files: list[str] = Field(default_factory=list)
    #: Example code for a guided fix.
    snippet: str | None = None


class ImportResultOut(Output):
    """Result of an upload or of applying fixes."""

    import_id: uuid.UUID
    commit_sha: str
    files_added: int
    files_replaced: int
    files_removed: int
    manifest_generated: bool
    entry: str
    report: CheckReportOut
    fixes: list[FixHintOut]
    #: The created app (``POST /apps:import`` only).
    app: AppOut | None = None
    #: Draft the commit landed on, so a client can apply fixes without a lookup.
    draft: str


class ApplyFixesIn(Input):
    """Fix ids from the report of the upload."""

    fix_ids: Annotated[
        list[Annotated[str, Field(max_length=600)]], Field(min_length=1, max_length=200)
    ]
    message: Annotated[str, Field(max_length=500)] | None = None


async def _upload(archive: UploadFile | None, files: list[UploadFile] | None) -> service.Upload:
    """Read the parts with an early stop; the core reader enforces the exact limits."""
    if archive is not None and files:
        raise ProblemError(
            422, "import_payload_invalid", "Send either one 'archive' or 'files', not both."
        )
    if archive is not None:
        data = await archive.read(_MAX_ARCHIVE_BYTES + 1)
        if len(data) > _MAX_ARCHIVE_BYTES:
            raise ProblemError(
                413, "import_too_large", "The upload is larger than 10 MiB compressed."
            )
        return service.Upload(archive=data)
    parts: list[tuple[str, bytes]] = []
    total = 0
    for part in files or []:
        content = await part.read(_MAX_UPLOAD_BYTES + 1 - total)
        total += len(content)
        if total > _MAX_UPLOAD_BYTES:
            raise ProblemError(413, "import_too_large", "The upload is larger than 25 MiB.")
        parts.append((part.filename or "", content))
    return service.Upload(files=tuple(parts))


def _out(outcome: service.ImportOutcome, *, with_app: bool, draft: str) -> ImportResultOut:
    report = outcome.report
    return ImportResultOut(
        import_id=outcome.import_id,
        commit_sha=outcome.commit_sha,
        files_added=outcome.files_added,
        files_replaced=outcome.files_replaced,
        files_removed=outcome.files_removed,
        manifest_generated=outcome.manifest_generated,
        entry=outcome.entry,
        report=CheckReportOut(
            blocked=bool(report.get("blocked")),
            counts=dict(report.get("counts") or {}),
            findings=[CheckFindingOut.model_validate(f) for f in report.get("findings") or []],
        ),
        fixes=[FixHintOut.model_validate(h.to_dict()) for h in outcome.fixes],
        app=AppOut.model_validate(outcome.app) if with_app else None,
        draft=draft,
    )


@router.post(
    ":import",
    response_model=ImportResultOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a private app from a ZIP archive or a folder",
)
async def import_app(  # noqa: PLR0913 - form fields
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    name: Annotated[str, Form(min_length=3, max_length=120)],
    team: Annotated[str, Form(min_length=1, max_length=120)],
    purpose: Annotated[str | None, Form(max_length=500)] = None,
    archive: Annotated[UploadFile | None, File()] = None,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> ImportResultOut:
    """The upload becomes the first commit of a new private app; checks run, nothing is released."""
    outcome = await service.import_new_app(
        ctx,
        session,
        actor,
        name=name.strip(),
        team=team.strip(),
        purpose=(purpose or "").strip() or None,
        upload=await _upload(archive, files),
    )
    return _out(outcome, with_app=True, draft="main")


@router.post(
    "/{app_id}/drafts/{draft}:import",
    response_model=ImportResultOut,
    status_code=status.HTTP_201_CREATED,
    summary="Import a ZIP archive or a folder into a draft",
)
async def import_draft(  # noqa: PLR0913 - path and form fields
    app_id: uuid.UUID,
    draft: str,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    mode: Annotated[Literal["replace", "merge"], Form()] = "replace",
    message: Annotated[str | None, Form(max_length=500)] = None,
    archive: Annotated[UploadFile | None, File()] = None,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> ImportResultOut:
    """Owners only; ``replace`` removes files missing from the upload, ``merge`` keeps them."""
    outcome = await service.import_into_draft(
        ctx,
        session,
        actor,
        app_id,
        draft,
        mode=mode,
        message=message,
        upload=await _upload(archive, files),
    )
    return _out(outcome, with_app=False, draft=service.resolve_draft(draft))


@router.post(
    "/{app_id}/drafts/{draft}/imports/{import_id}:apply-fixes",
    response_model=ImportResultOut,
    status_code=status.HTTP_201_CREATED,
    summary="Apply chosen automatic fixes of an upload as a new commit",
)
async def apply_fixes(  # noqa: PLR0913 - path and body
    app_id: uuid.UUID,
    draft: str,
    import_id: uuid.UUID,
    body: ApplyFixesIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ImportResultOut:
    """The draft must still be at the upload's commit (409 ``draft_moved`` otherwise)."""
    outcome = await service.apply_import_fixes(
        ctx,
        session,
        actor,
        app_id,
        draft,
        import_id,
        fix_ids=body.fix_ids,
        message=body.message,
    )
    return _out(outcome, with_app=False, draft=service.resolve_draft(draft))
