"""Ready-made apps from app catalogs, taken over as private drafts (ADR-0116, ADR-0120).

Sources of catalogs:

* the catalog that ships with Studio (``papaia_studio_core.app_catalog``),
  trusted because it is part of the image (a signature, if one ships, must
  verify too);
* signed catalogs the platform administrators configured as documents of the
  collection ``app-catalogs`` (four eyes, like clearances; ADR-0023): the
  https address of the ``index.json`` (optional for sources that are only
  imported), the publisher's name and its trusted Ed25519 keys, optionally a
  licence key reference and the explicit permission to use a private address.

The control plane has no route out. A gateway replica claims due sources
(:func:`claim_fetches`), fetches index, signature and the bundles it does not
have yet, hands each bundle over (:func:`store_bundle`) and reports the result
(:func:`record_fetch`). Air-gapped installations import a catalog file
instead (:func:`import_file`). Either way the control plane itself verifies
the signature over the raw index with the source's keys, refuses a lower
serial than the copy it has, checks that every bundle the index pins is
there with its hash, and only then replaces the last good copy, in one
transaction. A failure is kept as the source's problem beside the last good
copy. A stored copy is verified again whenever it is read, so removing or
expiring a key withdraws it at once.

Taking an app over (:func:`install`) never runs anything of the catalog before
the normal checks: the bundle is pinned by its SHA-256 in the index, read under
the upload limits, compared with the requirements its card shows, given the new
app's slug, name and team, and imported through
:func:`papaia_studio_control_plane.services.imports.import_new_app` as the first
commit of a private draft (``via = "upload"``). Every check runs on it, and the
person adapts, shares and submits it as usual. Where it came from is kept in
``app_catalog_origins``.

An upgrade (:func:`apply_update`) is a further commit on the draft through the
same import, shown with its diff; nothing is applied on its own.

A bundle that carries an earlier vetted block runtime gets the current one before
it is imported, so taking over and updating always bring the runtime of this
release (ADR-0119). Whether an app is "adapted" is judged on its own files: the
runtime folders are the platform's, and bringing the current runtime in is no
adaptation.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppCatalogBundle,
    AppCatalogOrigin,
    AppCatalogSnapshot,
    AppOwner,
    ConfigDocument,
)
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
from papaia_studio_core.app_catalog.signing import (
    PublisherKey,
    Verified,
    builtin_trust,
    bundles_of,
    load_signed,
    parse_keys,
    read_catalog_file,
)
from papaia_studio_core.block_runtime import RUNTIME_PREFIXES, runtime_state, upgrade
from papaia_studio_core.importing import ImportRefusedError, read_archive
from papaia_studio_core.manifest import MANIFEST_FILENAME

__all__ = [
    "COLLECTION",
    "AppCatalogSourceSpec",
    "CatalogListing",
    "CatalogState",
    "FetchJob",
    "Origin",
    "SourceStatus",
    "apply_update",
    "claim_fetches",
    "import_file",
    "install",
    "list_catalogs",
    "origin_of",
    "record_fetch",
    "request_refresh",
    "source_statuses",
    "store_bundle",
]

#: Configuration collection of the catalog sources (ADR-0023, four eyes).
COLLECTION: Final = "app-catalogs"
_LIMITS: Final = CatalogLimits()
#: How long one gateway replica holds a claimed source.
_LEASE: Final = timedelta(minutes=10)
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
    "catalog_hash_mismatch": 422,
    "catalog_not_fetched": 409,
    "catalog_no_address": 409,
}
#: Problem codes a gateway may report; anything else is stored as ``catalog_fetch_failed``.
_PROBLEM: Final = re.compile(r"^catalog_[a-z_]{1,56}$")
#: Hosts that answer cloud metadata, never a catalog.
_METADATA_HOSTS: Final = frozenset({"metadata.google.internal", "metadata", "instance-data"})
#: ``env:NAME`` (the gateway reads only ``PAPAIA_STUDIO_SECRET_*``) or ``file:/path``.
_SECRET_REF: Final = r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023})$"  # noqa: S105 - a pattern


class AppCatalogSourceSpec(BaseModel):
    """A catalog source: where its index is, whom it trusts, and how it is fetched."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: https address of the ``index.json``; none: a source that is only imported.
    url: Annotated[str, Field(min_length=12, max_length=500)] | None = None
    title: Annotated[str, Field(min_length=1, max_length=120)]
    #: Who signs the catalog, as the console shows it ("signed by ...").
    publisher: Annotated[str, Field(min_length=1, max_length=120)]
    #: Trusted Ed25519 public keys; a signature by any other key is refused.
    keys: Annotated[tuple[PublisherKey, ...], Field(min_length=1, max_length=8)]
    #: Secret reference of a licence key, sent as a bearer token to this source only.
    license_key_ref: Annotated[str, Field(pattern=_SECRET_REF)] | None = None
    #: Allows an address in a private or loopback network (refused otherwise).
    private_network: bool = False

    @field_validator("url")
    @classmethod
    def _https(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        # Only https, no credentials in the address, no fragment; the index is a file.
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("the catalog address must start with https://")
        if parts.username or parts.password or parts.fragment or parts.query:
            raise ValueError("the catalog address must not carry credentials, a query or fragment")
        if not parts.path.endswith("/index.json"):
            raise ValueError("the catalog address must name its index.json")
        if parts.hostname.rstrip(".").casefold() in _METADATA_HOSTS:
            raise ValueError("cloud metadata hosts are not allowed")
        return value

    @field_validator("keys")
    @classmethod
    def _distinct(cls, value: tuple[PublisherKey, ...]) -> tuple[PublisherKey, ...]:
        ids = [k.key_id for k in value]
        if len(ids) != len(set(ids)):
            raise ValueError("a key is listed twice")
        return value

    @model_validator(mode="after")
    def _address(self) -> AppCatalogSourceSpec:
        """An address literal outside the public internet needs the explicit permission."""
        if self.url is None:
            return self
        host = (urlsplit(self.url).hostname or "").strip("[]")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return self
        if address.is_link_local or address.is_multicast or address.is_unspecified:
            raise ValueError("link-local, multicast and unspecified addresses are not allowed")
        if not address.is_global and not self.private_network:
            raise ValueError("a private address needs private_network: true")
        return self


@dataclass(frozen=True, slots=True)
class _Source:
    key: str
    kind: Literal["builtin", "remote"]
    title: str
    url: str | None = None
    publisher: str = ""
    keys: tuple[PublisherKey, ...] = ()
    license_key_ref: str | None = None
    private_network: bool = False


def _source_of(doc: ConfigDocument) -> _Source:
    spec = doc.spec
    url = spec.get("url")
    ref = spec.get("license_key_ref")
    return _Source(
        key=doc.name,
        kind="remote",
        title=str(spec.get("title") or doc.name),
        url=url if isinstance(url, str) else None,
        publisher=str(spec.get("publisher") or ""),
        # A stored document from before signed catalogs has no keys: it fails
        # closed (``catalog_no_publisher_key``), it never counts as trusted.
        keys=parse_keys(spec.get("keys") or ()),
        license_key_ref=ref if isinstance(ref, str) else None,
        private_network=spec.get("private_network") is True,
    )


async def _sources(session: AsyncSession, tenant: str) -> list[_Source]:
    docs = await configdocs.list_documents(session, tenant, COLLECTION)
    return [_Source(BUILTIN_CATALOG_ID, "builtin", ""), *(_source_of(d) for d in docs)]


async def _source(session: AsyncSession, tenant: str, key: str) -> _Source:
    for source in await _sources(session, tenant):
        if source.key == key and source.kind == "remote":
            return source
    raise not_found("catalog source")


@dataclass(frozen=True, slots=True)
class _Loaded:
    """A catalog index that verified, and how it is trusted."""

    index: CatalogIndex
    trust: Literal["image", "signature"]
    verified: Verified | None

    @property
    def index_key_id(self) -> str | None:
        """Id of the key the index is signed with, if it is signed."""
        return None if self.verified is None else self.verified.key_id


async def _snapshot(session: AsyncSession, tenant: str, key: str) -> AppCatalogSnapshot | None:
    return await session.get(AppCatalogSnapshot, (tenant, key))


def _verify_copy(source: _Source, row: AppCatalogSnapshot | None, now: datetime) -> _Loaded:
    """The stored copy, verified again with the source's current keys."""
    if row is None or row.index_json is None:
        raise CatalogError("catalog_not_fetched", "The catalog has not been fetched yet.")
    index, verified = load_signed(
        row.index_json, row.signature, source.keys, publisher=source.publisher, now=now
    )
    return _Loaded(index, "signature", verified)


async def _index(
    session: AsyncSession, tenant: str, source: _Source, now: datetime
) -> tuple[_Loaded, AppCatalogSnapshot | None]:
    if source.kind == "builtin":
        verified = builtin_trust(now)
        trust: Literal["image", "signature"] = "image" if verified is None else "signature"
        return _Loaded(builtin_index(), trust, verified), None
    row = await _snapshot(session, tenant, source.key)
    return _verify_copy(source, row, now), row


async def _bundle(session: AsyncSession, tenant: str, source: _Source, entry: AppEntry) -> bytes:
    if source.kind == "builtin":
        data = builtin_bundle(entry)
    else:
        row = await session.get(AppCatalogBundle, (tenant, source.key, entry.sha256))
        if row is None:
            raise CatalogError("catalog_bundle_missing", f"The bundle of {entry.id} is missing.")
        data = row.data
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
    """One catalog as the caller sees it.

    ``problem`` says why no apps are shown; ``fetch_problem`` why the last
    fetch or import failed while the last good copy is still shown.
    """

    key: str
    kind: Literal["builtin", "remote"]
    id: str | None
    name: str
    publisher: str | None
    available: bool
    problem: str | None
    apps: tuple[tuple[AppEntry, tuple[TakenOver, ...]], ...]
    url: str | None = None
    trust: Literal["image", "signature"] | None = None
    signed_by: str | None = None
    key_id: str | None = None
    serial: int | None = None
    received_via: str | None = None
    verified_at: datetime | None = None
    fetch_problem: str | None = None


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


def _fetch_problem(row: AppCatalogSnapshot | None) -> str | None:
    return None if row is None else row.problem


async def list_catalogs(ctx: AppContext, session: AsyncSession, actor: Actor) -> CatalogListing:
    """Every catalog with its apps and the caller's apps taken over from them."""
    origins = await _own_origins(session, actor)
    now = ctx.clock()
    states: list[CatalogState] = []
    for source in await _sources(session, actor.tenant):
        row: AppCatalogSnapshot | None = None
        try:
            loaded, row = await _index(session, actor.tenant, source, now)
        except CatalogError as exc:
            row = (
                None
                if source.kind == "builtin"
                else await _snapshot(session, actor.tenant, source.key)
            )
            states.append(
                CatalogState(
                    source.key,
                    source.kind,
                    None,
                    source.title,
                    source.publisher or None,
                    False,
                    exc.code,
                    (),
                    url=source.url,
                    fetch_problem=_fetch_problem(row),
                )
            )
            continue
        index = loaded.index
        apps = tuple(
            (
                entry,
                tuple(
                    TakenOver(app.id, app.name, origin.version)
                    for origin, app in origins
                    # Origins name the source (the document), not the index's own id.
                    if origin.catalog_id == source.key and origin.entry_id == entry.id
                ),
            )
            for entry in index.apps
        )
        states.append(
            CatalogState(
                source.key,
                source.kind,
                index.id,
                index.name if source.kind == "builtin" else source.title,
                index.publisher if source.kind == "builtin" else source.publisher,
                True,
                None,
                apps,
                url=source.url,
                trust=loaded.trust,
                signed_by=None if loaded.verified is None else loaded.verified.publisher,
                key_id=None if loaded.verified is None else loaded.verified.key_id,
                serial=index.serial,
                received_via=None if row is None else row.received_via,
                verified_at=None if row is None else row.verified_at,
                fetch_problem=_fetch_problem(row),
            )
        )
    return CatalogListing(tuple(states))


async def _find(
    ctx: AppContext, session: AsyncSession, tenant: str, catalog_id: str, entry_id: str
) -> tuple[_Source, CatalogIndex, AppEntry]:
    for source in await _sources(session, tenant):
        if source.key != catalog_id:
            continue
        try:
            loaded, _ = await _index(session, tenant, source, ctx.clock())
        except CatalogError as exc:
            raise _problem(exc) from exc
        entry = loaded.index.app(entry_id)
        if entry is None:
            break
        return source, loaded.index, entry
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


def _catalog_name(source: _Source, index: CatalogIndex) -> str:
    return index.name if source.kind == "builtin" else (source.title or index.name)


def _origin_label(source: _Source, index: CatalogIndex, entry: AppEntry) -> str:
    return f"{_catalog_name(source, index)}, {entry.id} {entry.version}"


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
    source, index, entry = await _find(ctx, session, actor.tenant, catalog_id, entry_id)
    try:
        data = await _bundle(session, actor.tenant, source, entry)
    except CatalogError as exc:
        raise _problem(exc) from exc
    files = _bundle_files(data, entry)
    title = (name or entry.name).strip()[:120]
    slug = import_service.slug_from_name(title, uuid.uuid4().hex[:6])
    files = rewrite_manifest(
        files, slug=slug, name=title, team=team, origin=_origin_label(source, index, entry)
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
        catalog_name=_catalog_name(source, index)[:120],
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


async def _latest(
    ctx: AppContext, session: AsyncSession, tenant: str, row: AppCatalogOrigin
) -> AppEntry | None:
    for source in await _sources(session, tenant):
        if source.key == row.catalog_id:
            try:
                loaded, _ = await _index(session, tenant, source, ctx.clock())
            except CatalogError:
                return None
            return loaded.index.app(row.entry_id)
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
    latest = await _latest(ctx, session, actor.tenant, row)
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
    """The upgrade's manifest with the app's own metadata and reach.

    An upgrade brings new screens, permissions and tables; who the app is (slug,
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
    source, index, entry = await _find(ctx, session, actor.tenant, row.catalog_id, row.entry_id)
    if parse_version(entry.version) <= parse_version(row.version):
        raise ProblemError(409, "catalog_no_update", "The catalog has no newer version.")
    try:
        data = await _bundle(session, actor.tenant, source, entry)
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
        message=f"Upgrade from the app catalog: {entry.id} {row.version} -> {entry.version}",
        upload=import_service.Upload(files=tuple(sorted(files.items()))),
        trail_data=_trail(source.key, entry),
    )
    row.version = entry.version
    row.bundle_sha256 = entry.sha256
    row.catalog_name = _catalog_name(source, index)[:120]
    row.base_commit = outcome.commit_sha
    row.updated_at = ctx.clock()
    await session.flush()
    return outcome, row


# -- administration: status, fetch now, import ----------------------------------


@dataclass(frozen=True, slots=True)
class SourceStatus:
    """The fetch and trust state of one configured source, for the administrators."""

    key: str
    title: str
    url: str | None
    publisher: str
    key_ids: tuple[str, ...]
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


async def source_statuses(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> list[SourceStatus]:
    """Every configured source with its last good copy and its last problem."""
    actor.require_role(Role.PLATFORM_ADMIN)
    now = ctx.clock()
    out: list[SourceStatus] = []
    for source in await _sources(session, actor.tenant):
        if source.kind == "builtin":
            continue
        row = await _snapshot(session, actor.tenant, source.key)
        loaded: _Loaded | None = None
        problem: str | None = None
        try:
            loaded = _verify_copy(source, row, now)
        except CatalogError as exc:
            problem = exc.code
        out.append(
            SourceStatus(
                key=source.key,
                title=source.title,
                url=source.url,
                publisher=source.publisher,
                key_ids=tuple(k.key_id for k in source.keys),
                license_key=source.license_key_ref is not None,
                private_network=source.private_network,
                available=loaded is not None,
                problem=problem,
                catalog_id=None if loaded is None else loaded.index.id,
                serial=None if loaded is None else loaded.index.serial,
                signed_with=None
                if loaded is None or loaded.verified is None
                else loaded.verified.key_id,
                apps=0 if loaded is None else len(loaded.index.apps),
                received_via=None if row is None else row.received_via,
                verified_at=None if row is None else row.verified_at,
                checked_at=None if row is None else row.checked_at,
                fetch_problem=None if row is None else row.problem,
                problem_at=None if row is None else row.problem_at,
                next_fetch_at=None if row is None else row.next_fetch_at,
                requested_at=None if row is None else row.requested_at,
            )
        )
    return out


async def _row_for_update(session: AsyncSession, tenant: str, key: str) -> AppCatalogSnapshot:
    await session.execute(
        pg_insert(AppCatalogSnapshot)
        .values(tenant_id=tenant, source=key)
        .on_conflict_do_nothing(index_elements=["tenant_id", "source"])
    )
    return (
        await session.execute(
            select(AppCatalogSnapshot)
            .where(AppCatalogSnapshot.tenant_id == tenant, AppCatalogSnapshot.source == key)
            .with_for_update()
        )
    ).scalar_one()


async def request_refresh(
    ctx: AppContext, session: AsyncSession, actor: Actor, key: str
) -> SourceStatus:
    """Make a source due now; a gateway fetches it at its next run ("Jetzt abrufen")."""
    actor.require_role(Role.PLATFORM_ADMIN)
    source = await _source(session, actor.tenant, key)
    if source.url is None:
        raise ProblemError(409, "catalog_no_address", "This source has no address; import a file.")
    row = await _row_for_update(session, actor.tenant, key)
    now = ctx.clock()
    row.requested_at = now
    row.next_fetch_at = now
    await session.flush()
    return next(s for s in await source_statuses(ctx, session, actor) if s.key == key)


def _accept(
    source: _Source,
    row: AppCatalogSnapshot,
    index_bytes: bytes,
    signature: bytes | None,
    now: datetime,
) -> tuple[CatalogIndex, Verified] | None:
    """Verify a new copy against the source and the copy in force.

    Returns ``None`` when it is the copy in force already. Refuses a copy that
    does not verify, uses the built-in catalog's id, or goes back to a lower
    serial (or the same serial with other content) than the copy in force.
    """
    index, verified = load_signed(
        index_bytes, signature, source.keys, publisher=source.publisher, now=now
    )
    if index.id == BUILTIN_CATALOG_ID:
        raise CatalogError("catalog_id_reserved", "The catalog uses the built-in catalog's id.")
    digest = hashlib.sha256(index_bytes).hexdigest()
    if row.index_json is not None and row.serial is not None:
        if digest == row.index_sha256:
            return None
        if index.serial <= row.serial:
            raise CatalogError(
                "catalog_rollback", "The catalog has no higher serial than the copy in force."
            )
    return index, verified


async def _replace(  # noqa: PLR0913 - the copy, where it came from, and when
    ctx: AppContext,
    session: AsyncSession,
    row: AppCatalogSnapshot,
    *,
    index: CatalogIndex,
    verified: Verified,
    index_bytes: bytes,
    signature: bytes | None,
    via: Literal["fetch", "import"],
    actor_sub: str | None,
    now: datetime,
) -> None:
    """Make the verified copy the one in force and drop bundles it does not pin."""
    row.index_json = index_bytes
    row.signature = signature
    row.index_sha256 = hashlib.sha256(index_bytes).hexdigest()
    row.serial = index.serial
    row.key_id = verified.key_id
    row.received_via = via
    row.verified_at = now
    row.checked_at = now
    row.problem = None
    row.problem_at = None
    pinned = {e.sha256 for e in index.apps}
    unpinned = delete(AppCatalogBundle).where(
        AppCatalogBundle.tenant_id == row.tenant_id, AppCatalogBundle.source == row.source
    )
    if pinned:
        unpinned = unpinned.where(AppCatalogBundle.sha256.not_in(pinned))
    await session.execute(unpinned)
    await ctx.trail.append(
        session,
        tenant=row.tenant_id,
        event_type=TrailEventType.APP_CATALOG_UPDATED,
        actor_sub=actor_sub,
        now=now,
        subject={"catalog_source": row.source},
        data={
            "catalog": index.id,
            "serial": index.serial,
            "key_id": verified.key_id,
            "via": via,
            "index_sha256": row.index_sha256,
            "apps": len(index.apps),
        },
    )


async def import_file(
    ctx: AppContext, session: AsyncSession, actor: Actor, key: str, data: bytes
) -> SourceStatus:
    """Import a catalog file for a configured source, with the same checks as a fetch.

    The file never brings its own trust: it is verified with the keys of the
    source it is imported for.
    """
    actor.require_role(Role.PLATFORM_ADMIN)
    source = await _source(session, actor.tenant, key)
    now = ctx.clock()
    try:
        catalog_file = read_catalog_file(data, _LIMITS)
        row = await _row_for_update(session, actor.tenant, key)
        accepted = _accept(source, row, catalog_file.index, catalog_file.signature, now)
        if accepted is not None:
            index, verified = accepted
            bundles = bundles_of(index, catalog_file.bundles, _LIMITS)
            if sum(len(b) for b in bundles.values()) > ctx.settings.app_catalog_max_bytes:
                raise CatalogError("catalog_too_large", "The catalog's bundles are too large.")
    except CatalogError as exc:
        raise _problem(exc) from exc
    if accepted is not None:
        for sha, blob in bundles.items():
            await _put_bundle(session, actor.tenant, key, sha, blob, now)
        await _replace(
            ctx,
            session,
            row,
            index=index,
            verified=verified,
            index_bytes=catalog_file.index,
            signature=catalog_file.signature,
            via="import",
            actor_sub=actor.sub,
            now=now,
        )
    await session.flush()
    return next(s for s in await source_statuses(ctx, session, actor) if s.key == key)


async def _put_bundle(  # noqa: PLR0913 - the row's key and content
    session: AsyncSession, tenant: str, source: str, sha: str, data: bytes, now: datetime
) -> None:
    await session.execute(
        pg_insert(AppCatalogBundle)
        .values(
            tenant_id=tenant, source=source, sha256=sha, data=data, size=len(data), stored_at=now
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "source", "sha256"])
    )


# -- fetching by the gateway (internal API) --------------------------------------


@dataclass(frozen=True, slots=True)
class FetchJob:
    """A source a gateway replica fetches now; ``known`` are the bundles already stored."""

    tenant: str
    source: str
    url: str
    etag: str | None
    publisher: str
    keys: tuple[PublisherKey, ...]
    license_key_ref: str | None
    private_network: bool
    known: tuple[str, ...]
    max_bytes: int


async def _remote_docs(session: AsyncSession) -> list[ConfigDocument]:
    rows = await session.execute(
        select(ConfigDocument)
        .where(ConfigDocument.collection == COLLECTION)
        .order_by(ConfigDocument.tenant_id, ConfigDocument.name)
    )
    return list(rows.scalars().all())


async def claim_fetches(
    ctx: AppContext, session: AsyncSession, limit: int, now: datetime
) -> list[FetchJob]:
    """Lease up to ``limit`` due sources to the calling gateway replica.

    A source is due when it has never been fetched, when its next fetch time
    has passed, or when its address changed since the copy in force. Copies
    and bundles of sources that are no longer configured are removed here.
    """
    docs = await _remote_docs(session)
    configured = {(d.tenant_id, d.name) for d in docs}
    stale = [
        (r.tenant_id, r.source)
        for r in (await session.execute(select(AppCatalogSnapshot))).scalars().all()
        if (r.tenant_id, r.source) not in configured
    ]
    for tenant, key in stale:
        await session.execute(
            delete(AppCatalogBundle).where(
                AppCatalogBundle.tenant_id == tenant, AppCatalogBundle.source == key
            )
        )
        await session.execute(
            delete(AppCatalogSnapshot).where(
                AppCatalogSnapshot.tenant_id == tenant, AppCatalogSnapshot.source == key
            )
        )
    jobs: list[FetchJob] = []
    for doc in docs:
        if len(jobs) >= limit:
            break
        source = _source_of(doc)
        if source.url is None:
            continue
        await session.execute(
            pg_insert(AppCatalogSnapshot)
            .values(tenant_id=doc.tenant_id, source=doc.name)
            .on_conflict_do_nothing(index_elements=["tenant_id", "source"])
        )
        row = (
            await session.execute(
                select(AppCatalogSnapshot)
                .where(
                    AppCatalogSnapshot.tenant_id == doc.tenant_id,
                    AppCatalogSnapshot.source == doc.name,
                )
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if row is None or (row.lease_until is not None and row.lease_until > now):
            continue
        moved = row.url != source.url
        if not moved and row.next_fetch_at is not None and row.next_fetch_at > now:
            continue
        row.lease_until = now + _LEASE
        known = (
            await session.execute(
                select(AppCatalogBundle.sha256).where(
                    AppCatalogBundle.tenant_id == doc.tenant_id,
                    AppCatalogBundle.source == doc.name,
                )
            )
        ).scalars()
        jobs.append(
            FetchJob(
                tenant=doc.tenant_id,
                source=doc.name,
                url=source.url,
                # A changed address starts afresh: its ETag belongs to the old one.
                etag=None if moved or row.index_json is None else row.etag,
                publisher=source.publisher,
                keys=source.keys,
                license_key_ref=source.license_key_ref,
                private_network=source.private_network,
                known=tuple(sorted(known)),
                max_bytes=ctx.settings.app_catalog_max_bytes,
            )
        )
    await session.flush()
    return jobs


async def _leased(
    session: AsyncSession, tenant: str, key: str, now: datetime
) -> tuple[_Source, AppCatalogSnapshot] | None:
    doc = await configdocs.get_document(session, tenant, COLLECTION, key)
    if doc is None:
        return None
    row = (
        await session.execute(
            select(AppCatalogSnapshot)
            .where(AppCatalogSnapshot.tenant_id == tenant, AppCatalogSnapshot.source == key)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.lease_until is None or row.lease_until <= now:
        return None
    return _source_of(doc), row


async def store_bundle(  # noqa: PLR0913 - the row's key, its content and the clock
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    key: str,
    sha256: str,
    data: bytes,
    now: datetime,
) -> bool:
    """Keep a bundle a gateway fetched for a leased source; ``False`` when refused.

    The bytes must have the SHA-256 they are stored under. Nothing is shown
    before an index that pins them verifies (:func:`record_fetch`).
    """
    leased = await _leased(session, tenant, key, now)
    if leased is None or len(data) > _LIMITS.max_bundle_bytes:
        return False
    if hashlib.sha256(data).hexdigest() != sha256:
        return False
    used = (
        await session.execute(
            select(func.coalesce(func.sum(AppCatalogBundle.size), 0)).where(
                AppCatalogBundle.tenant_id == tenant, AppCatalogBundle.source == key
            )
        )
    ).scalar_one()
    if int(used) + len(data) > ctx.settings.app_catalog_max_bytes:
        return False
    await _put_bundle(session, tenant, key, sha256, data, now)
    return True


async def _missing_bundles(
    session: AsyncSession, tenant: str, key: str, index: CatalogIndex
) -> list[str]:
    stored = set(
        (
            await session.execute(
                select(AppCatalogBundle.sha256).where(
                    AppCatalogBundle.tenant_id == tenant, AppCatalogBundle.source == key
                )
            )
        ).scalars()
    )
    return [e.id for e in index.apps if e.sha256 not in stored]


def _fail(row: AppCatalogSnapshot, code: str, now: datetime, retry: timedelta) -> None:
    row.problem = code if _PROBLEM.fullmatch(code) else "catalog_fetch_failed"
    row.problem_at = now
    row.checked_at = now
    row.next_fetch_at = now + retry


async def record_fetch(  # noqa: PLR0913 - the source, the outcome and what was fetched
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    key: str,
    *,
    outcome: Literal["fetched", "not_modified", "failed"],
    problem: str | None,
    index_bytes: bytes | None,
    signature: bytes | None,
    etag: str | None,
    now: datetime,
) -> str | None:
    """Record what a gateway fetched; returns the problem stored, ``None`` when good.

    ``recorded`` false (``KeyError``) when the source is unknown or not leased.
    """
    leased = await _leased(session, tenant, key, now)
    if leased is None:
        raise KeyError(key)
    source, row = leased
    settings = ctx.settings
    retry = timedelta(minutes=settings.app_catalog_retry_minutes)
    refresh = timedelta(minutes=settings.app_catalog_refresh_minutes)
    row.lease_until = None
    row.requested_at = None
    if outcome == "failed" or (outcome == "fetched" and index_bytes is None):
        _fail(row, problem or "catalog_fetch_failed", now, retry)
        return row.problem
    if outcome == "not_modified":
        if row.index_json is None or row.url != source.url:
            _fail(row, "catalog_not_fetched", now, retry)
            return row.problem
        row.checked_at = now
        row.problem = None
        row.problem_at = None
        row.next_fetch_at = now + refresh
        return None
    assert index_bytes is not None  # noqa: S101 - narrowed above
    try:
        accepted = _accept(source, row, index_bytes, signature, now)
        if accepted is not None:
            index, verified = accepted
            missing = await _missing_bundles(session, tenant, key, index)
            if missing:
                raise CatalogError(
                    "catalog_bundle_missing", f"Bundles are missing: {', '.join(missing[:5])}."
                )
    except CatalogError as exc:
        _fail(row, exc.code, now, retry)
        return row.problem
    if accepted is not None:
        await _replace(
            ctx,
            session,
            row,
            index=index,
            verified=verified,
            index_bytes=index_bytes,
            signature=signature,
            via="fetch",
            actor_sub=None,
            now=now,
        )
    row.url = source.url
    row.etag = etag[:256] if etag else None
    row.checked_at = now
    row.problem = None
    row.problem_at = None
    row.next_fetch_at = now + refresh
    return None


def job_keys(job: FetchJob) -> list[dict[str, Any]]:
    """The job's keys as the internal API sends them."""
    return [k.model_dump(mode="json", exclude_none=True) for k in job.keys]
