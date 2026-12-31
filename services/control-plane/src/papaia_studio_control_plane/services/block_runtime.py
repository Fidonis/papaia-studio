"""The block runtime of an app's draft and release, and bringing the current one in (ADR-0119).

An app keeps the copy of the block runtime it was built with. :func:`runtime_of`
compares the draft and the running release with the runtime this release ships
(:mod:`papaia_studio_core.block_runtime`); :func:`apply_upgrade` puts the current
runtime into the draft as one ordinary commit, runs the check pipeline on the
result and answers with the report. Nothing goes live: the draft is submitted
and reviewed like every other change, and a released app keeps running its
reviewed version until a new release is approved.

The state of a commit never changes while this process runs (a commit is
immutable, and so is the list of vetted builds of a release), so it is cached by
commit; the inventory list reads only commits it has not seen before.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, not_found
from papaia_studio_control_plane.gitstore import FileChange
from papaia_studio_control_plane.models import App, Draft, Release
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_control_plane.services import imports as import_service
from papaia_studio_control_plane.services.common import get_app, owner_subs
from papaia_studio_core.block_runtime import (
    RuntimeState,
    RuntimeStatus,
    RuntimeUpgradeError,
    changes_since,
    runtime_state,
    upgrade,
)

__all__ = [
    "AppRuntime",
    "OutdatedApp",
    "UpgradeOutcome",
    "apply_upgrade",
    "outdated_apps",
    "runtime_of",
]

#: Who sees an app's runtime besides its owners: the people who review it.
_READERS: Final = (
    Role.PLATFORM_ADMIN,
    Role.INVENTORY_ADMIN,
    Role.AUDITOR,
    Role.TEAM_REVIEWER,
    Role.DATA_OWNER,
    Role.ISO,
    Role.DPO,
    Role.WORKS_COUNCIL,
)
_CACHE_MAX: Final = 4096
_cache: OrderedDict[tuple[str, str, str], RuntimeState] = OrderedDict()


async def state_at(ctx: AppContext, app: App, sha: str) -> RuntimeState:
    """The runtime of one commit of ``app`` (cached by commit)."""
    key = (app.tenant_id, str(app.id), sha)
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit
    files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), sha)
    state = runtime_state(files)
    _cache[key] = state
    while len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return state


@dataclass(frozen=True, slots=True)
class AppRuntime:
    """The runtime of the draft and of the running release, and what an upgrade brings."""

    draft: RuntimeState
    draft_commit: str
    release: RuntimeState | None
    release_number: int | None
    changes: tuple[tuple[str, tuple[str, ...]], ...]
    may_upgrade: bool


def _changes(*states: RuntimeState | None) -> tuple[tuple[str, tuple[str, ...]], ...]:
    outdated = [s for s in states if s is not None and s.status is RuntimeStatus.OUTDATED]
    if not outdated:
        return ()
    versions = [s.version for s in outdated if s.version is not None]
    oldest = min(versions, key=lambda v: tuple(int(p) for p in v.split("."))) if versions else None
    return tuple(changes_since(oldest))


async def runtime_of(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID
) -> AppRuntime:
    """Owners and reviewers; others get 404 as for every app they cannot see."""
    app = await get_app(session, actor.tenant, app_id)
    owners = await owner_subs(session, app)
    owner = actor.sub in owners.values()
    if not owner and not actor.has_role(*_READERS):
        raise not_found("app")
    draft = await app_service.get_draft(session, app, app_service.DEFAULT_DRAFT)
    draft_state = await state_at(ctx, app, draft.head_sha)
    release = await session.get(Release, app.current_release_id) if app.current_release_id else None
    release_state = None if release is None else await state_at(ctx, app, release.commit_sha)
    return AppRuntime(
        draft=draft_state,
        draft_commit=draft.head_sha,
        release=release_state,
        release_number=None if release is None else release.number,
        changes=_changes(draft_state, release_state),
        may_upgrade=owner and draft_state.upgradable,
    )


@dataclass(frozen=True, slots=True)
class UpgradeOutcome:
    """The commit with the current runtime and the check report of the draft after it."""

    commit_sha: str
    before: RuntimeState
    after: RuntimeState
    files_added: int
    files_replaced: int
    files_removed: int
    report: dict[str, Any]


def _diff(old: dict[str, bytes], new: dict[str, bytes]) -> list[FileChange]:
    changed = [FileChange(p, new[p]) for p in sorted(new) if old.get(p) != new[p]]
    return changed + [FileChange(p, None) for p in sorted(old) if p not in new]


async def apply_upgrade(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID
) -> UpgradeOutcome:
    """Bring the current runtime into the draft as one commit (owners only); every check runs."""
    app = await get_app(session, actor.tenant, app_id)
    await app_service._ensure_owner(session, actor, app)  # noqa: SLF001 - same package
    draft = await app_service.get_draft(session, app, app_service.DEFAULT_DRAFT)
    files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), draft.head_sha)
    before = runtime_state(files)
    try:
        new = upgrade(files)
    except RuntimeUpgradeError as exc:
        raise ProblemError(409, exc.code, exc.detail) from exc
    changes = _diff(files, new)
    origin = before.version or "an earlier version"
    message = (
        f"Upgrade the block runtime from {origin} ({before.build or 'earlier build'}) "
        f"to {before.current_version} ({before.current_build})"
    )
    sha = await app_service.commit_changes(
        ctx,
        session,
        actor,
        app.id,
        draft_name=draft.name,
        parent=draft.head_sha,
        changes=changes,
        message=message,
        via="ui",
    )
    _report, report = await import_service._report(ctx, session, actor, app, new)  # noqa: SLF001 - same package
    added = sum(1 for c in changes if c.content is not None and c.path not in files)
    removed = sum(1 for c in changes if c.content is None)
    return UpgradeOutcome(
        commit_sha=sha,
        before=before,
        after=runtime_state(new),
        files_added=added,
        files_replaced=len(changes) - added - removed,
        files_removed=removed,
        report=report,
    )


@dataclass(frozen=True, slots=True)
class OutdatedApp:
    """An app whose draft or running release has an earlier vetted runtime."""

    app: App
    draft: RuntimeState
    release: RuntimeState | None
    release_number: int | None


async def outdated_apps(ctx: AppContext, session: AsyncSession, tenant: str) -> list[OutdatedApp]:
    """Every app of ``tenant`` with an outdated runtime in its draft or its running release."""
    rows = (
        await session.execute(
            select(App, Draft)
            .join(Draft, (Draft.app_id == App.id) & (Draft.tenant_id == App.tenant_id))
            .where(App.tenant_id == tenant, Draft.name == app_service.DEFAULT_DRAFT)
            .order_by(App.name)
        )
    ).all()
    result: list[OutdatedApp] = []
    for app, draft in rows:
        try:
            draft_state = await state_at(ctx, app, draft.head_sha)
            release = (
                await session.get(Release, app.current_release_id)
                if app.current_release_id
                else None
            )
            release_state = (
                None if release is None else await state_at(ctx, app, release.commit_sha)
            )
        except Exception:  # noqa: BLE001, S112 - one unreadable repository must not hide the rest
            continue
        if draft_state.upgradable or (release_state is not None and release_state.upgradable):
            result.append(
                OutdatedApp(app, draft_state, release_state, release.number if release else None)
            )
    return result
