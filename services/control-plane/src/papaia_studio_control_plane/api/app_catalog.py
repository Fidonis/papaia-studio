"""``/api/v1/app-catalog``: ready-made apps from catalogs (ADR-0116, ADR-0120).

Administrators read the state of the configured sources
(``GET /app-catalog/sources``), make one due for fetching
(``POST /app-catalog/sources/{key}:refresh``) or import a signed catalog file
for it (``POST /app-catalog/sources/{key}:import``, multipart ``file``). The
gateway fetches through ``/internal/v1/app-catalog-fetch`` (see
:mod:`papaia_studio_control_plane.api.app_catalog_internal`).

The service layer (:mod:`papaia_studio_control_plane.services.app_catalog`)
pins, reads and imports the bundles; this module only maps requests and
responses. Taking an app over answers like an upload (``ImportResultOut``)
plus the recorded origin.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, File, Path, Query, UploadFile, status
from pydantic import Field

from papaia_studio_control_plane.api.imports import ImportResultOut, _out
from papaia_studio_control_plane.api.schemas import Input, Output
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.models import AppCatalogOrigin
from papaia_studio_control_plane.services import app_catalog as service
from papaia_studio_core.app_catalog import AppEntry, parse_version
from papaia_studio_core.app_catalog.signing import MAX_CATALOG_FILE_BYTES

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
    #: ``included`` or ``commercial`` (licensed by the vendor; shown, not enforced).
    license: Literal["included", "commercial"] = "included"
    vendor_contact: str | None = None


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
    #: Address of a remote catalog's index (none for the built-in one or an imported one).
    url: str | None = None
    #: ``image``: shipped with Studio; ``signature``: signed and verified.
    trust: Literal["image", "signature"] | None = None
    #: Publisher the verified key belongs to, as the source names it.
    signed_by: str | None = None
    key_id: str | None = None
    serial: int | None = None
    #: ``fetch`` or ``import``: how the copy in force arrived.
    received_via: str | None = None
    verified_at: datetime | None = None
    #: Why the last fetch or import failed; the last good copy stays shown.
    fetch_problem: str | None = None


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
                url=c.url,
                trust=c.trust,
                signed_by=c.signed_by,
                key_id=c.key_id,
                serial=c.serial,
                received_via=c.received_via,
                verified_at=c.verified_at,
                fetch_problem=c.fetch_problem,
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
                        license=e.license,
                        vendor_contact=e.vendor_contact,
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


# -- administration of the sources (ADR-0120) ----------------------------------

SourceKey = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$")]


class AppCatalogSourceStatusOut(Output):
    """A configured source: its trust, its last good copy and its last problem."""

    key: str
    title: str
    url: str | None
    publisher: str
    key_ids: list[str]
    license_key: bool
    private_network: bool
    available: bool
    problem: str | None
    catalog_id: str | None
    serial: int | None
    signed_with: str | None
    apps: int
    received_via: str | None
    verified_at: datetime | None
    checked_at: datetime | None
    fetch_problem: str | None
    problem_at: datetime | None
    next_fetch_at: datetime | None
    requested_at: datetime | None


def _status_out(s: service.SourceStatus) -> AppCatalogSourceStatusOut:
    return AppCatalogSourceStatusOut(
        key=s.key,
        title=s.title,
        url=s.url,
        publisher=s.publisher,
        key_ids=list(s.key_ids),
        license_key=s.license_key,
        private_network=s.private_network,
        available=s.available,
        problem=s.problem,
        catalog_id=s.catalog_id,
        serial=s.serial,
        signed_with=s.signed_with,
        apps=s.apps,
        received_via=s.received_via,
        verified_at=s.verified_at,
        checked_at=s.checked_at,
        fetch_problem=s.fetch_problem,
        problem_at=s.problem_at,
        next_fetch_at=s.next_fetch_at,
        requested_at=s.requested_at,
    )


@router.get(
    "/sources",
    response_model=list[AppCatalogSourceStatusOut],
    summary="State of the configured catalog sources",
)
async def source_statuses(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[AppCatalogSourceStatusOut]:
    """Platform administrators: trust, last good copy and last problem of every source."""
    return [_status_out(s) for s in await service.source_statuses(ctx, session, actor)]


@router.post(
    "/sources/{key}:refresh",
    response_model=AppCatalogSourceStatusOut,
    summary="Fetch a catalog source at the gateway's next run",
)
async def refresh_source(
    key: SourceKey, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> AppCatalogSourceStatusOut:
    """Makes the source due now; nothing is shown before it verifies."""
    return _status_out(await service.request_refresh(ctx, session, actor, key))


@router.post(
    "/sources/{key}:import",
    response_model=AppCatalogSourceStatusOut,
    summary="Import a signed catalog file for a source (installations without a route out)",
)
async def import_source(
    key: SourceKey,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    file: Annotated[UploadFile, File()],
) -> AppCatalogSourceStatusOut:
    """Verified with the source's keys exactly like a fetch; a refusal changes nothing."""
    data = await file.read(MAX_CATALOG_FILE_BYTES + 1)
    if len(data) > MAX_CATALOG_FILE_BYTES:
        raise ProblemError(413, "catalog_too_large", "The catalog file is larger than 64 MiB.")
    return _status_out(await service.import_file(ctx, session, actor, key, data))
