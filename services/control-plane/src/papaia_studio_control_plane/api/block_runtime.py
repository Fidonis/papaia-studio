"""``/api/v1``: the block runtime of an app and bringing the current one in (ADR-0119).

The service layer (:mod:`papaia_studio_control_plane.services.block_runtime`)
compares, commits and checks; this module only maps requests and responses.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, status

from papaia_studio_control_plane.api.schemas import Output
from papaia_studio_control_plane.api.schemas_console import CheckFindingOut, CheckReportOut
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import block_runtime as service
from papaia_studio_core.block_runtime import RuntimeState, current_build

app_router = APIRouter(prefix="/apps", tags=["builder"])
router = APIRouter(tags=["inventory"])

_INVENTORY_READERS = (*COMPLIANCE_READERS, Role.INVENTORY_ADMIN, Role.PLATFORM_ADMIN, Role.HELPDESK)


class BlockRuntimeStateOut(Output):
    """The runtime of one version of an app.

    ``status``: ``current`` (the runtime this release ships), ``outdated`` (an earlier
    vetted runtime), ``unknown`` (code in the runtime folders that matches no vetted
    build) or ``none`` (the app carries no runtime).
    """

    status: Literal["none", "current", "outdated", "unknown"]
    version: str | None
    build: str | None
    #: Runtime files an upgrade would add, replace or remove.
    changed: list[str]


class BlockRuntimeChangesOut(Output):
    """Change lines of the runtime for one version (``Unreleased``: not yet in a version)."""

    version: str
    lines: list[str]


class BlockRuntimeOut(Output):
    """The runtime of the draft and of the running release compared with the current one."""

    current_version: str
    current_build: str
    draft_commit: str
    draft: BlockRuntimeStateOut
    release_number: int | None
    release: BlockRuntimeStateOut | None
    changes: list[BlockRuntimeChangesOut]
    #: The caller owns the app and the draft has an outdated runtime.
    may_upgrade: bool


class BlockRuntimeUpgradeOut(Output):
    """The draft commit with the current runtime and the check report after it."""

    commit_sha: str
    draft: str
    before: BlockRuntimeStateOut
    after: BlockRuntimeStateOut
    files_added: int
    files_replaced: int
    files_removed: int
    report: CheckReportOut


class BlockRuntimeAppOut(Output):
    """An app whose draft or running release has an outdated runtime."""

    app_id: uuid.UUID
    name: str
    slug: str
    team: str
    draft: BlockRuntimeStateOut
    release_number: int | None
    release: BlockRuntimeStateOut | None


class BlockRuntimeInventoryOut(Output):
    """Apps with an outdated runtime, and the runtime this release ships."""

    current_version: str
    current_build: str
    apps: list[BlockRuntimeAppOut]


def _state(state: RuntimeState) -> BlockRuntimeStateOut:
    return BlockRuntimeStateOut(
        status=state.status.value,
        version=state.version,
        build=state.build,
        changed=list(state.changed),
    )


@app_router.get(
    "/{app_id}/block-runtime",
    response_model=BlockRuntimeOut,
    summary="The block runtime of the draft and of the running release",
)
async def block_runtime(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> BlockRuntimeOut:
    """Owners and reviewers; 404 for apps the caller cannot see."""
    found = await service.runtime_of(ctx, session, actor, app_id)
    return BlockRuntimeOut(
        current_version=found.draft.current_version,
        current_build=found.draft.current_build,
        draft_commit=found.draft_commit,
        draft=_state(found.draft),
        release_number=found.release_number,
        release=None if found.release is None else _state(found.release),
        changes=[
            BlockRuntimeChangesOut(version=version, lines=list(lines))
            for version, lines in found.changes
        ],
        may_upgrade=found.may_upgrade,
    )


@app_router.post(
    "/{app_id}/block-runtime:upgrade",
    response_model=BlockRuntimeUpgradeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Bring the current block runtime into the draft as one commit",
)
async def upgrade_block_runtime(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> BlockRuntimeUpgradeOut:
    """Owners only; the app's own files stay, every check runs, nothing goes live.

    409 ``block_runtime_current``, ``block_runtime_none`` or ``block_runtime_unknown``
    when the draft has no outdated runtime to replace.
    """
    outcome = await service.apply_upgrade(ctx, session, actor, app_id)
    report = outcome.report
    return BlockRuntimeUpgradeOut(
        commit_sha=outcome.commit_sha,
        draft="main",
        before=_state(outcome.before),
        after=_state(outcome.after),
        files_added=outcome.files_added,
        files_replaced=outcome.files_replaced,
        files_removed=outcome.files_removed,
        report=CheckReportOut(
            blocked=bool(report.get("blocked")),
            counts=dict(report.get("counts") or {}),
            findings=[CheckFindingOut.model_validate(f) for f in report.get("findings") or []],
        ),
    )


@router.get(
    "/inventory/block-runtime",
    response_model=BlockRuntimeInventoryOut,
    summary="Apps whose draft or running release has an outdated block runtime",
)
async def outdated_block_runtimes(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> BlockRuntimeInventoryOut:
    """Inventory readers and administrators."""
    actor.require_role(*_INVENTORY_READERS)
    rows = await service.outdated_apps(ctx, session, actor.tenant)
    current = current_build()
    return BlockRuntimeInventoryOut(
        current_version=current.version,
        current_build=current.id,
        apps=[
            BlockRuntimeAppOut(
                app_id=row.app.id,
                name=row.app.name,
                slug=row.app.slug,
                team=row.app.team,
                draft=_state(row.draft),
                release_number=row.release_number,
                release=None if row.release is None else _state(row.release),
            )
            for row in rows
        ],
    )
