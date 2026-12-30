"""Which apps use which papaia Flow workflows, and in which direction.

The links are derived from each release (:mod:`papaia_studio_core.flow_links`)
and joined with the flow egress targets in force, which name the workflow,
the mode and the highest data class. Nothing is kept: a changed release or
target changes the answer the next time it is asked.

No run, no person and no request appears here (ADR-0092: nobody but the
person reads their runs). The answer says what an app *can* send and receive.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, not_found
from papaia_studio_control_plane.models import App, AppOwner, ConfigDocument, Release
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services.apps import _verified_bundle
from papaia_studio_control_plane.services.build_rights import has_build_right
from papaia_studio_control_plane.services.common import get_app, owner_subs
from papaia_studio_core.flow_links import FlowLink, flow_links, serves_flow_steps
from papaia_studio_core.manifest import ManifestError, manifest_from_mapping
from papaia_studio_core.screens import SCREENS_FILE

__all__ = [
    "READERS",
    "AppLinks",
    "TargetInfo",
    "app_links",
    "overview",
]

#: Roles that see the links of every app: administrators, the people who
#: review releases and the readers of compliance.
READERS: Final = (
    Role.PLATFORM_ADMIN,
    Role.CONNECTOR_ADMIN,
    Role.INVENTORY_ADMIN,
    Role.TEAM_REVIEWER,
    Role.DATA_OWNER,
    Role.ISO,
    Role.DPO,
    Role.WORKS_COUNCIL,
    *COMPLIANCE_READERS,
)
#: Apps listed at most in the overview.
_MAX_APPS: Final = 500


@dataclass(frozen=True, slots=True)
class TargetInfo:
    """What a flow egress target in force says about its workflow."""

    workflow: str | None
    mode: str
    max_class: str | None
    signal: str | None


@dataclass(frozen=True, slots=True)
class AppLinks:
    """The links of one release of one app."""

    app: App
    release: Release | None
    links: tuple[FlowLink, ...]
    #: The files of the release were not available; the links come from the manifest alone.
    manifest_only: bool


async def flow_targets(session: AsyncSession, tenant: str) -> dict[str, TargetInfo]:
    """Flow egress targets in force, by target name."""
    rows = (
        await session.execute(
            select(ConfigDocument.name, ConfigDocument.spec).where(
                ConfigDocument.tenant_id == tenant, ConfigDocument.collection == "egress-targets"
            )
        )
    ).all()
    found: dict[str, TargetInfo] = {}
    for name, spec in rows:
        if not isinstance(spec, Mapping) or spec.get("channel") != "flow":
            continue
        target = str(spec.get("target") or name)
        found[target] = TargetInfo(
            workflow=_text(spec.get("workflow")),
            mode=str(spec.get("mode") or "start"),
            max_class=_text(spec.get("max_class")),
            signal=_text(spec.get("signal")),
        )
    return found


def _text(value: Any) -> str | None:
    return str(value) if isinstance(value, str) and value else None


def _bundle(ctx: AppContext, release: Release) -> dict[str, bytes] | None:
    try:
        return _verified_bundle(ctx, release.tenant_id, release.digest)
    except ProblemError:
        return None


async def _links_of(ctx: AppContext, app: App, release: Release | None) -> AppLinks:
    if release is None:
        return AppLinks(app, None, (), manifest_only=False)
    try:
        manifest = manifest_from_mapping(release.manifest)
    except ManifestError:
        return AppLinks(app, release, (), manifest_only=True)
    files = await asyncio.to_thread(_bundle, ctx, release)
    links = flow_links(
        manifest,
        None if files is None else files.get(SCREENS_FILE),
        serves_steps=serves_flow_steps(files),
    )
    return AppLinks(app, release, tuple(links), manifest_only=files is None)


async def _may_read(session: AsyncSession, actor: Actor, app: App) -> bool:
    if actor.has_role(*READERS):
        return True
    return actor.sub in (await owner_subs(session, app)).values()


async def app_links(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    release_id: uuid.UUID | None = None,
) -> AppLinks:
    """Links of the release in force, or of ``release_id`` (the one under review)."""
    app = await get_app(session, actor.tenant, app_id)
    if not await _may_read(session, actor, app):
        # Like every other app route: an app one may not see does not exist.
        raise not_found("app")
    wanted = release_id or app.current_release_id
    release = None
    if wanted is not None:
        release = (
            await session.execute(
                select(Release).where(
                    Release.tenant_id == actor.tenant,
                    Release.app_id == app.id,
                    Release.id == wanted,
                )
            )
        ).scalar_one_or_none()
        if release is None and release_id is not None:
            raise not_found("release")
    return await _links_of(ctx, app, release)


async def overview(ctx: AppContext, session: AsyncSession, actor: Actor) -> list[AppLinks]:
    """Links of the release in force of every app the caller may see.

    Administrators, reviewers and compliance readers see every app; a person
    with the build right sees the apps they own. Apps without a link are left out.
    """
    query = (
        select(App, Release)
        .join(Release, Release.id == App.current_release_id)
        .where(App.tenant_id == actor.tenant, Release.tenant_id == actor.tenant)
        .order_by(App.slug)
        .limit(_MAX_APPS)
    )
    if not actor.has_role(*READERS):
        if not await has_build_right(ctx, session, actor):
            raise ProblemError(403, "role_required", "Your roles do not allow this action.")
        owned = select(AppOwner.app_id).where(
            AppOwner.tenant_id == actor.tenant, AppOwner.sub == actor.sub
        )
        query = query.where(App.id.in_(owned))
    rows: Sequence[tuple[App, Release]] = [
        (app, release) for app, release in (await session.execute(query)).all()
    ]
    result = [await _links_of(ctx, app, release) for app, release in rows]
    return [item for item in result if item.links]
