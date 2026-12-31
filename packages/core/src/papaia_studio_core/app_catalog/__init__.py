"""App catalogs: ready-made apps a person takes over as a private draft (ADR-0116).

A catalog is an ``index.json`` plus one ZIP bundle per app version, laid out
like an upload (ADR-0038). The index names every app with its version, what
it needs from the platform and the SHA-256 of its bundle. Taking an app over
never runs anything of the catalog: the bundle is

1. checked against the pinned hash (``catalog_hash_mismatch`` otherwise);
2. read by :func:`papaia_studio_core.importing.read_archive` under the upload
   limits;
3. compared with what the index promised (:func:`requirements_of`): a bundle
   that asks for more than its card shows is refused
   (``catalog_requirements_mismatch``), so the card cannot understate it;
4. imported as a new private draft through the normal import, where every
   check of the pipeline runs and nothing is released.

The catalog that ships with Studio lies next to this module
(``builtin/index.json``); ``templates/scripts/app_catalog.py`` builds it from
``templates/app-catalog`` and the vendored block runtime.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from typing import Annotated, Any, Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import MANIFEST_FILENAME, SLUG_PATTERN

__all__ = [
    "BUILTIN_CATALOG_ID",
    "CATALOG_FORMAT",
    "AppEntry",
    "CatalogError",
    "CatalogIndex",
    "CatalogLimits",
    "Requirements",
    "builtin_bundle",
    "builtin_index",
    "check_requirements",
    "parse_index",
    "parse_version",
    "requirements_of",
    "rewrite_manifest",
    "verify_bundle",
]

#: Version of the index format; an index of another format is refused.
CATALOG_FORMAT: Final = "papaia-studio/app-catalog/v1"
#: Id of the catalog that ships with Studio.
BUILTIN_CATALOG_ID: Final = "fidonis-micro-apps"

_ID: Final = r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$"
_SEMVER: Final = re.compile(
    r"^(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})(?:-([0-9A-Za-z.-]{1,40}))?$"
)
_SHA256: Final = r"^[0-9a-f]{64}$"
_BUNDLE_PATH: Final = r"^bundles/[a-z0-9][a-z0-9._-]{0,120}\.zip$"
_ICON: Final = r"^[a-z][a-z0-9-]{0,39}$"
_SCREENSHOT: Final = r"^screenshots/[a-z0-9._-]{1,120}\.png$"
#: How to reach the vendor: a mail address or an https page (never shown as HTML).
_CONTACT: Final = r"^(?:[^@\s<>]{1,64}@[A-Za-z0-9.-]{1,190}|https://[^\s<>\"]{3,190})$"
_PERSONAL: Final = DataClass.PERSONAL

ShortText = Annotated[str, Field(min_length=1, max_length=120)]
Token = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]


class CatalogError(ValueError):
    """A catalog or a bundle is refused; ``code`` is the problem code of the API."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class CatalogLimits:
    """Size limits of a catalog; the bundle limit is the one of an upload (ADR-0038)."""

    max_index_bytes: int = 1024 * 1024
    max_apps: int = 500
    max_bundle_bytes: int = 10 * 1024 * 1024


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


class Requirements(_Model):
    """What an app needs from the platform, in the terms a person reads on its card.

    Derived from the manifest (:func:`requirements_of`); the index repeats it so
    the card can be shown without opening the bundle.
    """

    #: Connector names with the functions used (read or write).
    connectors: dict[Token, tuple[Token, ...]] = Field(default_factory=dict)
    #: Data views of the platform catalog.
    views: tuple[Token, ...] = ()
    #: papaia Flow processes the app starts or hands entries to.
    flow: tuple[Token, ...] = ()
    #: Model aliases (language models, also reading documents and images).
    models: tuple[Token, ...] = ()
    #: Other ways data leaves the platform (mail, web search, workflow).
    egress: tuple[Token, ...] = ()
    #: Data classes of the app's own tables and captured media.
    data_classes: tuple[DataClass, ...] = ()
    #: Whether the app keeps personal data (a class from ``personal`` up, or a personal column).
    personal_data: StrictBool = False
    #: Device media the app asks for (``photo``, ``speech``, ...).
    media: tuple[Token, ...] = ()
    #: File exports.
    exports: tuple[Token, ...] = ()

    def covers(self, other: Requirements) -> bool:
        """Whether everything ``other`` needs is listed here."""
        for connector, tools in other.connectors.items():
            if not set(tools) <= set(self.connectors.get(connector, ())):
                return False
        pairs = (
            (self.views, other.views),
            (self.flow, other.flow),
            (self.models, other.models),
            (self.egress, other.egress),
            (self.data_classes, other.data_classes),
            (self.media, other.media),
            (self.exports, other.exports),
        )
        if any(not set(theirs) <= set(mine) for mine, theirs in pairs):
            return False
        return self.personal_data or not other.personal_data


class AppEntry(_Model):
    """One app of a catalog, in one version."""

    id: Annotated[str, Field(pattern=_ID)]
    name: ShortText
    summary: Annotated[str, Field(min_length=1, max_length=400)]
    description: Annotated[str, Field(max_length=2000)] = ""
    vendor: ShortText
    version: Annotated[str, Field(max_length=60)]
    categories: tuple[ShortText, ...] = Field(default=(), max_length=8)
    #: Name of a symbol of the console's icon set; never a URL.
    icon: Annotated[str, Field(pattern=_ICON)] | None = None
    #: Paths of screenshots inside the catalog (shown only for built-in catalogs).
    screenshots: tuple[
        Annotated[str, Field(pattern=r"^screenshots/[a-z0-9._-]{1,120}\.png$")], ...
    ] = Field(default=(), max_length=6)
    bundle: Annotated[str, Field(pattern=_BUNDLE_PATH)]
    sha256: Annotated[str, Field(pattern=_SHA256)]
    size: Annotated[int, Field(ge=1)]
    requires: Requirements = Field(default_factory=Requirements)
    #: ``included``: part of what the catalog's publisher already provides;
    #: ``commercial``: the vendor licenses it separately (ADR-0119). Shown, never enforced.
    license: Literal["included", "commercial"] = "included"
    #: Where to ask about the app or its licence.
    vendor_contact: Annotated[str, Field(pattern=_CONTACT)] | None = None

    @field_validator("version")
    @classmethod
    def _semver(cls, value: str) -> str:
        parse_version(value)
        return value


class CatalogIndex(_Model):
    """The ``index.json`` of a catalog."""

    format: str
    id: Annotated[str, Field(pattern=_ID)]
    name: ShortText
    publisher: ShortText
    #: Grows with every published index; a source never goes back to a lower
    #: one, so an old signed index cannot be played back (ADR-0119).
    serial: Annotated[int, Field(ge=0, le=2**53)] = 0
    apps: tuple[AppEntry, ...]

    @field_validator("format")
    @classmethod
    def _format(cls, value: str) -> str:
        if value != CATALOG_FORMAT:
            raise ValueError(f"unknown catalog format {value!r}")
        return value

    @field_validator("apps")
    @classmethod
    def _unique(cls, value: tuple[AppEntry, ...]) -> tuple[AppEntry, ...]:
        ids = [a.id for a in value]
        if len(ids) != len(set(ids)):
            raise ValueError("app ids must be unique within a catalog")
        return value

    def app(self, app_id: str) -> AppEntry | None:
        """The entry with this id, or ``None``."""
        return next((a for a in self.apps if a.id == app_id), None)


def parse_version(value: str) -> tuple[int, int, int, tuple[int, str]]:
    """A sortable key of a semantic version; a pre-release sorts before its release."""
    match = _SEMVER.fullmatch(value)
    if match is None:
        raise ValueError(f"{value!r} is not a semantic version (1.2.3)")
    major, minor, patch, pre = match.groups()
    return int(major), int(minor), int(patch), (0, pre) if pre else (1, "")


def parse_index(data: bytes, limits: CatalogLimits | None = None) -> CatalogIndex:
    """Read an ``index.json`` under the limits; refuse anything that does not match."""
    limits = limits or CatalogLimits()
    if len(data) > limits.max_index_bytes:
        raise CatalogError("catalog_too_large", "The catalog index is larger than 1 MiB.")
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        # RecursionError: a deeply nested document below the size limit.
        raise CatalogError("catalog_invalid", "The catalog index is not valid JSON.") from exc
    if isinstance(raw, dict) and len(raw.get("apps") or []) > limits.max_apps:
        raise CatalogError("catalog_too_large", "The catalog lists too many apps.")
    try:
        index = CatalogIndex.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_context=False)[0]
        where = ".".join(str(p) for p in first["loc"])
        raise CatalogError("catalog_invalid", f"{where}: {first['msg']}"[:300]) from exc
    for entry in index.apps:
        if entry.size > limits.max_bundle_bytes:
            raise CatalogError("catalog_too_large", f"The bundle of {entry.id} is too large.")
    return index


def verify_bundle(data: bytes, entry: AppEntry, limits: CatalogLimits | None = None) -> None:
    """Refuse a bundle that is not exactly the one the index pins."""
    limits = limits or CatalogLimits()
    if len(data) > limits.max_bundle_bytes:
        raise CatalogError("catalog_too_large", "The bundle is larger than 10 MiB.")
    if hashlib.sha256(data).hexdigest() != entry.sha256:
        raise CatalogError(
            "catalog_hash_mismatch", "The bundle does not match the hash the catalog pins."
        )


def _class(value: Any) -> DataClass | None:
    try:
        return DataClass(str(value))
    except ValueError:
        return None


def requirements_of(manifest: Mapping[str, Any]) -> Requirements:  # noqa: PLR0912 - one branch per kind
    """What a manifest (as a mapping) asks of the platform.

    Read leniently: the checks judge whether the manifest is valid, this only
    lists what it names, so a broken manifest cannot hide a permission here.
    """
    raw_spec = manifest.get("spec")
    spec: Mapping[str, Any] = raw_spec if isinstance(raw_spec, Mapping) else {}
    connectors: dict[str, set[str]] = {}
    views: set[str] = set()
    flow: set[str] = set()
    models: set[str] = set()
    egress: set[str] = set()
    classes: set[DataClass] = set()
    media: set[str] = set()
    exports: set[str] = set()
    personal = False
    for permission in spec.get("permissions") or []:
        if not isinstance(permission, Mapping):
            continue
        kind = permission.get("kind")
        if kind == "tool":
            tools = connectors.setdefault(str(permission.get("connector")), set())
            tools.update(str(t) for t in permission.get("tools") or [])
        elif kind == "view":
            views.add(str(permission.get("view")))
        elif kind == "llm":
            models.update(str(m) for m in permission.get("models") or [])
        elif kind == "egress":
            targets = [str(t) for t in permission.get("targets") or []]
            if permission.get("channel") == "flow":
                flow.update(targets)
            else:
                egress.add(str(permission.get("channel")))
        elif kind == "media":
            media.update(str(c) for c in permission.get("capture") or [])
            if (cls := _class(permission.get("class"))) is not None:
                classes.add(cls)
        elif kind == "export":
            exports.update(str(f) for f in permission.get("formats") or [])
    raw_store = spec.get("store")
    store: Mapping[str, Any] = raw_store if isinstance(raw_store, Mapping) else {}
    for table in store.get("tables") or []:
        if not isinstance(table, Mapping):
            continue
        if (cls := _class(table.get("class"))) is not None:
            classes.add(cls)
        columns = [c for c in table.get("columns") or [] if isinstance(c, Mapping)]
        personal = personal or any(c.get("personal") is True for c in columns)
    personal = personal or any(c >= _PERSONAL for c in classes)
    return Requirements(
        connectors={c: tuple(sorted(t)) for c, t in sorted(connectors.items())},
        views=tuple(sorted(views)),
        flow=tuple(sorted(flow)),
        models=tuple(sorted(models)),
        egress=tuple(sorted(egress)),
        data_classes=tuple(sorted(classes, key=lambda c: c.rank)),
        personal_data=personal,
        media=tuple(sorted(media)),
        exports=tuple(sorted(exports)),
    )


def _manifest(files: Mapping[str, bytes]) -> dict[str, Any]:
    raw = files.get(MANIFEST_FILENAME)
    if raw is None:
        raise CatalogError("catalog_bundle_invalid", "The bundle has no manifest.")
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise CatalogError("catalog_bundle_invalid", "The manifest cannot be read.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("metadata"), dict):
        raise CatalogError("catalog_bundle_invalid", "The manifest has no metadata.")
    return data


def check_requirements(files: Mapping[str, bytes], entry: AppEntry) -> Requirements:
    """The bundle's requirements; refused when the card shows less than the bundle asks for."""
    actual = requirements_of(_manifest(files))
    if not entry.requires.covers(actual):
        raise CatalogError(
            "catalog_requirements_mismatch",
            "The app asks for more than the catalog shows on its card.",
        )
    return actual


def rewrite_manifest(
    files: Mapping[str, bytes], *, slug: str, name: str, team: str, origin: str
) -> dict[str, bytes]:
    """The bundle with the new app's slug, name and team and a private reach.

    Apps are unique by slug within an installation, and a taken-over app
    belongs to the person and her team, not to the catalog's example team.
    Reach always starts private: sharing is the person's decision, after the
    checks. Comments of the catalog's manifest are replaced by one line that
    says where the app came from.
    """
    if not re.fullmatch(SLUG_PATTERN, slug):
        raise ValueError("slug does not match the manifest slug pattern")
    data = _manifest(files)
    metadata = dict(data["metadata"])
    metadata.update(slug=slug, name=name, team=team)
    data["metadata"] = metadata
    spec = data.get("spec")
    if isinstance(spec, dict):
        visibility = spec.get("visibility")
        spec["visibility"] = {
            **(visibility if isinstance(visibility, dict) else {}),
            "reach": "private",
        }
        for key in ("groups", "users"):
            spec["visibility"].pop(key, None)
    header = f"# Taken over from the app catalog: {origin}.\n"
    text = header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    return {**files, MANIFEST_FILENAME: text.encode("utf-8")}


_BUILTIN: Final = "builtin"


def builtin_index() -> CatalogIndex:
    """The catalog that ships with Studio."""
    raw = resources.files(__package__).joinpath(_BUILTIN, "index.json").read_bytes()
    return parse_index(raw)


def builtin_bundle(entry: AppEntry) -> bytes:
    """The bundle bytes of a built-in entry (verified by the caller with :func:`verify_bundle`)."""
    return resources.files(__package__).joinpath(_BUILTIN, entry.bundle).read_bytes()
