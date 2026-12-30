"""``/api/v1/app-catalog``: ready-made apps from catalogs (ADR-0116).

The service layer (:mod:`papaia_studio_control_plane.services.app_catalog`)
pins, reads and imports the bundles; this module only maps requests and
responses. Taking an app over answers like an upload (``ImportResultOut``)
plus the recorded origin.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, status
from pydantic import Field

from papaia_studio_control_plane.api.imports import ImportResultOut, _out
from papaia_studio_control_plane.api.schemas import Input, Output
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.models import AppCatalogOrigin
from papaia_studio_control_plane.services import app_catalog as service
from papaia_studio_core.app_catalog import AppEntry, parse_version

router = APIRouter(prefix="/app-catalog", tags=["builder"])
app_router = APIRouter(prefix="/apps", tags=["builder"])

CatalogKey = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$")]
EntryId = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")]


class AppCatalogRequirementsOut(Output):
    """What an app needs from the platform (derived from its manifest)."""

    connectors: dict[str, list[str]]
    views: list[str]
    flow: list[str]
    models: list[str]
    egress: list[str]
    data_classes: list[str]
    personal_data: bool
    media: list[str]
    exports: list[str]


class AppCatalogTakenOverOut(Output):
    """An app of the caller taken over from this entry."""

    app_id: uuid.UUID
    app_name: str
    version: str
    update_available: bool


class AppCatalogEntryOut(Output):
    """One app of a catalog."""

    id: str
    name: str
    summary: str
    description: str
    vendor: str
    version: str
    categories: list[str]
    icon: str | None
    sha256: str
    size: int
    requires: AppCatalogRequirementsOut
    taken_over: list[AppCatalogTakenOverOut]


class AppCatalogOut(Output):
    """One catalog source; ``available`` is false when its index cannot be read."""

    key: str
    kind: Literal["builtin", "remote"]
    id: str | None
    name: str
    publisher: str | None
    available: bool
    problem: str | None
    apps: list[AppCatalogEntryOut]


class AppCatalogListOut(Output):
    """Every catalog source with its apps."""

    catalogs: list[AppCatalogOut]


class AppCatalogInstallIn(Input):
    """The team the new app belongs to and, optionally, another name."""

    team: Annotated[str, Field(min_length=1, max_length=120)]
    name: Annotated[str, Field(min_length=3, max_length=120)] | None = None


class AppCatalogOriginOut(Output):
    """Where an app came from; ``modified`` refers to the asked commit (default: the draft)."""

    catalog_id: str
    catalog_name: str
    entry_id: str
    version: str
    bundle_sha256: str
    base_commit: str
    modified: bool
    latest_version: str | None
    update_available: bool


class AppCatalogImportOut(ImportResultOut):
    """Result of taking an app over or of an update, with the recorded origin."""

    origin: AppCatalogOriginOut


def _requirements(entry: AppEntry) -> AppCatalogRequirementsOut:
    r = entry.requires
    return AppCatalogRequirementsOut(
        connectors={k: list(v) for k, v in r.connectors.items()},
        views=list(r.views),
        flow=list(r.flow),
        models=list(r.models),
        egress=list(r.egress),
        data_classes=[c.value for c in r.data_classes],
        personal_data=r.personal_data,
        media=list(r.media),
        exports=list(r.exports),
    )


def _newer(entry: AppEntry, version: str) -> bool:
    try:
        return parse_version(entry.version) > parse_version(version)
    except ValueError:
        return False


@router.get("", response_model=AppCatalogListOut, summary="Catalogs and their apps")
async def list_catalogs(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> AppCatalogListOut:
    """Every catalog source; a remote catalog that cannot be read is listed with its problem."""
    listing = await service.list_catalogs(ctx, session, actor)
    return AppCatalogListOut(
        catalogs=[
            AppCatalogOut(
                key=c.key,
                kind=c.kind,
                id=c.id,
                name=c.name,
                publisher=c.publisher,
                available=c.available,
                problem=c.problem,
                apps=[
                    AppCatalogEntryOut(
                        id=e.id,
                        name=e.name,
                        summary=e.summary,
                        description=e.description,
                        vendor=e.vendor,
                        version=e.version,
                        categories=list(e.categories),
                        icon=e.icon,
                        sha256=e.sha256,
                        size=e.size,
                        requires=_requirements(e),
                        taken_over=[
                            AppCatalogTakenOverOut(
                                app_id=t.app_id,
                                app_name=t.app_name,
                                version=t.version,
                                update_available=_newer(e, t.version),
                            )
                            for t in taken
                        ],
                    )
                    for e, taken in c.apps
                ],
            )
            for c in listing.catalogs
        ]
    )


def _origin_out(row: AppCatalogOrigin, *, latest: str | None = None) -> AppCatalogOriginOut:
    return AppCatalogOriginOut(
        catalog_id=row.catalog_id,
        catalog_name=row.catalog_name,
        entry_id=row.entry_id,
        version=row.version,
        bundle_sha256=row.bundle_sha256,
        base_commit=row.base_commit,
        modified=False,
        latest_version=latest or row.version,
        update_available=False,
    )


@router.post(
    "/{catalog}/apps/{entry}:install",
    response_model=AppCatalogImportOut,
    status_code=status.HTTP_201_CREATED,
    summary="Take an app over from a catalog as a new private draft",
)
async def install(  # noqa: PLR0913 - path and body
    catalog: CatalogKey,
    entry: EntryId,
    body: AppCatalogInstallIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> AppCatalogImportOut:
    """The pinned bundle becomes the first commit of a private app; every check runs on it."""
    outcome, origin = await service.install(
        ctx,
        session,
        actor,
        catalog,
        entry,
        team=body.team.strip(),
        name=None if body.name is None else body.name.strip(),
    )
    base = _out(outcome, with_app=True, draft="main")
    return AppCatalogImportOut(**base.model_dump(), origin=_origin_out(origin))


@app_router.get(
    "/{app_id}/catalog-origin",
    response_model=AppCatalogOriginOut,
    summary="Where an app taken over from a catalog came from",
)
async def catalog_origin(
    app_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    commit: Annotated[str | None, Query(pattern=r"^[0-9a-f]{40,64}$")] = None,
) -> AppCatalogOriginOut:
    """Owners and reviewers; 404 for apps that did not come from a catalog."""
    origin = await service.origin_of(ctx, session, actor, app_id, commit)
    return AppCatalogOriginOut(
        catalog_id=origin.catalog_id,
        catalog_name=origin.catalog_name,
        entry_id=origin.entry_id,
        version=origin.version,
        bundle_sha256=origin.bundle_sha256,
        base_commit=origin.base_commit,
        modified=origin.modified,
        latest_version=origin.latest_version,
        update_available=origin.update_available,
    )


@app_router.post(
    "/{app_id}/catalog-origin:update",
    response_model=AppCatalogImportOut,
    status_code=status.HTTP_201_CREATED,
    summary="Bring the catalog's newer version into the draft as one commit",
)
async def apply_update(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppCatalogImportOut:
    """Owners only; the commit shows its diff and every check runs, nothing goes live."""
    outcome, origin = await service.apply_update(ctx, session, actor, app_id)
    base = _out(outcome, with_app=False, draft="main")
    return AppCatalogImportOut(**base.model_dump(), origin=_origin_out(origin))
