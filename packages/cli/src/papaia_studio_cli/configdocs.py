"""Configuration-as-code documents (``papaia-studio admin apply`` / ``export``).

Documents follow the Kubernetes-like envelope used throughout the docs
(``apiVersion: papaia-studio/v1``, ``kind``, ``metadata.name``, ``spec``); see
docs/guides/admin.md and docs/operations/configuration.md. The CLI validates
the envelope and everything the core library can validate offline (presets
with their floors, data classes, access levels), then hands each document to
the control plane, which owns the full schema and the four-eyes workflow.

YAML is read with the same hardening as manifests: no aliases (no "billion
laughs"), no duplicate keys, bounded size.

:func:`catalog_from_documents` turns ``Connector``, ``View`` and
``LlmBackend`` documents into the core's :class:`~papaia_studio_core.catalog.CatalogView`,
so that ``papaia-studio check --catalog`` and the builder MCP server evaluate
apps against the same catalog the server uses.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

import yaml
from pydantic import ValidationError

from papaia_studio_core.approvals import ApprovalRules
from papaia_studio_core.catalog import (
    KNOWLEDGE_SOURCE_PATTERN,
    AuthMode,
    CatalogView,
    ConnectorEntry,
    DocumentClassification,
    IdentityMode,
    LlmLocation,
    LlmModelEntry,
    ToolEntry,
    ViewEntry,
    check_connector_spec,
)
from papaia_studio_core.catalog import ConfigError as CoreConfigError
from papaia_studio_core.channels import RESERVED_BUILDER_CLIENTS
from papaia_studio_core.classes import DataClass, parse_data_class, strict_data_class
from papaia_studio_core.manifest import API_VERSION, Access
from papaia_studio_core.presets import Preset, PresetError

__all__ = [
    "APPLY_ORDER",
    "EXPORTABLE",
    "MAX_CONFIG_BYTES",
    "ConfigDocument",
    "ConfigError",
    "ConfigKind",
    "catalog_from_documents",
    "document_name",
    "dump_documents",
    "load_documents",
    "load_path",
]

MAX_CONFIG_BYTES: Final = 1024 * 1024
#: The only placeholder ``apply`` expands: ``${OIDC_ISSUER}`` at the start of a
#: connector's ``spec.token_exchange.token_endpoint``, from the ``OIDC_ISSUER``
#: environment variable (the add-on's ``.env``). Same rule as the seed loader.
ISSUER_PLACEHOLDER: Final = "${OIDC_ISSUER}"
_NAME: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_CLIENT_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_CLIENT_NAME_MAX: Final = 120


class ConfigKind(StrEnum):
    """Supported configuration kinds.

    The ``spec`` of a document uses the field names of the control plane's
    request schema for that collection (``ConnectorIn``, ``ViewIn``,
    ``LlmModelIn``, ``DataSourceIn``; the schema wins where documentation
    examples differ). ``LlmBackend`` is the older per-backend form; the CLI
    converts it to ``LlmModel`` aliases. ``RoleMapping`` and ``BuilderClient``
    are validated offline but not applied (ADR-0022): the role mapping is a
    gateway setting, a chat client is registered in the console or with
    ``PUT /config/builder-clients/<client id>`` (ADR-0099). ``ApprovalRules``
    has the single name ``default`` (ADR-0109).
    """

    PRESET = "Preset"
    DATA_SOURCE = "DataSource"
    CONNECTOR = "Connector"
    VIEW = "View"
    LLM_MODEL = "LlmModel"
    LLM_BACKEND = "LlmBackend"
    ROLE_MAPPING = "RoleMapping"
    BUILDER_CLIENT = "BuilderClient"
    APPROVAL_RULES = "ApprovalRules"

    @property
    def collection(self) -> str | None:
        """Path segment of the control-plane collection (``None``: not API-managed)."""
        return _COLLECTIONS[self]


_COLLECTIONS: Final[dict[ConfigKind, str | None]] = {
    ConfigKind.PRESET: "presets",
    ConfigKind.DATA_SOURCE: "data-sources",
    ConfigKind.CONNECTOR: "connectors",
    ConfigKind.VIEW: "views",
    ConfigKind.LLM_MODEL: "llm-models",
    ConfigKind.LLM_BACKEND: "llm-models",
    ConfigKind.ROLE_MAPPING: None,
    ConfigKind.BUILDER_CLIENT: None,
    ConfigKind.APPROVAL_RULES: "approval-rules",
}

#: Apply order: what others refer to goes first (views reference data
#: sources, tools belong to connectors).
APPLY_ORDER: Final = (
    ConfigKind.ROLE_MAPPING,
    ConfigKind.PRESET,
    ConfigKind.DATA_SOURCE,
    ConfigKind.CONNECTOR,
    ConfigKind.VIEW,
    ConfigKind.LLM_MODEL,
    ConfigKind.LLM_BACKEND,
    ConfigKind.BUILDER_CLIENT,
    # After the connections and sources its additional rules name.
    ConfigKind.APPROVAL_RULES,
)

#: Kinds ``admin export`` can read back from the API.
EXPORTABLE: Final = (
    ConfigKind.PRESET,
    ConfigKind.DATA_SOURCE,
    ConfigKind.CONNECTOR,
    ConfigKind.VIEW,
    ConfigKind.LLM_MODEL,
    ConfigKind.APPROVAL_RULES,
)


class ConfigError(ValueError):
    """A configuration document is invalid; ``source`` names file and document.

    ``code`` is set when the core names the problem (for example
    ``connector.collections_removed``), so callers can show the translated
    message instead of the English detail.
    """

    def __init__(self, source: str, problem: str, code: str | None = None) -> None:
        super().__init__(f"{source}: {problem}")
        self.source = source
        self.problem = problem
        self.code = code


@dataclass(frozen=True, slots=True)
class ConfigDocument:
    """One validated document."""

    kind: ConfigKind
    name: str
    body: Mapping[str, Any]
    source: str


class _Loader(yaml.SafeLoader):
    """Safe loader without aliases and without duplicate keys."""

    def compose_node(self, parent: yaml.Node | None, index: int) -> yaml.Node | None:
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()  # type: ignore[no-untyped-call]
            raise yaml.constructor.ConstructorError(
                None, None, "aliases are not allowed", event.start_mark
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _check_class(value: Any, source: str, where: str) -> None:
    if not isinstance(value, str) or value not in {c.value for c in DataClass}:
        raise ConfigError(source, f"{where} must be one of the data classes")


def _check_connector(spec: Mapping[str, Any], source: str) -> None:
    # The core check comes first: a removed field (``collections``, M4) must be
    # refused before anything is uploaded, with the same code the server uses.
    try:
        check_connector_spec(spec)
    except CoreConfigError as exc:
        raise ConfigError(source, exc.detail, exc.code) from exc
    mode = spec.get("auth_mode", AuthMode.GATEWAY_STS.value)
    if mode not in {m.value for m in AuthMode}:
        raise ConfigError(source, "spec.auth_mode is not a known auth mode")
    tools = spec.get("tools", [])
    if not isinstance(tools, list):
        raise ConfigError(source, "spec.tools must be a list")
    for index, tool in enumerate(tools):
        where = f"spec.tools[{index}]"
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            raise ConfigError(source, f"{where} needs a name")
        if tool.get("access", "read") not in {a.value for a in Access}:
            raise ConfigError(source, f"{where}.access must be read, write or delete")
        tool_class = str(tool.get("data_class", tool.get("class")))
        _check_class(tool_class, source, f"{where}.data_class")
        if mode == AuthMode.LEGACY_PASSTHROUGH and DataClass(tool_class) >= DataClass.PERSONAL:
            raise ConfigError(
                source, f"{where}: legacy_passthrough is forbidden for classes from personal up"
            )


_DATA_SOURCE_KINDS: Final = frozenset({"postgres", "mssql", "rest", "file", "powerbi"})


def _check_data_source(spec: Mapping[str, Any], source: str) -> None:
    """Offline checks of contract section 2.3 (kinds, identity, REST dialect)."""
    kind = spec.get("kind")
    if kind not in _DATA_SOURCE_KINDS:
        raise ConfigError(source, "spec.kind must be postgres, mssql, rest, file or powerbi")
    identity = spec.get("identity", IdentityMode.SERVICE.value)
    if identity not in {m.value for m in IdentityMode}:
        raise ConfigError(source, "spec.identity must be service, user_context or user_token")
    if identity == IdentityMode.USER_CONTEXT and kind != "postgres":
        raise ConfigError(source, "spec.identity user_context is only available for postgres")
    if identity == IdentityMode.USER_TOKEN and not isinstance(spec.get("token_exchange"), dict):
        raise ConfigError(source, "spec.identity user_token needs a token_exchange block")
    if "dialect" in spec and (kind != "rest" or spec["dialect"] not in {"plain", "odata"}):
        raise ConfigError(source, "spec.dialect must be plain or odata and only for rest")


def _check_llm_model(spec: Mapping[str, Any], source: str) -> None:
    backends = spec.get("backends")
    if not isinstance(backends, list) or not backends:
        raise ConfigError(source, "spec.backends must list at least one backend")
    for index, backend in enumerate(backends):
        where = f"spec.backends[{index}]"
        if not isinstance(backend, dict):
            raise ConfigError(source, f"{where} must be a mapping")
        if backend.get("location") not in {loc.value for loc in LlmLocation}:
            raise ConfigError(source, f"{where}.location must be local, eu or third_country")
        _check_class(backend.get("max_class"), source, f"{where}.max_class")
        if not isinstance(backend.get("images", False), bool):
            raise ConfigError(source, f"{where}.images must be true or false")


def _check_builder_client(name: str, spec: Mapping[str, Any], source: str) -> None:
    """The control plane's schema of a registered chat client (``BuilderClientSpec``, ADR-0099)."""
    if not _CLIENT_ID.fullmatch(name):
        raise ConfigError(source, "metadata.name must be a client id in lower case")
    if name in RESERVED_BUILDER_CLIENTS:
        raise ConfigError(source, f"{name} belongs to a program of the platform itself")
    unknown = sorted(set(spec) - {"name", "class_ceiling", "enabled"})
    if unknown:
        raise ConfigError(source, f"unknown fields in spec: {', '.join(unknown)}")
    label = spec.get("name")
    if not isinstance(label, str) or not 1 <= len(label) <= _CLIENT_NAME_MAX:
        raise ConfigError(source, "spec.name must name the program (1 to 120 characters)")
    if not isinstance(spec.get("enabled", True), bool):
        raise ConfigError(source, "spec.enabled must be true or false")
    ceiling = spec.get("class_ceiling", DataClass.INTERNAL.value)
    _check_class(ceiling, source, "spec.class_ceiling")
    if DataClass(ceiling) > DataClass.INTERNAL:
        raise ConfigError(
            source, "spec.class_ceiling may be at most internal for external builder clients"
        )


def _validate(  # noqa: PLR0912 - one branch per kind
    kind: ConfigKind, name: str, doc: Mapping[str, Any], source: str
) -> None:
    spec = doc.get("spec")
    if not isinstance(spec, dict):
        raise ConfigError(source, "spec must be a mapping")
    if kind is ConfigKind.PRESET:
        # The preset model carries its own name; metadata.name is authoritative.
        try:
            Preset.model_validate({**spec, "name": name})
        except (ValidationError, PresetError) as exc:
            raise ConfigError(source, f"invalid preset: {_first_error(exc)}") from exc
    elif kind is ConfigKind.CONNECTOR:
        _check_connector(spec, source)
    elif kind is ConfigKind.VIEW:
        _check_class(spec.get("data_class", spec.get("class")), source, "spec.data_class")
        k = spec.get("k_min", spec.get("min_group_size"))
        if k is not None and (not isinstance(k, int) or isinstance(k, bool) or k < 1):
            raise ConfigError(source, "spec.k_min must be a positive integer or null")
    elif kind is ConfigKind.LLM_MODEL:
        _check_llm_model(spec, source)
    elif kind is ConfigKind.DATA_SOURCE:
        _check_data_source(spec, source)
    elif kind is ConfigKind.LLM_BACKEND:
        if spec.get("location") not in {loc.value for loc in LlmLocation}:
            raise ConfigError(source, "spec.location must be local, eu or third_country")
        _check_class(spec.get("max_class"), source, "spec.max_class")
        if not isinstance(spec.get("models"), dict) or not spec["models"]:
            raise ConfigError(source, "spec.models must map at least one alias to a model")
        if not isinstance(spec.get("images", False), bool):
            raise ConfigError(source, "spec.images must be true or false")
    elif kind is ConfigKind.APPROVAL_RULES:
        if name != "default":
            raise ConfigError(source, "metadata.name of ApprovalRules must be default")
        try:
            ApprovalRules.model_validate(spec)
        except ValidationError as exc:
            raise ConfigError(source, f"invalid approval rules: {_first_error(exc)}") from exc
    elif kind is ConfigKind.BUILDER_CLIENT:
        _check_builder_client(name, spec, source)


def _first_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first["loc"])
        return f"{location}: {first['msg']}" if location else str(first["msg"])
    return str(exc)


def _expand_issuer(doc: dict[str, Any], where: str) -> None:
    spec = doc.get("spec")
    exchange = spec.get("token_exchange") if isinstance(spec, dict) else None
    endpoint = exchange.get("token_endpoint") if isinstance(exchange, dict) else None
    if not isinstance(endpoint, str) or ISSUER_PLACEHOLDER not in endpoint:
        return
    issuer = os.environ.get("OIDC_ISSUER", "").strip()
    if not issuer:
        raise ConfigError(where, "token_endpoint uses ${OIDC_ISSUER}: set OIDC_ISSUER first")
    if not endpoint.startswith(ISSUER_PLACEHOLDER):
        raise ConfigError(where, "${OIDC_ISSUER} must start spec.token_exchange.token_endpoint")
    assert isinstance(exchange, dict)  # noqa: S101 - narrowed above
    exchange["token_endpoint"] = issuer.rstrip("/") + endpoint[len(ISSUER_PLACEHOLDER) :]


def load_documents(text: str, source: str) -> list[ConfigDocument]:
    """Parse and validate all documents of one YAML stream."""
    if len(text.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ConfigError(source, "file is larger than 1 MiB")
    try:
        raw_docs = list(yaml.load_all(text, Loader=_Loader))  # noqa: S506 - SafeLoader subclass
    except yaml.YAMLError as exc:
        raise ConfigError(source, f"YAML error: {exc}") from exc
    result: list[ConfigDocument] = []
    for index, doc in enumerate(raw_docs):
        where = f"{source}#{index + 1}"
        if doc is None:
            continue
        if not isinstance(doc, dict):
            raise ConfigError(where, "a document must be a mapping")
        if doc.get("apiVersion") != API_VERSION:
            raise ConfigError(where, f"apiVersion must be {API_VERSION}")
        try:
            kind = ConfigKind(str(doc.get("kind")))
        except ValueError as exc:
            known = ", ".join(k.value for k in ConfigKind)
            raise ConfigError(where, f"kind must be one of {known}") from exc
        metadata = doc.get("metadata")
        name = metadata.get("name") if isinstance(metadata, dict) else None
        if not isinstance(name, str) or not _NAME.match(name):
            raise ConfigError(where, "metadata.name is missing or not a valid name")
        if kind is ConfigKind.CONNECTOR:
            _expand_issuer(doc, where)
        _validate(kind, name, doc, where)
        result.append(ConfigDocument(kind, name, doc, where))
    return result


def load_path(path: Path) -> list[ConfigDocument]:
    """Documents from a file or, recursively, from all ``*.yaml``/``*.yml`` in a directory.

    Duplicate ``(kind, name)`` pairs are rejected: applying both would make the
    result depend on file order.
    """
    if path.is_dir():
        files = sorted(p for p in path.rglob("*") if p.suffix in {".yaml", ".yml"} and p.is_file())
    elif path.is_file():
        files = [path]
    else:
        raise ConfigError(str(path), "no such file or directory")
    documents: list[ConfigDocument] = []
    seen: dict[tuple[ConfigKind, str], str] = {}
    for file in files:
        if file.is_symlink():
            raise ConfigError(str(file), "symbolic links are not followed")
        if file.stat().st_size > MAX_CONFIG_BYTES:
            raise ConfigError(str(file), "file is larger than 1 MiB")
        for doc in load_documents(file.read_text(encoding="utf-8"), str(file)):
            key = (doc.kind, doc.name)
            if key in seen:
                raise ConfigError(doc.source, f"duplicate {doc.kind.value} also in {seen[key]}")
            seen[key] = doc.source
            documents.append(doc)
    order = {kind: index for index, kind in enumerate(APPLY_ORDER)}
    return sorted(documents, key=lambda d: (order[d.kind], d.name))


def dump_documents(documents: Iterable[Mapping[str, Any]]) -> str:
    """Multi-document YAML for export (stable key order as received)."""
    return yaml.safe_dump_all(
        [dict(d) for d in documents], sort_keys=False, allow_unicode=True, explicit_start=True
    )


def document_name(doc: Mapping[str, Any]) -> str | None:
    """``metadata.name`` if it is a valid name (safe as a file name), else ``None``."""
    metadata = doc.get("metadata")
    name = metadata.get("name") if isinstance(metadata, Mapping) else None
    return name if isinstance(name, str) and _NAME.match(name) else None


def _groups(value: Any) -> frozenset[str]:
    if isinstance(value, dict):
        value = value.get("groups")
    if isinstance(value, list):
        return frozenset(str(v) for v in value)
    return frozenset()


def _source_identities(documents: Iterable[Mapping[str, Any]]) -> dict[str, IdentityMode]:
    result: dict[str, IdentityMode] = {}
    for doc in documents:
        metadata, spec = doc.get("metadata"), doc.get("spec")
        if doc.get("kind") != ConfigKind.DATA_SOURCE.value or not isinstance(spec, dict):
            continue
        name = metadata.get("name") if isinstance(metadata, dict) else None
        try:
            identity = IdentityMode(spec.get("identity", IdentityMode.SERVICE.value))
        except ValueError:
            identity = IdentityMode.SERVICE  # fail closed: the capped mode
        if isinstance(name, str):
            result[name] = identity
    return result


def catalog_from_documents(documents: Iterable[Mapping[str, Any]]) -> CatalogView:
    """Build the core catalog view from ``Connector``, ``View`` and ``LlmBackend`` documents.

    Unknown classes become the highest class (core rule); other kinds are
    ignored. Malformed entries are skipped rather than guessed, which also
    makes the resources they describe count as unknown, i.e. highest class.
    A view's ``identity_mode`` is derived from its data source (S5); without a
    known source it is ``service``, the mode the preset caps.
    """
    documents = list(documents)
    identities = _source_identities(documents)
    connectors: list[ConnectorEntry] = []
    views: list[ViewEntry] = []
    models: list[LlmModelEntry] = []
    for doc in documents:
        kind = doc.get("kind")
        metadata = doc.get("metadata")
        spec = doc.get("spec")
        name = metadata.get("name") if isinstance(metadata, dict) else None
        if not isinstance(name, str) or not isinstance(spec, dict):
            continue
        if kind == ConfigKind.CONNECTOR.value:
            connectors.append(_connector_entry(name, spec))
        elif kind == ConfigKind.VIEW.value:
            k_min = spec.get("k_min", spec.get("min_group_size"))
            k = k_min if isinstance(k_min, int) and not isinstance(k_min, bool) else None
            views.append(
                ViewEntry(
                    name=name,
                    data_class=parse_data_class(spec.get("data_class", spec.get("class"))),
                    required_groups=_groups(spec.get("required_groups")),
                    aggregating=spec.get("aggregating") is True or k is not None,
                    k_min=k,
                    identity_mode=identities.get(str(spec.get("source")), IdentityMode.SERVICE),
                )
            )
        elif kind == ConfigKind.LLM_MODEL.value:
            entry = _llm_model_entry(name, spec)
            if entry is not None:
                models.append(entry)
        elif kind == ConfigKind.LLM_BACKEND.value:
            try:
                location = LlmLocation(str(spec.get("location")))
            except ValueError:
                continue
            aliases = spec.get("models")
            ceiling = strict_data_class(spec.get("max_class"))
            for alias in aliases if isinstance(aliases, dict) else {}:
                models.append(
                    LlmModelEntry(
                        alias=str(alias),
                        location=location,
                        max_class=DataClass.PUBLIC if ceiling is None else ceiling,
                        required_groups=_groups(spec.get("required_groups")),
                        closed=ceiling is None,
                    )
                )
    return CatalogView.of(connectors, views, models)


def _connector_entry(name: str, spec: Mapping[str, Any]) -> ConnectorEntry:
    try:
        mode = AuthMode(spec.get("auth_mode", AuthMode.GATEWAY_STS.value))
    except ValueError:
        mode = AuthMode.LEGACY_PASSTHROUGH  # fail closed: the most restricted mode
    tools: list[ToolEntry] = []
    raw_tools = spec.get("tools")
    for tool in raw_tools if isinstance(raw_tools, list) else []:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            continue
        try:
            access = Access(tool.get("access", Access.READ.value))
        except ValueError:
            access = Access.DELETE
        tools.append(
            ToolEntry(
                name=tool["name"],
                data_class=parse_data_class(tool.get("data_class", tool.get("class"))),
                max_access=access,
                required_groups=_groups(tool.get("required_groups", tool.get("groups"))),
            )
        )
    raw_rules = spec.get("document_classification")
    try:
        rules = DocumentClassification.model_validate(raw_rules) if raw_rules is not None else None
    except ValidationError:
        rules = None  # validated by _check_connector; never guessed here
    source = spec.get("knowledge_source")
    return ConnectorEntry.of(
        name,
        tools,
        mode,
        context_assertion="off" if spec.get("context_assertion") == "off" else "send",
        document_classification=rules,
        knowledge_source=(
            source
            if isinstance(source, str) and re.fullmatch(KNOWLEDGE_SOURCE_PATTERN, source)
            else None
        ),
    )


_LOCATION_ORDER: Final = (LlmLocation.LOCAL, LlmLocation.EU, LlmLocation.THIRD_COUNTRY)


def _llm_model_entry(alias: str, spec: Mapping[str, Any]) -> LlmModelEntry | None:
    """One alias over several backends, rated by its weakest backend.

    The gateway may route to any enabled backend of an alias, so for checks
    the alias counts as far away as its most remote backend and as permissive
    only as its most restrictive ``max_class``. Malformed backends make the
    whole alias unknown (skipped), which the core rates as highest class. A
    backend class that is not exactly a name of the scale (or missing) closes
    the alias: it takes no request, never the highest class.
    """
    backends = spec.get("backends")
    if not isinstance(backends, list) or not backends:
        return None
    locations: list[LlmLocation] = []
    classes: list[DataClass | None] = []
    for backend in backends:
        if not isinstance(backend, dict):
            return None
        try:
            locations.append(LlmLocation(str(backend.get("location"))))
        except ValueError:
            return None
        classes.append(strict_data_class(backend.get("max_class")))
    known = [c for c in classes if c is not None]
    closed = len(known) != len(classes)
    return LlmModelEntry(
        alias=alias,
        location=max(locations, key=_LOCATION_ORDER.index),
        max_class=DataClass.PUBLIC if closed else min(known),
        required_groups=_groups(spec.get("required_groups")),
        closed=closed,
    )
