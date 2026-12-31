"""Ready-made apps from app catalogs, taken over as private drafts (ADR-0116).

Sources of catalogs:

* the catalog that ships with Studio (``papaia_studio_core.app_catalog``);
* https catalogs the platform administrators configured as documents of the
  collection ``app-catalogs`` (four eyes, like clearances; ADR-0023). This
  release keeps and lists them but does not fetch them yet: they show the
  problem ``catalog_remote_not_supported``.

Taking an app over (:func:`install`) never runs anything of the catalog before
the normal checks: the bundle is pinned by its SHA-256 in the index, read under
the upload limits, compared with the requirements its card shows, given the new
app's slug, name and team, and imported through
:func:`papaia_studio_control_plane.services.imports.import_new_app` as the first
commit of a private draft (``via = "upload"``). Every check runs on it, and the
person adapts, shares and submits it as usual. Where it came from is kept in
``app_catalog_origins``.

An update (:func:`apply_update`) is a further commit on the draft through the
same import, shown with its diff; nothing is applied on its own.

A bundle that carries an earlier vetted block runtime gets the current one before
it is imported, so taking over and updating always bring the runtime of this
release (ADR-0119). Whether an app is "adapted" is judged on its own files: the
runtime folders are the platform's, and bringing the current runtime in is no
adaptation.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, not_found
from papaia_studio_control_plane.models import App, AppCatalogOrigin, AppOwner
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_control_plane.services import configdocs
from papaia_studio_control_plane.services import imports as import_service
from papaia_studio_control_plane.services.common import get_app
from papaia_studio_core.app_catalog import (
    BUILTIN_CATALOG_ID,
    AppEntry,
    CatalogError,
    CatalogIndex,
    CatalogLimits,
    builtin_bundle,
    builtin_index,
    check_requirements,
    parse_version,
    rewrite_manifest,
    verify_bundle,
)
from papaia_studio_core.block_runtime import RUNTIME_PREFIXES, runtime_state, upgrade
from papaia_studio_core.importing import ImportRefusedError, read_archive
from papaia_studio_core.manifest import MANIFEST_FILENAME

__all__ = [
    "COLLECTION",
    "AppCatalogSourceSpec",
    "CatalogListing",
    "CatalogState",
    "Origin",
    "apply_update",
    "install",
    "list_catalogs",
    "origin_of",
]

#: Configuration collection of the catalog sources (ADR-0023, four eyes).
COLLECTION: Final = "app-catalogs"
_LIMITS: Final = CatalogLimits()
#: Who sees where an app came from besides its owners: the people who review it.
_ORIGIN_READERS: Final = (
    Role.PLATFORM_ADMIN,
    Role.INVENTORY_ADMIN,
    Role.AUDITOR,
    Role.TEAM_REVIEWER,
    Role.DATA_OWNER,
    Role.ISO,
    Role.DPO,
    Role.WORKS_COUNCIL,
)
_STATUS: Final[Mapping[str, int]] = {
    "catalog_too_large": 413,
    "catalog_remote_not_supported": 409,
    "catalog_hash_mismatch": 422,
}


class AppCatalogSourceSpec(BaseModel):
    """A catalog source: the https address of its ``index.json`` and a title."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    url: Annotated[str, Field(min_length=12, max_length=500)]
    title: Annotated[str, Field(min_length=1, max_length=120)]

    @field_validator("url")
    @classmethod
    def _https(cls, value: str) -> str:
        parts = urlsplit(value)
        # Only https, no credentials in the address, no fragment; the index is a file.
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("the catalog address must start with https://")
        if parts.username or parts.password or parts.fragment:
            raise ValueError("the catalog address must not carry credentials or a fragment")
        if not parts.path.endswith("/index.json"):
            raise ValueError("the catalog address must name its index.json")
        return value


@dataclass(frozen=True, slots=True)
class _Source:
    key: str
    kind: Literal["builtin", "remote"]
    title: str
    url: str | None


async def _sources(session: AsyncSession, tenant: str) -> list[_Source]:
    docs = await configdocs.list_documents(session, tenant, COLLECTION)
    remote = [
        _Source(doc.name, "remote", str(doc.spec.get("title", doc.name)), str(doc.spec["url"]))
        for doc in docs
        if "url" in doc.spec
    ]
    return [_Source(BUILTIN_CATALOG_ID, "builtin", "", None), *remote]


async def _index(source: _Source) -> CatalogIndex:
    if source.kind == "builtin":
        return builtin_index()
    # Fetching remote catalogs follows in a later release (ADR-0116); a configured
    # source is listed with this problem instead of pretending to work.
    raise CatalogError("catalog_remote_not_supported", "Remote catalogs are not fetched yet.")


async def _bundle(source: _Source, entry: AppEntry) -> bytes:
    if source.kind != "builtin":
        raise CatalogError("catalog_remote_not_supported", "Remote catalogs are not fetched yet.")
    data = builtin_bundle(entry)
    verify_bundle(data, entry, _LIMITS)
    return data


def _problem(exc: CatalogError | ImportRefusedError) -> ProblemError:
    status = _STATUS.get(exc.code, 422)
    return ProblemError(status, exc.code, exc.detail)


@dataclass(frozen=True, slots=True)
class TakenOver:
    """An app of the caller that came from a catalog entry."""

    app_id: uuid.UUID
    app_name: str
    version: str


@dataclass(frozen=True, slots=True)
class CatalogState:
    """One catalog as the caller sees it."""

    key: str
    kind: Literal["builtin", "remote"]
    id: str | None
    name: str
    publisher: str | None
    available: bool
    problem: str | None
    apps: tuple[tuple[AppEntry, tuple[TakenOver, ...]], ...]


@dataclass(frozen=True, slots=True)
class CatalogListing:
    """Every source with its apps."""

    catalogs: tuple[CatalogState, ...]


async def _own_origins(session: AsyncSession, actor: Actor) -> list[tuple[AppCatalogOrigin, App]]:
    rows = await session.execute(
        select(AppCatalogOrigin, App)
        .join(App, App.id == AppCatalogOrigin.app_id)
        .join(AppOwner, AppOwner.app_id == App.id)
        .where(AppCatalogOrigin.tenant_id == actor.tenant, AppOwner.sub == actor.sub)
        .order_by(App.name)
    )
    return [(origin, app) for origin, app in rows.all()]


async def list_catalogs(ctx: AppContext, session: AsyncSession, actor: Actor) -> CatalogListing:
    """Every catalog with its apps and the caller's apps taken over from them."""
    del ctx
    origins = await _own_origins(session, actor)
    states: list[CatalogState] = []
    for source in await _sources(session, actor.tenant):
        try:
            index = await _index(source)
        except CatalogError as exc:
            states.append(
                CatalogState(source.key, source.kind, None, source.title, None, False, exc.code, ())
            )
            continue
        apps = tuple(
            (
                entry,
                tuple(
                    TakenOver(app.id, app.name, origin.version)
                    for origin, app in origins
                    if origin.catalog_id == index.id and origin.entry_id == entry.id
                ),
            )
            for entry in index.apps
        )
        states.append(
            CatalogState(
                source.key,
                source.kind,
                index.id,
                index.name,
                index.publisher,
                True,
                None,
                apps,
            )
        )
    return CatalogListing(tuple(states))


async def _find(
    session: AsyncSession, tenant: str, catalog_id: str, entry_id: str
) -> tuple[_Source, CatalogIndex, AppEntry]:
    for source in await _sources(session, tenant):
        if source.key != catalog_id:
            continue
        try:
            index = await _index(source)
        except CatalogError as exc:
            raise _problem(exc) from exc
        entry = index.app(entry_id)
        if entry is None:
            break
        return source, index, entry
    raise not_found("catalog app")


def _bundle_files(data: bytes, entry: AppEntry) -> dict[str, bytes]:
    try:
        files = dict(read_archive(data).files)
        check_requirements(files, entry)
    except (CatalogError, ImportRefusedError) as exc:
        raise _problem(exc) from exc
    # A catalog built with an earlier runtime still brings the current one (ADR-0119).
    return upgrade(files) if runtime_state(files).upgradable else files


def _own_files(files: Mapping[str, bytes]) -> dict[str, bytes]:
    """The app's files without the block runtime and the SDK (the platform's code)."""
    return {p: content for p, content in files.items() if not p.startswith(RUNTIME_PREFIXES)}


def _origin_label(index: CatalogIndex, entry: AppEntry) -> str:
    return f"{index.name}, {entry.id} {entry.version}"


async def install(  # noqa: PLR0913 - path and body fields
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    catalog_id: str,
    entry_id: str,
    *,
    team: str,
    name: str | None,
) -> tuple[import_service.ImportOutcome, AppCatalogOrigin]:
    """Take an app over as a new private draft of the caller (see the module docstring)."""
    source, index, entry = await _find(session, actor.tenant, catalog_id, entry_id)
    try:
        data = await _bundle(source, entry)
    except CatalogError as exc:
        raise _problem(exc) from exc
    files = _bundle_files(data, entry)
    title = (name or entry.name).strip()[:120]
    slug = import_service.slug_from_name(title, uuid.uuid4().hex[:6])
    files = rewrite_manifest(
        files, slug=slug, name=title, team=team, origin=_origin_label(index, entry)
    )
    outcome = await import_service.import_new_app(
        ctx,
        session,
        actor,
        name=title,
        team=team,
        purpose=entry.summary[:500],
        upload=import_service.Upload(files=tuple(sorted(files.items()))),
        slug=slug,
        trail_data=_trail(source.key, entry),
    )
    origin = AppCatalogOrigin(
        tenant_id=actor.tenant,
        app_id=outcome.app.id,
        catalog_id=source.key,
        catalog_name=index.name,
        entry_id=entry.id,
        version=entry.version,
        bundle_sha256=entry.sha256,
        base_commit=outcome.commit_sha,
        installed_by=actor.sub,
        updated_at=ctx.clock(),
    )
    session.add(origin)
    await session.flush()
    return outcome, origin


def _trail(catalog: str, entry: AppEntry) -> dict[str, Any]:
    return {
        "catalog": catalog,
        "catalog_app": entry.id,
        "catalog_version": entry.version,
        "catalog_sha256": entry.sha256,
    }


@dataclass(frozen=True, slots=True)
class Origin:
    """Where an app came from, and whether a version still has the catalog's files."""

    catalog_id: str
    catalog_name: str
    entry_id: str
    version: str
    bundle_sha256: str
    base_commit: str
    modified: bool
    latest_version: str | None
    update_available: bool


async def _origin_row(session: AsyncSession, tenant: str, app_id: uuid.UUID) -> AppCatalogOrigin:
    row = (
        await session.execute(
            select(AppCatalogOrigin).where(
                AppCatalogOrigin.tenant_id == tenant, AppCatalogOrigin.app_id == app_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("catalog origin")
    return row


async def _may_read(session: AsyncSession, actor: Actor, app: App) -> None:
    if actor.has_role(*_ORIGIN_READERS):
        return
    await app_service._ensure_owner(session, actor, app)  # noqa: SLF001 - same package


async def _latest(session: AsyncSession, tenant: str, row: AppCatalogOrigin) -> AppEntry | None:
    for source in await _sources(session, tenant):
        if source.key == row.catalog_id:
            try:
                return (await _index(source)).app(row.entry_id)
            except CatalogError:
                return None
    return None


async def origin_of(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    commit: str | None,
) -> Origin:
    """The app's origin; ``modified`` compares ``commit`` (default: the draft) with the base."""
    app = await get_app(session, actor.tenant, app_id)
    await _may_read(session, actor, app)
    row = await _origin_row(session, actor.tenant, app.id)
    if commit is None:
        draft = await app_service.get_draft(session, app, app_service.DEFAULT_DRAFT)
        commit = draft.head_sha
    modified = commit != row.base_commit
    if modified:
        try:
            current, base = await asyncio.gather(
                asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), commit),
                asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), row.base_commit),
            )
        except Exception as exc:  # noqa: BLE001 - an unknown commit of this app is not found
            raise not_found("commit") from exc
        modified = _own_files(current) != _own_files(base)
    latest = await _latest(session, actor.tenant, row)
    newer = latest is not None and parse_version(latest.version) > parse_version(row.version)
    return Origin(
        catalog_id=row.catalog_id,
        catalog_name=row.catalog_name,
        entry_id=row.entry_id,
        version=row.version,
        bundle_sha256=row.bundle_sha256,
        base_commit=row.base_commit,
        modified=modified,
        latest_version=None if latest is None else latest.version,
        update_available=newer,
    )


def _keep_identity(new: Mapping[str, bytes], current: Mapping[str, bytes]) -> dict[str, bytes]:
    """The update's manifest with the app's own metadata and reach.

    An update brings new screens, permissions and tables; who the app is (slug,
    name, team, purpose) and whom it is shared with stay as the owners set them.
    The check report shows whether the new permissions fit.
    """
    files = dict(new)
    try:
        mine = yaml.safe_load(current[MANIFEST_FILENAME].decode("utf-8"))
        theirs = yaml.safe_load(new[MANIFEST_FILENAME].decode("utf-8"))
    except (KeyError, UnicodeDecodeError, yaml.YAMLError):
        return files
    if not isinstance(mine, dict) or not isinstance(theirs, dict):
        return files
    theirs["metadata"] = mine.get("metadata", theirs.get("metadata"))
    spec_mine = mine.get("spec")
    spec_theirs = theirs.get("spec")
    if isinstance(spec_mine, dict) and isinstance(spec_theirs, dict) and "visibility" in spec_mine:
        spec_theirs["visibility"] = spec_mine["visibility"]
    text = "# Updated from the app catalog.\n" + yaml.safe_dump(
        theirs, sort_keys=False, allow_unicode=True
    )
    files[MANIFEST_FILENAME] = text.encode("utf-8")
    return files


async def apply_update(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID
) -> tuple[import_service.ImportOutcome, AppCatalogOrigin]:
    """Bring the catalog's newer version into the draft as one commit (owners only)."""
    app = await get_app(session, actor.tenant, app_id)
    await app_service._ensure_owner(session, actor, app)  # noqa: SLF001 - same package
    row = await _origin_row(session, actor.tenant, app.id)
    source, index, entry = await _find(session, actor.tenant, row.catalog_id, row.entry_id)
    if parse_version(entry.version) <= parse_version(row.version):
        raise ProblemError(409, "catalog_no_update", "The catalog has no newer version.")
    try:
        data = await _bundle(source, entry)
    except CatalogError as exc:
        raise _problem(exc) from exc
    files = _bundle_files(data, entry)
    draft = await app_service.get_draft(session, app, app_service.DEFAULT_DRAFT)
    current = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), draft.head_sha)
    files = _keep_identity(files, current)
    outcome = await import_service.import_into_draft(
        ctx,
        session,
        actor,
        app.id,
        app_service.DEFAULT_DRAFT,
        mode="replace",
        message=f"Update from the app catalog: {entry.id} {row.version} -> {entry.version}",
        upload=import_service.Upload(files=tuple(sorted(files.items()))),
        trail_data=_trail(source.key, entry),
    )
    row.version = entry.version
    row.bundle_sha256 = entry.sha256
    row.catalog_name = index.name
    row.base_commit = outcome.commit_sha
    row.updated_at = ctx.clock()
    await session.flush()
    return outcome, row
