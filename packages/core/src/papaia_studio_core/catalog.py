"""Read-only view of the connector, data-view and LLM catalogs.

Risk classification and policy evaluation need a handful of facts that the
control plane owns: the data class of each connector tool and data view, which
groups may use them, the connector auth mode and the location of each LLM
backend. This module defines that minimal, immutable projection so that the
core stays free of persistence concerns (spec section 5.3 "connector catalog
entry"). Anything missing from the view is treated as the highest data class.

Release 0.2 adds the connector fields ``context_assertion`` (S1),
``document_classification`` (S4) and ``knowledge_source`` (KM-4), the view
field ``identity_mode`` (S5) and :func:`check_connector_spec`, the shared
offline validation of connector configuration documents (M4: the old
``collections`` block is refused because no component ever enforced it).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from papaia_studio_core.classes import DataClass, max_class
from papaia_studio_core.manifest import NAME_PATTERN, Access, Manifest, MediaPermission
from papaia_studio_core.scopes import Scope, ScopeKind, scopes_from_manifest

__all__ = [
    "KNOWLEDGE_SOURCE_PATTERN",
    "REMOVED_CONNECTOR_KEYS",
    "AuthMode",
    "CatalogView",
    "ConfigError",
    "ConnectorEntry",
    "ContextAssertion",
    "DocClassResult",
    "DocumentClassification",
    "DocumentRule",
    "IdentityMode",
    "LlmLocation",
    "LlmModelEntry",
    "ToolEntry",
    "ViewEntry",
    "check_connector_spec",
    "passthrough_target_refused",
]

#: ``knowledge_source`` ids link a connector to an entry of the knowledge map (KM-4).
KNOWLEDGE_SOURCE_PATTERN: Final = r"^[a-z0-9][a-z0-9._-]{0,127}$"
_KNOWLEDGE_SOURCE: Final = re.compile(KNOWLEDGE_SOURCE_PATTERN)

#: Connector keys of release 0.1 that are refused with a dedicated code.
REMOVED_CONNECTOR_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {"collections": "connector.collections_removed"}
)

#: MCP paths of the workflow module (papaia Flow). It accepts only tokens for its
#: own audience, so a connector reaching them must exchange the person's token
#: and never pass it through (ADR-0066).
FLOW_MCP_PATHS: Final = ("/mcp/use", "/mcp/admin")


def passthrough_target_refused(url: str) -> bool:
    """Whether ``legacy_passthrough`` is refused for a connector at ``url``.

    True for the workflow module's MCP paths, whatever the data class: the
    person's token would reach it unchanged, with the audience of this platform.
    """
    path = urlsplit(url.strip()).path.rstrip("/").lower()
    return any(path == p or path.endswith(p) for p in FLOW_MCP_PATHS)


#: Whether the gateway sends the app context assertion (S1, ADR-0034).
ContextAssertion = Literal["off", "send"]


class AuthMode(StrEnum):
    """How a connector authenticates downstream calls (spec section 4)."""

    GATEWAY_STS = "gateway_sts"
    TOKEN_EXCHANGE = "token_exchange"  # noqa: S105 - identifier, not a credential
    SERVICE_VIEW = "service_view"
    LEGACY_PASSTHROUGH = "legacy_passthrough"


class IdentityMode(StrEnum):
    """Whose identity a data view runs with at the source (S5, ADR-0039).

    ``service``: the platform's own login; the person is limited only by
    groups, claim parameters and ``k_min``, so such views are marked and
    capped by ``preset.service_view_max_class``. ``user_context``: the
    platform login plus per-query person context that row-level security at
    the source evaluates. ``user_token``: the person's own exchanged token.
    """

    SERVICE = "service"
    USER_CONTEXT = "user_context"
    USER_TOKEN = "user_token"  # noqa: S105 - identifier, not a credential


class ConfigError(ValueError):
    """A catalog configuration document is invalid.

    ``code`` is a stable identifier (also the message key), so the CLI, the
    control plane and the console report the same refusal in the same words.
    """

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class LlmLocation(StrEnum):
    """Where an LLM backend processes data. Ordered by data-protection risk."""

    LOCAL = "local"
    EU = "eu"
    THIRD_COUNTRY = "third_country"


def _any_group(required: frozenset[str], groups: frozenset[str]) -> bool:
    """Empty requirement means "everyone in the tenant"; otherwise any-of."""
    return not required or not required.isdisjoint(groups)


@dataclass(frozen=True, slots=True)
class ToolEntry:
    """A pinned connector tool.

    ``max_access`` is what the tool can do downstream; a manifest that asks for
    less is fine, one that asks for more is an undeclared capability.
    """

    name: str
    data_class: DataClass
    max_access: Access = Access.READ
    required_groups: frozenset[str] = frozenset()
    #: Top-level property names of the pinned input schema (``None`` when
    #: the schema is not known); constraint keys are validated against it.
    input_properties: frozenset[str] | None = None

    def permits(self, groups: frozenset[str]) -> bool:
        """Whether a principal with ``groups`` may use this tool downstream."""
        return _any_group(self.required_groups, groups)


# ---------------------------------------------------------------------------
# Document classification (S4, ADR-0041)
# ---------------------------------------------------------------------------

_ATTRIBUTE_SEGMENT: Final = r"[A-Za-z_][A-Za-z0-9_]{0,63}"
_ATTRIBUTE_PATTERN: Final = rf"^{_ATTRIBUTE_SEGMENT}(?:\.{_ATTRIBUTE_SEGMENT}){{0,2}}$"
_ITEMS_PATTERN: Final = rf"^(?:{_ATTRIBUTE_SEGMENT})?$"


class _DocModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class DocumentRule(_DocModel):
    """One rule: items whose attribute contains ``match`` get at least ``class``."""

    match: Annotated[str, Field(min_length=1, max_length=200)]
    class_: DataClass = Field(alias="class")


@dataclass(frozen=True, slots=True)
class DocClassResult:
    """Classes of one tool result.

    ``item_classes`` holds one class per item in result order (empty when the
    result could not be read). ``result_class`` is the join of everything the
    result touched, including items a reader may not see: the frame label
    must rise for withheld items too, otherwise the withholding itself would
    be an oracle (ADR-0030). ``unreadable`` is true when the result or an item
    lacked the attribute; the caller then applies ``when_unreadable``.
    """

    item_classes: tuple[DataClass, ...]
    result_class: DataClass
    unreadable: bool


class DocumentClassification(_DocModel):
    """Per-item classification of tool results from result metadata (S4).

    Classes were set per tool in release 0.1, so a search that returned an HR
    document was labelled like any other document. Rules can only *raise* the
    class: an item's class is ``max(tool class, matching rule classes)``.
    """

    tools: tuple[Annotated[str, Field(pattern=NAME_PATTERN)], ...] = Field(
        min_length=1, max_length=64
    )
    #: Key of the item list in a result (``""`` = the result is one item), or a
    #: mapping from tool name to that key when the listed tools differ (ADR-0046).
    items: (
        Annotated[str, Field(pattern=_ITEMS_PATTERN)]
        | dict[
            Annotated[str, Field(pattern=NAME_PATTERN)],
            Annotated[str, Field(pattern=_ITEMS_PATTERN)],
        ]
    ) = "results"
    attribute: Annotated[str, Field(pattern=_ATTRIBUTE_PATTERN)]
    match_on: Literal["name", "id"] = "name"
    rules: tuple[DocumentRule, ...] = Field(min_length=1, max_length=256)
    when_unreadable: Literal["highest_rule_class", "refuse"] = "highest_rule_class"

    @field_validator("tools")
    @classmethod
    def _unique_tools(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("tools must be unique")
        return value

    @model_validator(mode="after")
    def _items_per_listed_tool(self) -> DocumentClassification:
        # A per-tool mapping must name exactly the listed tools: a missing tool
        # would silently fall back to some default key and misread its results.
        if isinstance(self.items, dict) and set(self.items) != set(self.tools):
            raise ValueError("items must name exactly the listed tools")
        return self

    def items_key(self, tool: str | None = None) -> str:
        """Item key for ``tool`` (``""`` = the result is one item).

        With a per-tool mapping and no or an unlisted tool, ``"results"`` is
        assumed; such a result is then usually unreadable and handled by
        ``when_unreadable``, which never lowers a class.
        """
        if isinstance(self.items, str):
            return self.items
        return self.items.get(tool or "", "results")

    @property
    def highest_rule_class(self) -> DataClass:
        """The class used for unreadable results in ``highest_rule_class`` mode."""
        return max_class(rule.class_ for rule in self.rules)

    def applies_to(self, tool: str) -> bool:
        """Whether results of ``tool`` are classified per item."""
        return tool in self.tools

    def _values(self, item: Any) -> list[str] | None:
        current: Any = item
        for part in self.attribute.split("."):
            if not isinstance(current, Mapping) or part not in current:
                return None
            current = current[part]
        raw: Sequence[Any] = current if isinstance(current, list | tuple) else [current]
        values: list[str] = []
        for value in raw:
            if isinstance(value, Mapping):
                value = value.get(self.match_on)  # noqa: PLW2901 - unwrap {"id","name"} objects
            if isinstance(value, bool) or not isinstance(value, str | int):
                return None
            values.append(str(value))
        return values

    def item_class(self, item: Any, tool_class: DataClass) -> DataClass | None:
        """Class of one item, or ``None`` when its attribute cannot be read."""
        values = self._values(item)
        if values is None:
            return None
        wanted = {v.casefold() for v in values}
        result = tool_class
        for rule in self.rules:
            if rule.match.casefold() in wanted:
                result = max(result, rule.class_)
        return result

    def classify_result(
        self, result: Any, tool_class: DataClass, *, tool: str | None = None
    ) -> DocClassResult:
        """Classify a parsed tool result (MCP ``structuredContent`` or parsed JSON text).

        Unreadable parts never lower anything: the result class is at least the
        tool class, and in ``highest_rule_class`` mode at least the highest rule.
        """
        key = self.items_key(tool)
        if not key:
            raw_items: Any = [result]
        elif isinstance(result, Mapping):
            raw_items = result.get(key)
        else:
            raw_items = None
        if not isinstance(raw_items, list):
            return self._unreadable(tool_class, ())
        classes: list[DataClass] = []
        unreadable = False
        for item in raw_items:
            found = self.item_class(item, tool_class)
            if found is None:
                unreadable = True
                found = max(tool_class, self.highest_rule_class)
            classes.append(found)
        if unreadable:
            return self._unreadable(tool_class, tuple(classes))
        return DocClassResult(tuple(classes), max_class(classes, default=tool_class), False)

    def _unreadable(self, tool_class: DataClass, classes: tuple[DataClass, ...]) -> DocClassResult:
        floor = max(tool_class, self.highest_rule_class)
        return DocClassResult(classes, max_class(classes, default=floor), True)


@dataclass(frozen=True, slots=True)
class ConnectorEntry:
    """A registered connector with its pinned tools.

    ``context_assertion`` says whether the gateway sends the signed app context
    (S1); it only has an effect for ``token_exchange`` and
    ``legacy_passthrough`` connectors, see :attr:`sends_context_assertion`.
    """

    connector_id: str
    auth_mode: AuthMode = AuthMode.GATEWAY_STS
    tools: Mapping[str, ToolEntry] = field(default_factory=lambda: MappingProxyType({}))
    context_assertion: ContextAssertion = "send"
    document_classification: DocumentClassification | None = None
    knowledge_source: str | None = None
    #: ``platform:<addon>/<id>@<version>`` when connected from the platform
    #: services catalogue (ADR-0070); the ``source`` kill level matches on it.
    origin: str | None = None
    #: The catalogue no longer offers the origin: every call is refused.
    source_missing: bool = False

    def __post_init__(self) -> None:
        if self.knowledge_source is not None and not _KNOWLEDGE_SOURCE.fullmatch(
            self.knowledge_source
        ):
            raise ValueError("knowledge_source does not match the id pattern")

    @classmethod
    def of(
        cls,
        connector_id: str,
        tools: Iterable[ToolEntry],
        auth_mode: AuthMode = AuthMode.GATEWAY_STS,
        *,
        context_assertion: ContextAssertion = "send",
        document_classification: DocumentClassification | None = None,
        knowledge_source: str | None = None,
        origin: str | None = None,
        source_missing: bool = False,
    ) -> ConnectorEntry:
        """Build an entry from a list of tools."""
        return cls(
            connector_id,
            auth_mode,
            MappingProxyType({t.name: t for t in tools}),
            context_assertion,
            document_classification,
            knowledge_source,
            origin,
            source_missing,
        )

    @property
    def sends_context_assertion(self) -> bool:
        """Whether the gateway adds the app context header to tool calls.

        Never for ``gateway_sts`` (the token already carries the app claims)
        and never for ``service_view`` (no person behind the call).
        """
        return self.context_assertion == "send" and self.auth_mode in {
            AuthMode.TOKEN_EXCHANGE,
            AuthMode.LEGACY_PASSTHROUGH,
        }


@dataclass(frozen=True, slots=True)
class ViewEntry:
    """An admin-curated data view.

    ``aggregating`` views only ever return groups of at least ``k_min`` rows;
    employee data may only reach apps through such views (spec section 6.2).
    """

    name: str
    data_class: DataClass
    required_groups: frozenset[str] = frozenset()
    aggregating: bool = False
    k_min: int | None = None
    #: Derived from the data source (S5). ``service`` views run with platform
    #: rights and are capped by ``preset.service_view_max_class``.
    identity_mode: IdentityMode = IdentityMode.SERVICE

    def permits(self, groups: frozenset[str]) -> bool:
        """Whether a principal with ``groups`` may use this view."""
        return _any_group(self.required_groups, groups)

    @property
    def runs_with_platform_rights(self) -> bool:
        """True for ``service`` views (marked "runs with platform rights" in the UI)."""
        return self.identity_mode is IdentityMode.SERVICE


@dataclass(frozen=True, slots=True)
class LlmModelEntry:
    """A logical model alias in the LLM catalog."""

    alias: str
    location: LlmLocation
    max_class: DataClass
    required_groups: frozenset[str] = frozenset()
    #: The platform catalog gives the route no usable class: no request at all
    #: (fail closed, :mod:`papaia_studio_core.model_routes`).
    closed: bool = False

    def permits(self, groups: frozenset[str]) -> bool:
        """Whether a principal with ``groups`` may use this model."""
        return _any_group(self.required_groups, groups)


@dataclass(frozen=True, slots=True)
class CatalogView:
    """Immutable lookup of everything risk and policy need from the catalogs."""

    connectors: Mapping[str, ConnectorEntry] = field(default_factory=lambda: MappingProxyType({}))
    views: Mapping[str, ViewEntry] = field(default_factory=lambda: MappingProxyType({}))
    llm_models: Mapping[str, LlmModelEntry] = field(default_factory=lambda: MappingProxyType({}))

    @classmethod
    def of(
        cls,
        connectors: Iterable[ConnectorEntry] = (),
        views: Iterable[ViewEntry] = (),
        llm_models: Iterable[LlmModelEntry] = (),
    ) -> CatalogView:
        """Build a catalog view from entry lists."""
        return cls(
            MappingProxyType({c.connector_id: c for c in connectors}),
            MappingProxyType({v.name: v for v in views}),
            MappingProxyType({m.alias: m for m in llm_models}),
        )

    def tool(self, scope: Scope) -> ToolEntry | None:
        """Catalog entry for a tool scope, if pinned."""
        connector = self.connectors.get(scope.connector or "")
        if connector is None or scope.tool_name is None:
            return None
        return connector.tools.get(scope.tool_name)

    def connector_for(self, scope: Scope) -> ConnectorEntry | None:
        """Connector of a tool scope, if registered."""
        return self.connectors.get(scope.connector or "")

    def class_of(  # noqa: PLR0911 - one return per scope kind
        self, scope: Scope, manifest: Manifest | None = None
    ) -> DataClass:
        """Data class touched by a scope; unknown resources are the highest class.

        Store scopes take the class of the declared table (needs ``manifest``).
        LLM, export and egress scopes carry no class of their own: their
        sensitivity is the class of the data that flows through them, which
        callers derive with :meth:`data_class_of_manifest`.
        """
        if scope.kind is ScopeKind.TOOL:
            entry = self.tool(scope)
            return entry.data_class if entry is not None else DataClass.highest()
        if scope.kind is ScopeKind.VIEW:
            view = self.views.get(scope.resource)
            return view.data_class if view is not None else DataClass.highest()
        if scope.kind in {ScopeKind.STORE, ScopeKind.OFFLINE}:
            if manifest is None:
                return DataClass.highest()
            for table in manifest.spec.store.tables:
                if table.name == scope.resource:
                    return table.effective_class
            return DataClass.highest()
        if scope.kind is ScopeKind.MEDIA:
            # The declared class of the media permission labels every capture;
            # a missing class is unknown and therefore the highest.
            if manifest is None:
                return DataClass.highest()
            declared = [
                p.class_
                for p in manifest.permissions_of(MediaPermission)
                if scope.resource in {c.value for c in p.capture}
            ]
            if not declared or any(c is None for c in declared):
                return DataClass.highest()
            return max_class(c for c in declared if c is not None)
        if scope.kind is ScopeKind.ASSISTANT:
            return self.assistant_query_class(scope.resource, manifest)
        return DataClass.PUBLIC

    def assistant_query_class(self, name: str, manifest: Manifest | None) -> DataClass:
        """Class of what an assistant query returns (ADR-0072); unknown is the highest.

        A view query takes the view's class, a table query the table floor and
        the selected columns.
        """
        query = manifest.assistant_query(name) if manifest is not None else None
        if manifest is None or query is None:
            return DataClass.highest()
        if query.source.view is not None:
            view = self.views.get(query.source.view)
            return view.data_class if view is not None else DataClass.highest()
        found = manifest.table_query_class(query)
        return found if found is not None else DataClass.highest()

    def data_class_of_manifest(self, manifest: Manifest) -> DataClass:
        """Highest class of any data source (tool, view, store) the app declares."""
        result = manifest.store_class
        for scope in scopes_from_manifest(manifest):
            if scope.kind in CLASSED_SCOPE_KINDS:
                result = max(result, self.class_of(scope, manifest))
        return result


#: Scope kinds that touch data of a class of their own (as opposed to LLM,
#: export and egress scopes, whose class is that of the data flowing through).
CLASSED_SCOPE_KINDS: Final = frozenset(
    {ScopeKind.TOOL, ScopeKind.VIEW, ScopeKind.STORE, ScopeKind.MEDIA, ScopeKind.OFFLINE}
)


def check_connector_spec(spec: Mapping[str, Any]) -> None:
    """Offline validation of the 0.2 connector fields of a configuration document.

    Shared by ``papaia-studio admin apply`` and the control plane so both refuse
    the same documents with the same codes. Fields the core does not model
    (URL, transport, timeouts) are left to the control plane's schema.
    """
    for key, code in REMOVED_CONNECTOR_KEYS.items():
        if key in spec:
            raise ConfigError(
                code,
                f"spec.{key} is no longer supported: it never restricted anything; use "
                "document_classification or keep such documents out of connected sources",
            )
    url = spec.get("url")
    if (
        spec.get("auth_mode") == AuthMode.LEGACY_PASSTHROUGH.value
        and isinstance(url, str)
        and passthrough_target_refused(url)
    ):
        raise ConfigError(
            "connector.passthrough_to_flow_refused",
            "spec.auth_mode legacy_passthrough is refused for the workflow module's MCP paths "
            "(/mcp/use, /mcp/admin); use token_exchange to its audience",
        )
    source = spec.get("knowledge_source")
    if source is not None and (
        not isinstance(source, str) or not _KNOWLEDGE_SOURCE.fullmatch(source)
    ):
        raise ConfigError(
            "connector.knowledge_source_invalid", "spec.knowledge_source is not a valid id"
        )
    assertion = spec.get("context_assertion", "send")
    if assertion not in {"off", "send"}:
        raise ConfigError(
            "connector.context_assertion_invalid", "spec.context_assertion must be off or send"
        )
    classification = spec.get("document_classification")
    if classification is not None:
        try:
            DocumentClassification.model_validate(classification)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            raise ConfigError(
                "connector.document_classification_invalid",
                f"spec.document_classification.{where}: {first['msg']}"
                if where
                else str(first["msg"]),
            ) from exc
