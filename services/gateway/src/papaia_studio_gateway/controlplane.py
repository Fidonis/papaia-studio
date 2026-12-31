"""Client and wire models for the control plane's internal API (spec section 8).

The gateway consumes four gateway-only endpoints under ``/internal/v1``. They
are authenticated with mTLS or a shared bearer secret and are never exposed to
browsers. The JSON shapes below are the contract (see ADR-0016); every model is
closed (``extra="forbid"``) so that a contract change fails loudly at the
boundary instead of being half-understood.

=========================================  ======================================
``GET /internal/v1/killswitch/version``     ``{"version": int, "policy_version": int}``
``GET /internal/v1/killswitch``             :class:`KillSwitchDocument`
``GET /internal/v1/policy-bundle?tenant=``  :class:`PolicyBundle`
``GET /internal/v1/releases/resolve``       :class:`ReleaseDocument` (404 if unknown)
``/internal/v1/tenants/{t}/builder-clients``  :class:`BuilderRegistration` list (ADR-0099)
``POST /internal/v1/drift-reports``         :class:`DriftReport` (best effort)
``/internal/v1/flow-runs``                  runs a person started (ADR-0092)
``/internal/v1/flow-enable-requests``       requests to enable a Flow process (ADR-0092)
``/internal/v1/llm-model-tests``            allow and record a model test (ADR-0110)
=========================================  ======================================

Secrets never travel through this API: data sources and LLM backends name a
*secret reference* (``env:NAME`` or ``file:/path``) that the gateway resolves
locally (:mod:`papaia_studio_gateway.secrets`). A compromised control plane can
therefore point a view at another reference, but cannot read a credential.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from papaia_studio_core.approvals import ApprovalRules
from papaia_studio_core.catalog import (
    AuthMode,
    CatalogView,
    ConnectorEntry,
    DocumentClassification,
    IdentityMode,
    LlmLocation,
    LlmModelEntry,
    ToolEntry,
    ViewEntry,
)
from papaia_studio_core.classes import DataClass, parse_data_class, strict_data_class
from papaia_studio_core.manifest import Access, Manifest, ManifestError, manifest_from_mapping
from papaia_studio_core.model_routes import PlatformRoutes, RouteCeiling
from papaia_studio_core.observability import REQUEST_ID_HEADER, current_request_id
from papaia_studio_core.policy import KillLevel, KillSwitch, KillSwitchSet
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel
from papaia_studio_core.scopes import Scope, ScopeError, parse_scope
from papaia_studio_core.write_actions import WriteAction
from papaia_studio_gateway.usage import UsageEntry

__all__ = [
    "AssistantApp",
    "AssistantMember",
    "ClearanceConfig",
    "ConnectorConfig",
    "ControlPlaneClient",
    "ControlPlaneError",
    "DataMetricBinding",
    "DataMetricRef",
    "DataSourceConfig",
    "DriftReport",
    "FlowEnableRequest",
    "FlowRunRecord",
    "KillSwitchDocument",
    "LlmBackendConfig",
    "LlmModelConfig",
    "NoticeMail",
    "PolicyBundle",
    "ReleaseDocument",
    "ReleaseKilledError",
    "TokenExchangeConfig",
    "VersionInfo",
    "ViewConfig",
    "ViewParamSpec",
    "backend_entry",
    "route_ceiling",
]

_LOG = logging.getLogger("papaia_studio.gateway.controlplane")

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
SecretRef = Annotated[str, Field(pattern=r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023})$")]
#: A DSN reference: a secret reference, or for MS SQL the password-free
#: ``mssql://user@host:port/db?encrypt=...`` itself (M7; the password comes
#: from ``credential_ref``).
DsnRef = Annotated[
    str,
    Field(pattern=r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023}|mssql://[^\s:@/]+@\S{1,1000})$"),
]
HttpUrl = Annotated[str, Field(pattern=r"^https?://\S+$", max_length=2048)]


class ControlPlaneError(RuntimeError):
    """The control plane is unreachable or answered outside the contract."""


class ReleaseKilledError(RuntimeError):
    """The release is visible to the caller but its app is switched off (423 ``killed``)."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------------------------------------------------------
# Kill switches
# ---------------------------------------------------------------------------


class VersionInfo(_Model):
    """Cheap change indicator polled every second (spec section 6.5)."""

    version: Annotated[int, Field(ge=0)]
    policy_version: Annotated[int, Field(ge=0)] = 0
    #: Highest subject revocation sequence number (M6); 0 for older control planes.
    revocation_seq: Annotated[int, Field(ge=0)] = 0


RevocationKind = Literal[
    "deactivated",
    "deleted",
    "logout_all",
    "logout_session",
    "groups_changed",
    "kiosk_device_revoked",
]


class RevocationItem(_Model):
    """One entry of the subject revocation feed (M6, ADR-0036)."""

    seq: Annotated[int, Field(ge=1)]
    tenant: str
    sub: str
    kind: RevocationKind
    sid: str | None = None
    device_id: str | None = None
    at: datetime


class RevocationPage(_Model):
    """A page of the revocation feed."""

    items: tuple[RevocationItem, ...] = ()
    last_seq: Annotated[int, Field(ge=0)]


class PrincipalState(_Model):
    """Current directory state of one person (grant snapshot refresh, M6)."""

    active: bool
    groups: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    department: str | None = None
    updated_at: datetime


class NoticeMail(_Model):
    """A composed notice leased to this gateway for delivery (ADR-0056)."""

    id: str = Field(min_length=1, max_length=64)
    to: str = Field(pattern=r"^[^@\s<>,;]{1,64}@[A-Za-z0-9.-]{1,253}$")
    subject: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=50_000)


class _NoticeMailBatch(_Model):
    items: list[NoticeMail] = Field(max_length=50)


_Sub = Annotated[str, Field(pattern=r"^[A-Za-z0-9._@:|-]{1,255}$")]


class StudioNotice(_Model):
    """A review or share notice leased to this gateway (ADR-0080); never a member list."""

    id: Annotated[str, Field(pattern=r"^[0-9a-fA-F-]{36}$")]
    kind: Literal["review_result", "app_shared"]
    app_id: Annotated[str, Field(pattern=r"^[0-9a-fA-F-]{36}$")]
    version: Annotated[int, Field(ge=1)]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    actor_name: Annotated[str, Field(max_length=255)] | None = None
    decision: Literal["approved", "rejected"] | None = None
    shared_with: Annotated[str, Field(max_length=2000)] | None = None
    #: The whole organisation was added (worded in the installation's language).
    shared_with_organisation: bool = False
    waits_for_owner: bool = False
    #: Path in the Studio console.
    link: Annotated[str, Field(pattern=r"^/[A-Za-z0-9/._-]{1,300}$")]
    persons: tuple[_Sub, ...] = Field(default=(), max_length=500)
    groups: tuple[Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,254}$")], ...] = Field(
        default=(), max_length=500
    )
    organisation: bool = False
    skip: tuple[_Sub, ...] = Field(default=(), max_length=10)


class _StudioNoticeBatch(_Model):
    items: list[StudioNotice] = Field(max_length=50)


class KioskDevice(_Model):
    """A registered kiosk device as the control plane verifies it (S9).

    ``secret`` is present only in the answer to an enrolment: the device
    secret is generated by the control plane, which stores only its hash, and
    handed to the gateway exactly once to put into the device cookie.
    """

    device_id: Annotated[str, Field(pattern=r"^[0-9a-fA-F-]{36}$")]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    location: Annotated[str, Field(max_length=200)] = ""
    allowed_app_ids: tuple[str, ...] = ()
    idle_seconds: Annotated[int, Field(ge=30, le=600)]
    max_session_minutes: Annotated[int, Field(ge=5, le=720)]
    allow_export: bool = False
    secret: Annotated[str, Field(min_length=32, max_length=256)] | None = None


class KillSwitchEntry(_Model):
    """One active kill switch."""

    tenant: str
    level: KillLevel
    target: str


class KillSwitchDocument(_Model):
    """The full active set with its version."""

    version: Annotated[int, Field(ge=0)]
    switches: tuple[KillSwitchEntry, ...] = ()

    def to_core(self) -> KillSwitchSet:
        """Core representation used by :func:`papaia_studio_core.policy.evaluate`."""
        return KillSwitchSet.of(
            (KillSwitch(s.tenant, s.level, s.target) for s in self.switches), self.version
        )


# ---------------------------------------------------------------------------
# Policy bundle
# ---------------------------------------------------------------------------


class ToolConfig(_Model):
    """A pinned connector tool as seen by policy."""

    name: Identifier
    data_class: str
    max_access: Access = Access.READ
    required_groups: tuple[str, ...] = ()
    input_properties: tuple[str, ...] | None = None
    #: Per-field data classes of structured results (ADR-0020); fields above
    #: the reader's clearance are removed. Unlisted fields carry ``data_class``.
    field_classes: dict[str, str] = Field(default_factory=dict)


class TokenExchangeConfig(_Model):
    """How to obtain an IdP token for a ``token_exchange`` connector."""

    kind: Literal["rfc8693", "entra_obo"]
    token_endpoint: HttpUrl
    client_id: Annotated[str, Field(min_length=1)]
    client_secret_ref: SecretRef
    audience: str | None = None
    scope: str | None = None


#: Lifecycle of catalog entries with an endpoint (B-4EYES, ADR-0035). The
#: control plane leaves pending entries out of the bundle; the gateway treats
#: one that slips through as absent, never as usable.
EntryState = Literal["active", "pending_creation"]


class ConnectorConfig(_Model):
    """A registered MCP connector."""

    id: Identifier
    url: HttpUrl
    auth_mode: AuthMode = AuthMode.GATEWAY_STS
    audience: str | None = None
    tools: tuple[ToolConfig, ...] = ()
    token_exchange: TokenExchangeConfig | None = None
    timeout_seconds: Annotated[float, Field(gt=0, le=300)] | None = None
    #: Knowledge-map source id this connector serves (KM-4, KM-5).
    knowledge_source: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$")] | None = None
    #: Whether tool calls carry the app context assertion (S1). Only read for
    #: ``token_exchange`` and ``legacy_passthrough``.
    context_assertion: Literal["off", "send"] = "send"
    #: Per-item classes from result metadata (S4); the core model is the wire model.
    document_classification: DocumentClassification | None = None
    #: Writing functions: confirmation texts, object argument, undo (S-04 no. 3).
    write_actions: dict[Identifier, WriteAction] = Field(default_factory=dict)
    state: EntryState = "active"
    #: Platform service this connector was connected from (ADR-0070); the
    #: ``source`` kill level matches on it.
    origin: Annotated[str, Field(max_length=255)] | None = None
    #: The platform no longer offers the origin: every call is refused.
    source_missing: bool = False

    @property
    def token_audience(self) -> str:
        """``aud`` of downstream tokens; defaults to ``connector:<id>``."""
        return self.audience or f"connector:{self.id}"


class UserContextConfig(_Model):
    """Which claim names the person in a ``user_context`` source (S5).

    The default is ``sub``, which the IdP never lets a person change (RT-11,
    third review round). ``email`` is used only when the IdP marks it
    verified; ``preferred_username`` needs an IdP where people cannot edit
    their user name (Keycloak: "Edit username" off).
    """

    user_claim: Literal["preferred_username", "sub", "email"] = "sub"
    groups: bool = True


class DataSourceConfig(_Model):
    """Where a data view runs. Credentials are secret references only.

    ``identity`` says whose rights the source applies (ADR-0039): ``service``
    is the platform's own login, ``user_context`` hands the person to a
    PostgreSQL source's row-level security, ``user_token`` sends the person's
    exchanged token (REST, OData, Power BI).
    """

    id: Identifier
    kind: Literal["postgres", "mssql", "rest", "file", "powerbi"]
    dsn_ref: DsnRef | None = None
    base_url: HttpUrl | None = None
    credential_ref: SecretRef | None = None
    pool_max_size: Annotated[int, Field(ge=1, le=64)] = 4
    statement_timeout_ms: Annotated[int, Field(ge=100, le=600_000)] = 15_000
    identity: Literal["service", "user_context", "user_token"] = "service"
    user_context: UserContextConfig | None = None
    token_exchange: TokenExchangeConfig | None = None
    dialect: Literal["plain", "odata"] = "plain"
    #: OData protocol version of a ``dialect: odata`` source (literal syntax).
    odata_version: Literal["2", "4"] = "4"
    state: EntryState = "active"
    # -- kind: file (C3) ---------------------------------------------------
    #: Path relative to ``PAPAIA_STUDIO_FILE_SOURCES_DIR``.
    path: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    format: Literal["csv", "datev_extf"] = "csv"
    encoding: Literal["utf-8", "utf-8-sig", "cp1252", "latin-1"] = "utf-8"
    delimiter: Annotated[str, Field(min_length=1, max_length=1)] = ","
    decimal: Literal[",", "."] = "."
    # -- kind: powerbi (C9) ------------------------------------------------
    dataset_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,64}$")] | None = None
    workspace_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,64}$")] | None = None


class ViewParamSpec(_Model):
    """Declared parameter of a data view; undeclared parameters are rejected."""

    type: Literal["string", "integer", "number", "boolean", "date"]
    required: bool = False
    max_length: Annotated[int, Field(ge=1, le=4096)] = 256
    enum: tuple[str | int, ...] | None = None


class FileFilter(_Model):
    """A column of a file view compared for equality with one view parameter."""

    column: Annotated[str, Field(min_length=1, max_length=128)]
    param: Identifier


class FileAggregate(_Model):
    """An aggregate over one column of a file view."""

    column: Annotated[str, Field(min_length=1, max_length=128)]
    fn: Literal["sum", "count", "avg", "min", "max"]


class FileViewDefinition(_Model):
    """Declarative view over a CSV or DATEV file (C3): no query language."""

    columns: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=128)], ...], Field()]
    filters: tuple[FileFilter, ...] = ()
    group_by: tuple[Annotated[str, Field(min_length=1, max_length=128)], ...] = ()
    aggregates: tuple[FileAggregate, ...] = ()


class ViewConfig(_Model):
    """An admin-curated data view (ADR-0006)."""

    name: Identifier
    data_class: str
    source: Identifier
    #: SQL, a REST path, an OData entity set or a DAX query, by source kind.
    #: Empty only for file views, which use ``file_view`` instead.
    query: Annotated[str, Field(max_length=65_536)] = ""
    params: dict[Identifier, ViewParamSpec] = Field(default_factory=dict)
    columns: tuple[Identifier, ...] = ()
    required_groups: tuple[str, ...] = ()
    aggregating: bool = False
    k_min: Annotated[int, Field(ge=1)] | None = None
    k_column: Identifier = "n"
    max_rows: Annotated[int, Field(ge=1, le=100_000)] = 1_000
    rows_path: str | None = None
    #: Per-column data classes (ADR-0020); columns above the reader's
    #: clearance are removed server-side. Unlisted columns carry ``data_class``.
    column_classes: dict[Identifier, str] = Field(default_factory=dict)
    file_view: FileViewDefinition | None = None
    #: Freshness warning threshold of file views (C3), shown by templates.
    stale_after_hours: Annotated[int, Field(ge=1, le=24 * 366)] | None = None
    #: Derived by the control plane from the source (S5); the gateway always
    #: reads the source itself and treats this as information only.
    identity_mode: Literal["service", "user_context", "user_token"] | None = None

    @model_validator(mode="after")
    def _has_definition(self) -> ViewConfig:
        if not self.query and self.file_view is None:
            raise ValueError("a view needs a query or a file view definition")
        return self


class LlmBackendConfig(_Model):
    """A chat-completions compatible endpoint serving one model alias."""

    id: Identifier
    base_url: HttpUrl
    model: Annotated[str, Field(min_length=1, max_length=256)]
    api_key_ref: SecretRef | None = None
    location: LlmLocation
    #: Highest class this backend is cleared for, read strictly by
    #: :func:`backend_entry`: missing or not exactly a name of the scale closes it.
    max_class: str | None = None
    #: The administrators marked this backend as able to read images (ADR-0103).
    images: bool = False


def route_ceiling(backend: LlmBackendConfig, routes: PlatformRoutes | None) -> RouteCeiling | None:
    """The platform catalog's class of the route ``backend`` calls; ``None`` stand-alone.

    The backend calls the model gateway by the platform alias in ``model``, so
    that is the route whose class bounds it.
    """
    return None if routes is None else routes.ceiling(backend.model)


def backend_entry(
    alias: str,
    backend: LlmBackendConfig,
    routes: PlatformRoutes | None,
    required_groups: frozenset[str] = frozenset(),
) -> LlmModelEntry:
    """The core's view of one backend: its class bounded by the platform catalog.

    Effective class = min(backend class, catalog class of its route). A route
    the catalog gives no usable class is closed, whatever the backend says. The
    backend's own class is read strictly too: a missing, unknown, empty or
    wrongly cased value closes the backend, stand-alone as well, instead of
    clearing it for the highest class.
    """
    own = strict_data_class(backend.max_class)
    if own is None:
        return LlmModelEntry(alias, backend.location, DataClass.PUBLIC, required_groups, True)
    ceiling = route_ceiling(backend, routes)
    if ceiling is None:
        return LlmModelEntry(alias, backend.location, own, required_groups)
    bounded = ceiling.bound(own)
    if bounded is None:
        return LlmModelEntry(alias, backend.location, DataClass.PUBLIC, required_groups, True)
    return LlmModelEntry(alias, backend.location, bounded, required_groups)


class LlmModelConfig(_Model):
    """A logical model alias with backends in preference order."""

    alias: Identifier
    backends: tuple[LlmBackendConfig, ...] = Field(min_length=1)
    required_groups: tuple[str, ...] = ()
    state: EntryState = "active"


#: Platform defaults of the storage budgets per app (ADR-0118), as in the control plane.
DEFAULT_APP_STORE_ROWS = 1_000_000
DEFAULT_APP_FILE_BYTES = 1 << 30


class Budgets(_Model):
    """LLM token budgets per calendar month (``None``: unlimited) and storage budgets.

    Storage budgets (ADR-0118) bound what one app keeps. The control plane names
    them only where they differ from the platform default.
    """

    app_monthly_tokens: Annotated[int, Field(ge=0)] | None = None
    team_monthly_tokens: Annotated[int, Field(ge=0)] | None = None
    apps: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    teams: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    app_store_rows: Annotated[int, Field(ge=0)] = DEFAULT_APP_STORE_ROWS
    app_file_bytes: Annotated[int, Field(ge=0)] = DEFAULT_APP_FILE_BYTES
    store_rows: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    file_bytes: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)

    def store_rows_limit(self, app_id: str) -> int:
        """Rows one app may keep (its own limit or the default)."""
        return self.store_rows.get(app_id, self.app_store_rows)

    def file_bytes_limit(self, app_id: str) -> int:
        """Bytes of photos and files one app may keep (its own limit or the default)."""
        return self.file_bytes.get(app_id, self.app_file_bytes)

    def app_limit(self, app_id: str) -> int | None:
        """Budget of one app (override or default)."""
        return self.apps.get(app_id, self.app_monthly_tokens)

    def team_limit(self, team: str) -> int | None:
        """Budget of one team (override or default)."""
        return self.teams.get(team, self.team_monthly_tokens)


class EgressTargetConfig(_Model):
    """An allowlisted egress target.

    ``max_class`` caps the data class this target may receive below the
    preset's ``egress_max_class``; ``audience_groups`` lists the groups whose
    members can read what arrives there, which lets group-restricted data
    through only when every reader clause is covered (ADR-0020).
    """

    channel: Literal["workflow", "mail", "web_search", "flow"]
    target: str
    url: HttpUrl | None = None
    #: ``flow`` targets (ADR-0071): connector for the token exchange, workflow, mode, signal.
    #: Without ``url`` and ``connector`` the gateway uses the platform's Flow (ADR-0092).
    connector: str | None = None
    workflow: str | None = None
    mode: Literal["start", "signal"] | None = None
    signal: str | None = None
    max_class: str | None = None
    audience_groups: tuple[str, ...] = ()
    #: Fixed recipients of a mail target (S12); apps never choose addresses.
    recipients: tuple[
        Annotated[str, Field(pattern=r"^[^@\s<>,;\"]{1,64}@[A-Za-z0-9.-]{1,253}$")], ...
    ] = ()
    max_per_hour: Annotated[int, Field(ge=1, le=500)] = 30


class ClearanceConfig(_Model):
    """Explicit clearance rule: members of ``groups`` may see data up to ``max_class``."""

    groups: tuple[str, ...] = ()
    max_class: str


class ApprovalRulesConfig(_Model):
    """The document ``approval-rules/default`` and its version."""

    version: Annotated[int, Field(ge=0)]
    spec: ApprovalRules


class PolicyBundle(_Model):
    """Everything the gateway needs to evaluate and execute calls for one tenant."""

    version: Annotated[int, Field(ge=0)]
    tenant: str
    preset: dict[str, Any]
    connectors: tuple[ConnectorConfig, ...] = ()
    data_sources: tuple[DataSourceConfig, ...] = ()
    views: tuple[ViewConfig, ...] = ()
    llm_models: tuple[LlmModelConfig, ...] = ()
    budgets: Budgets = Field(default_factory=Budgets)
    egress_targets: tuple[EgressTargetConfig, ...] = ()
    #: Explicit clearances; without them clearance is derived from the catalog.
    clearances: tuple[ClearanceConfig, ...] | None = None
    #: Mail domains of the organisation (tenant setting, S12). Recipients in
    #: other domains are external; without the list every recipient is.
    internal_mail_domains: tuple[Annotated[str, Field(max_length=253)], ...] = ()
    #: The administrators' approval rules (ADR-0109); the build help names the
    #: approvers with them. The control plane decides at the request.
    approval_rules: ApprovalRulesConfig | None = None

    def parsed_rules(self) -> ApprovalRules | None:
        """The rules in force, if any."""
        return None if self.approval_rules is None else self.approval_rules.spec

    def egress_target(self, channel: str, target: str) -> EgressTargetConfig | None:
        """Allowlisted egress target."""
        return next(
            (t for t in self.egress_targets if t.channel == channel and t.target == target), None
        )

    def source_classes(self) -> dict[str, tuple[DataClass, frozenset[str]]]:
        """``tool:<c>/<t>`` and ``view:<v>`` to class and required groups (IFC)."""
        result: dict[str, tuple[DataClass, frozenset[str]]] = {}
        for connector in self.connectors:
            if connector.state != "active":
                continue
            for tool in connector.tools:
                result[f"tool:{connector.id}/{tool.name}"] = (
                    parse_data_class(tool.data_class),
                    frozenset(tool.required_groups),
                )
        for view in self.views:
            result[f"view:{view.name}"] = (
                parse_data_class(view.data_class),
                frozenset(view.required_groups),
            )
        return result

    def parsed_preset(self) -> Preset:
        """The validated preset (floors enforced by the core)."""
        return Preset.model_validate(self.preset)

    def connector(self, connector_id: str | None) -> ConnectorConfig | None:
        """Active connector by id (pending creations are never usable)."""
        return next(
            (c for c in self.connectors if c.id == connector_id and c.state == "active"), None
        )

    def view(self, name: str) -> ViewConfig | None:
        """View by name."""
        return next((v for v in self.views if v.name == name), None)

    def data_source(self, source_id: str) -> DataSourceConfig | None:
        """Active data source by id."""
        return next(
            (d for d in self.data_sources if d.id == source_id and d.state == "active"), None
        )

    def llm_model(self, alias: str) -> LlmModelConfig | None:
        """Active LLM alias by name."""
        return next((m for m in self.llm_models if m.alias == alias and m.state == "active"), None)

    def view_identity(self, view: ViewConfig) -> IdentityMode:
        """Identity mode of a view, read from its source (``service`` when unknown)."""
        source = self.data_source(view.source)
        return IdentityMode.SERVICE if source is None else IdentityMode(source.identity)

    def catalog(
        self,
        llm_choice: dict[str, LlmBackendConfig] | None = None,
        routes: PlatformRoutes | None = None,
    ) -> CatalogView:
        """Core catalog view.

        Each LLM alias is represented by one backend: the one chosen by the
        gateway's router for the current call (``llm_choice``) or, without a
        choice, its first backend. The core then validates that choice against
        the preset, so routing and policy can never disagree. With ``routes``
        the backend's class is bounded by the platform catalog (closed when the
        catalog gives its route no usable class).
        """
        connectors = [
            ConnectorEntry.of(
                c.id,
                [
                    ToolEntry(
                        t.name,
                        parse_data_class(t.data_class),
                        t.max_access,
                        frozenset(t.required_groups),
                        None if t.input_properties is None else frozenset(t.input_properties),
                    )
                    for t in c.tools
                ],
                c.auth_mode,
                context_assertion=c.context_assertion,
                document_classification=c.document_classification,
                knowledge_source=c.knowledge_source,
                origin=c.origin,
                source_missing=c.source_missing,
            )
            for c in self.connectors
            if c.state == "active"
        ]
        views = [
            ViewEntry(
                v.name,
                parse_data_class(v.data_class),
                frozenset(v.required_groups),
                v.aggregating,
                v.k_min,
                self.view_identity(v),
            )
            for v in self.views
        ]
        models = []
        for m in self.llm_models:
            if m.state != "active":
                continue
            backend = (llm_choice or {}).get(m.alias, m.backends[0])
            models.append(backend_entry(m.alias, backend, routes, frozenset(m.required_groups)))
        return CatalogView.of(connectors, views, models)


# ---------------------------------------------------------------------------
# Releases
# ---------------------------------------------------------------------------


class EvidenceDoc(_Model):
    """Stored qualification evidence of the release author."""

    level: Annotated[int, Field(ge=0, le=4)]
    source: EvidenceSource
    achieved_at: datetime
    valid_until: datetime | None = None
    module_version: str | None = None


class PrincipalDoc(_Model):
    """Author snapshot taken when the release was requested."""

    sub: Annotated[str, Field(min_length=1, max_length=255)]
    tenant: str
    groups: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    qualifications: tuple[EvidenceDoc, ...] = ()
    attributes: dict[str, str] = Field(default_factory=dict)
    person_id: str | None = None
    account_type: AccountType = AccountType.PERSONAL

    def to_core(self) -> Principal:
        """Core principal."""
        return Principal(
            sub=self.sub,
            tenant=self.tenant,
            groups=frozenset(self.groups),
            roles=frozenset(self.roles),
            qualifications=tuple(
                Evidence(
                    QualificationLevel(e.level),
                    e.source,
                    e.achieved_at,
                    e.valid_until,
                    e.module_version,
                )
                for e in self.qualifications
            ),
            attributes=self.attributes,
            person_id=self.person_id,
            account_type=self.account_type,
        )


class AssistantApp(BaseModel):
    """One app that offers queries to assistants (``/internal/v1/assistant/apps``)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    app_id: str
    slug: str
    name: str
    team: str
    purpose: str | None = None
    tier: str | None = None
    release_id: str
    queries: tuple[str, ...] = ()
    #: ``display`` and ``voice``; empty from an older control plane.
    features: tuple[str, ...] = ()


class AssistantApps(BaseModel):
    """The listing."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    apps: tuple[AssistantApp, ...] = ()


class AssistantMember(BaseModel):
    """Directory facts of one member of a group room (``/internal/v1/assistant/members``)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    person_id: Annotated[str, Field(min_length=1, max_length=255)]
    sub: Annotated[str, Field(min_length=1, max_length=255)]
    groups: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    attributes: dict[str, str] = Field(default_factory=dict)
    may_open: bool = False

    def principal(self, tenant: str) -> Principal:
        """The member as a core principal (no qualifications: nothing is authored)."""
        return Principal(
            sub=self.sub,
            tenant=tenant,
            groups=frozenset(self.groups),
            roles=frozenset(self.roles),
            attributes=self.attributes,
            person_id=self.person_id,
        )


class AssistantMembers(BaseModel):
    """The member listing (one entry per known subject)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    members: tuple[AssistantMember, ...] = Field(default=(), max_length=100)


class AppPerson(BaseModel):
    """A person entries of an app can be assigned to (``/internal/v1/apps/people``)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    sub: Annotated[str, Field(min_length=1, max_length=255)]
    name: Annotated[str, Field(max_length=255)] = ""
    groups: tuple[str, ...] = ()
    #: Active personal account that may open the app; a person looked up by
    #: subject only to show their name may have lost either.
    may_open: bool = False


class AppPeople(BaseModel):
    """People of one app; ``more``: the search matched others that were not looked at."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    people: tuple[AppPerson, ...] = Field(default=(), max_length=500)
    more: bool = False


class DataMetricRef(_Model):
    """One version of a metric of papaia Data."""

    id: Annotated[str, Field(min_length=1, max_length=200)]
    version: Annotated[int, Field(ge=1, strict=True)]


class DataMetricBinding(_Model):
    """A Data selection the release's screens bind (S-16): what the dashboard may read."""

    metric: DataMetricRef
    dimensions: tuple[Annotated[str, Field(min_length=1, max_length=200)], ...] = ()
    filters: tuple[dict[str, Any], ...] = ()

    def key(self) -> str:
        """Canonical form for comparing a request with the binding."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


_Text = Annotated[str, Field(max_length=120)]


class TableLabels(_Model):
    """What people read instead of the names of one table and its columns."""

    label: _Text = ""
    columns: dict[str, _Text] = Field(default_factory=dict)


class ScreenLabels(_Model):
    """Labels of the release's screens, for the shell's own dialogs (ADR-0104)."""

    tables: dict[str, TableLabels] = Field(default_factory=dict)
    #: By column: what people read instead of a stored value.
    values: dict[str, dict[str, _Text]] = Field(default_factory=dict)

    def table(self, name: str) -> str:
        """The label of a table, or nothing."""
        found = self.tables.get(name)
        return found.label if found is not None else ""

    def column(self, table: str, name: str) -> str:
        """The label of a column, or nothing."""
        found = self.tables.get(table)
        return found.columns.get(name, "") if found is not None else ""


class ReleaseDocument(_Model):
    """An immutable app release as resolved for the gateway."""

    tenant: str
    # Lower case, digits and "-" only (UUIDs, slugs): the app's storage schema
    # name is derived from it and must not collide with another app's.
    app_id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,57}$")]
    slug: str
    name: str
    release_id: Annotated[str, Field(min_length=1, max_length=128)]
    #: Release number of the app (1, 2, ...); a Flow step names the lowest one
    #: that may serve it (S-18). Absent from control planes before it was sent.
    number: Annotated[int, Field(ge=1)] | None = None
    status: Literal["draft", "team", "reviewed"]
    reviewed: bool
    manifest: dict[str, Any]
    approved_scopes: tuple[str, ...] = ()
    author: PrincipalDoc
    owners: tuple[str, ...] = ()
    tool_pins: dict[str, Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]] = Field(
        default_factory=dict
    )
    system_prompts: tuple[Annotated[str, Field(max_length=65_536)], ...] = ()
    #: Data metric selections of the release's screens (S-16); none for older control planes.
    data_metrics: tuple[DataMetricBinding, ...] = ()
    #: Labels of the release's screens; none for older control planes and hand-written apps.
    labels: ScreenLabels = Field(default_factory=ScreenLabels)

    @field_validator("approved_scopes")
    @classmethod
    def _scopes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            parse_scope(item)
        return value

    def parsed_manifest(self) -> Manifest:
        """The validated manifest."""
        return manifest_from_mapping(self.manifest)

    def approved(self) -> frozenset[Scope]:
        """Approved scopes as core objects."""
        return frozenset(parse_scope(s) for s in self.approved_scopes)


class FlowRunRecord(BaseModel):
    """A run the person started from one app and target; its state is only in Flow."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    run_id: Annotated[str, Field(pattern=r"^[0-9]{1,18}$")]
    started_at: datetime


class _FlowRunRecords(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    items: Annotated[list[FlowRunRecord], Field(max_length=100)]


class FlowEnableRequest(BaseModel):
    """An open request to enable a Flow process for apps."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: uuid.UUID
    workflow: Annotated[str, Field(max_length=128)]
    title: Annotated[str, Field(max_length=300)]
    requested_by: Annotated[str, Field(max_length=255)] | None = None
    created_at: datetime


class _FlowEnableRequests(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    items: Annotated[list[FlowEnableRequest], Field(max_length=500)]


class FlowDeclined(BaseModel):
    """The last answer to the person's own enabling request was no."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    workflow: Annotated[str, Field(max_length=128)]
    closed_at: datetime
    reason: Annotated[str, Field(max_length=500)] | None = None
    expired: bool = False


class FlowRequested(BaseModel):
    """Workflows with an open request, and the person's own declined ones."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    workflows: Annotated[list[str], Field(max_length=5000)] = []
    declined: Annotated[list[FlowDeclined], Field(max_length=500)] = []


class BuilderRegistration(_Model):
    """One registered chat client of a tenant; ``client_id`` is its OAuth client id (ADR-0099)."""

    client_id: Annotated[str, Field(min_length=1, max_length=128)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    class_ceiling: Literal["public", "internal"]
    #: Required: without it a switched-off client could pass for one that is on.
    enabled: bool


class _BuilderRegistry(_Model):
    tenant: str
    clients: list[BuilderRegistration]


class DriftReport(_Model):
    """A pinned tool whose live schema no longer matches its pin."""

    tenant: str
    connector: str
    tool: str
    pinned_hash: str
    observed_hash: str | None
    observed_definition: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class CatalogFetchJob(BaseModel):
    """An app catalog source to fetch (ADR-0120)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    tenant: str
    source: str
    url: str
    etag: str | None = None
    publisher: str = ""
    keys: list[dict[str, Any]] = Field(default_factory=list)
    license_key_ref: str | None = None
    private_network: bool = False
    known: list[str] = Field(default_factory=list)
    max_bytes: int = 256 * 1024 * 1024


class _CatalogFetchBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[CatalogFetchJob]


class ControlPlaneClient:
    """Thin, strict client for ``/internal/v1``.

    Every response is validated against the models above; anything else is a
    :class:`ControlPlaneError`. Callers decide whether to fail closed.
    """

    def __init__(self, http: httpx.AsyncClient, *, internal_secret: str | None) -> None:
        self._http = http
        self._headers = {"Accept": "application/json"}
        if internal_secret:
            self._headers["Authorization"] = f"Bearer {internal_secret}"

    def _request_headers(self, **extra: str) -> dict[str, str]:
        return {**self._headers, REQUEST_ID_HEADER: current_request_id(), **extra}

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        try:
            response = await self._http.get(path, params=params, headers=self._request_headers())
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code == 404:  # noqa: PLR2004
            return None
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for {path}")
        try:
            return response.json()
        except ValueError as exc:
            raise ControlPlaneError(f"control plane sent invalid JSON for {path}") from exc

    async def killswitch_version(self) -> VersionInfo:
        """Current kill-switch and policy versions."""
        data = await self._get("/internal/v1/killswitch/version")
        return _validate(VersionInfo, data, "killswitch version")

    async def killswitches(self) -> KillSwitchDocument:
        """Full active kill-switch set."""
        data = await self._get("/internal/v1/killswitch")
        return _validate(KillSwitchDocument, data, "killswitch set")

    async def policy_bundle(self, tenant: str) -> PolicyBundle:
        """Policy bundle of one tenant."""
        data = await self._get("/internal/v1/policy-bundle", {"tenant": tenant})
        bundle = _validate(PolicyBundle, data, "policy bundle")
        if bundle.tenant != tenant:
            raise ControlPlaneError("policy bundle for a different tenant")
        try:
            bundle.parsed_preset()
        except ValidationError as exc:
            raise ControlPlaneError("policy bundle carries an invalid preset") from exc
        return bundle

    async def builder_registry(self, tenant: str) -> dict[str, BuilderRegistration]:
        """Registered chat clients of one tenant by client id, those switched off included."""
        path = f"/internal/v1/tenants/{quote(tenant, safe='')}/builder-clients"
        registry = _validate(_BuilderRegistry, await self._get(path), "builder client registry")
        if registry.tenant != tenant:
            raise ControlPlaneError("builder client registry for a different tenant")
        return {client.client_id: client for client in registry.clients}

    async def handover_call(
        self,
        method: str,
        path: str,
        *,
        tenant: str,
        assertion: str,
        body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """One call to ``/internal/v1/handovers`` for the asserted person (S-15).

        The raw response is returned: the handover routes answer the caller
        with the control plane's own status (201/200/404/409/422). Transport
        errors propagate as :class:`httpx.HTTPError`.
        """
        if method not in {"GET", "POST"} or (path and not path.startswith("/")):
            raise ValueError("unsupported handover call")
        return await self._http.request(
            method,
            f"/internal/v1/handovers{path}",
            params={"tenant": tenant},
            json=body if method == "POST" else None,
            headers=self._request_headers(**{"X-Papaia-Studio-Principal": assertion}),
        )

    async def build_request_call(self, *, tenant: str, assertion: str) -> httpx.Response:
        """``POST /internal/v1/build-requests`` for the asserted person (RE-77).

        The raw response is returned (202 with the state, 401/403/422 refusals);
        transport errors propagate as :class:`httpx.HTTPError`.
        """
        return await self._http.post(
            "/internal/v1/build-requests",
            params={"tenant": tenant},
            json={},
            headers=self._request_headers(**{"X-Papaia-Studio-Principal": assertion}),
        )

    async def _for_person(  # noqa: PLR0913 - the parts of one call
        self,
        method: Literal["GET", "POST"],
        path: str,
        *,
        tenant: str,
        assertion: str,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """One internal call for the asserted person; no answer is a :class:`ControlPlaneError`."""
        try:
            return await self._http.request(
                method,
                path,
                params={"tenant": tenant, **(params or {})},
                json=body,
                headers=self._request_headers(**{"X-Papaia-Studio-Principal": assertion}),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc

    async def record_flow_run(
        self, *, tenant: str, assertion: str, app_id: str, target: str, run_id: str
    ) -> None:
        """Keep a started run for the person's own list (``POST /internal/v1/flow-runs``)."""
        response = await self._for_person(
            "POST",
            "/internal/v1/flow-runs",
            tenant=tenant,
            assertion=assertion,
            body={"app_id": app_id, "target": target, "run_id": run_id},
        )
        if response.status_code != 204:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for flow runs")

    async def record_model_test(
        self, *, tenant: str, assertion: str, alias: str, backend: str
    ) -> int:
        """Ask for and record one model test of the person (ADR-0110); the status.

        ``204`` allows it; ``403`` and ``404`` refuse, and nothing may be sent.
        """
        response = await self._for_person(
            "POST",
            "/internal/v1/llm-model-tests",
            tenant=tenant,
            assertion=assertion,
            body={"alias": alias, "backend": backend},
        )
        return response.status_code

    async def flow_runs(
        self, *, tenant: str, assertion: str, app_id: str, target: str
    ) -> list[FlowRunRecord]:
        """The person's runs of one app and target, newest first (at most 20)."""
        response = await self._for_person(
            "GET",
            "/internal/v1/flow-runs",
            tenant=tenant,
            assertion=assertion,
            params={"app_id": app_id, "target": target},
        )
        return _validate(_FlowRunRecords, _json_of(response, "flow runs"), "flow runs").items

    async def flow_requested(self, *, tenant: str, assertion: str) -> FlowRequested:
        """Open enabling requests in the tenant (names only) and the person's declined ones."""
        response = await self._for_person(
            "GET", "/internal/v1/flow-enable-requests/open", tenant=tenant, assertion=assertion
        )
        data = _json_of(response, "flow requests")
        return _validate(FlowRequested, data, "flow requests")

    async def flow_enable_requests(
        self, *, tenant: str, assertion: str
    ) -> list[FlowEnableRequest] | None:
        """Open enabling requests; ``None`` when the person does not decide them."""
        response = await self._for_person(
            "GET", "/internal/v1/flow-enable-requests", tenant=tenant, assertion=assertion
        )
        if response.status_code == 403:  # noqa: PLR2004
            return None
        data = _json_of(response, "flow requests")
        return _validate(_FlowEnableRequests, data, "flow requests").items

    async def flow_enable_request(
        self, *, tenant: str, assertion: str, workflow: str, title: str
    ) -> int:
        """File an enabling request for the person; the status (202, 403 or 409)."""
        response = await self._for_person(
            "POST",
            "/internal/v1/flow-enable-requests",
            tenant=tenant,
            assertion=assertion,
            body={"workflow": workflow, "title": title},
        )
        return response.status_code

    async def flow_enable_decline(
        self, *, tenant: str, assertion: str, request_id: str, reason: str | None = None
    ) -> int:
        """Decline an enabling request; the status (204, 403 or 404)."""
        response = await self._for_person(
            "POST",
            f"/internal/v1/flow-enable-requests/{quote(request_id, safe='')}/decline",
            tenant=tenant,
            assertion=assertion,
            body=None if reason is None else {"reason": reason},
        )
        return response.status_code

    async def assistant_apps(self, *, tenant: str, assertion: str) -> list[AssistantApp]:
        """Apps the asserted person may open that offer queries to assistants (ADR-0072)."""
        try:
            response = await self._http.get(
                "/internal/v1/assistant/apps",
                params={"tenant": tenant},
                headers=self._request_headers(**{"X-Papaia-Studio-Principal": assertion}),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for apps")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for apps") from exc
        return list(_validate(AssistantApps, data, "assistant apps").apps)

    async def assistant_members(
        self, *, tenant: str, assertion: str, app_id: str, subs: Sequence[str]
    ) -> list[AssistantMember]:
        """Directory facts of a group room's members for one app, by subject (ADR-0072, S-20).

        Unknown, deactivated and non-personal accounts are not returned.
        """
        try:
            response = await self._http.post(
                "/internal/v1/assistant/members",
                params={"tenant": tenant},
                json={"app_id": app_id, "subs": list(subs)},
                headers=self._request_headers(**{"X-Papaia-Studio-Principal": assertion}),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for members")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for members") from exc
        return list(_validate(AssistantMembers, data, "assistant members").members)

    async def app_people(  # noqa: PLR0913 - one argument per part of the request
        self,
        *,
        tenant: str,
        assertion: str,
        app_id: str,
        search: str | None = None,
        ref: str | None = None,
        subs: Sequence[str] | None = None,
    ) -> AppPeople:
        """People who may open an app, the one behind ``ref``, or the names of ``subs``."""
        body: dict[str, Any] = {"app_id": app_id}
        if search:
            body["search"] = search
        if ref is not None:
            body["ref"] = ref
        if subs is not None:
            body["subs"] = list(subs)
        try:
            response = await self._http.post(
                "/internal/v1/apps/people",
                params={"tenant": tenant},
                json=body,
                headers=self._request_headers(**{"X-Papaia-Studio-Principal": assertion}),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for people")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for people") from exc
        return _validate(AppPeople, data, "people")

    async def resolve_release(
        self, *, tenant: str, slug: str, release_id: str, assertion: str
    ) -> ReleaseDocument | None:
        """Resolve ``(tenant, slug, release)``; ``None`` when unknown or not visible.

        The principal assertion lets the control plane apply its visibility
        rules (reach, test group membership) to the requesting user.
        """
        try:
            response = await self._http.get(
                "/internal/v1/releases/resolve",
                params={"tenant": tenant, "slug": slug, "release": release_id},
                headers=self._request_headers(**{"X-Papaia-Studio-Principal": assertion}),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code in {403, 404}:
            return None
        if response.status_code == 423:  # noqa: PLR2004 - locked: the app is killed
            raise ReleaseKilledError("app switched off by a kill switch")
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for resolve")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for resolve") from exc
        release = _validate(ReleaseDocument, data, "release")
        # ``current`` asks for the release in force (a call of a workflow run, ADR-0113).
        if (
            release.tenant != tenant
            or release.slug != slug
            or release_id not in {release.release_id, "current"}
        ):
            raise ControlPlaneError("control plane resolved a different release")
        try:
            release.parsed_manifest()
        except ManifestError as exc:
            raise ControlPlaneError("release manifest is invalid") from exc
        except ScopeError as exc:  # pragma: no cover - manifest models prevent this
            raise ControlPlaneError("release manifest has invalid scopes") from exc
        return release

    async def report_drift(self, report: DriftReport) -> None:
        """Best-effort drift report; failures are logged, never raised."""
        try:
            response = await self._http.post(
                "/internal/v1/drift-reports",
                json=report.model_dump(mode="json"),
                headers=self._request_headers(),
            )
            if response.status_code >= 400:  # noqa: PLR2004
                _LOG.warning("drift report rejected", extra={"status": response.status_code})
        except httpx.HTTPError:
            _LOG.warning("drift report could not be delivered")

    async def report_usage(self, tenant: str, entries: list[UsageEntry]) -> None:
        """Send daily usage totals of one tenant (``POST /internal/v1/tenants/{t}/usage``).

        Entries whose app id is not a control-plane UUID (development
        fixtures) are skipped; the endpoint would reject the whole batch.
        """
        payload = []
        for entry in entries:
            try:
                app_id = str(uuid.UUID(entry.app_id))
            except ValueError:
                continue
            payload.append(
                {
                    "app_id": app_id,
                    "day": entry.day.isoformat(),
                    "calls": entry.calls,
                    "distinct_users": entry.distinct_users,
                }
            )
        if not payload:
            return
        try:
            response = await self._http.post(
                f"/internal/v1/tenants/{quote(tenant, safe='')}/usage",
                json={"entries": payload},
                headers=self._request_headers(),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for usage")

    async def report_storage_usage(self, tenant: str, apps: Sequence[Mapping[str, Any]]) -> None:
        """What each app keeps (``PUT /internal/v1/tenants/{t}/storage-usage``, ADR-0118).

        An older control plane without the route answers 404; no error here.
        """
        try:
            response = await self._http.put(
                f"/internal/v1/tenants/{quote(tenant, safe='')}/storage-usage",
                json={"apps": [dict(a) for a in apps]},
                headers=self._request_headers(),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code not in {200, 404}:
            raise ControlPlaneError(
                f"control plane answered {response.status_code} for storage usage"
            )

    async def report_file_safety(self, tenant: str, report: Mapping[str, Any]) -> None:
        """How picked files are handled (``PUT /internal/v1/tenants/{t}/file-safety``, ADR-0117).

        An older control plane without the route answers 404; that is no error
        here, its security sheet just does not name the settings.
        """
        try:
            response = await self._http.put(
                f"/internal/v1/tenants/{quote(tenant, safe='')}/file-safety",
                json=dict(report),
                headers=self._request_headers(),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code not in {204, 404}:
            raise ControlPlaneError(
                f"control plane answered {response.status_code} for file safety"
            )

    async def revocations(self, *, after_seq: int, limit: int = 500) -> RevocationPage:
        """One page of the subject revocation feed (``GET /internal/v1/revocations``)."""
        data = await self._get(
            "/internal/v1/revocations", {"after_seq": str(after_seq), "limit": str(limit)}
        )
        return _validate(RevocationPage, data, "revocation feed")

    async def principal_state(self, tenant: str, sub: str) -> PrincipalState | None:
        """Directory state of one person; ``None`` when the person is unknown."""
        data = await self._get(
            f"/internal/v1/tenants/{quote(tenant, safe='')}/principals/{quote(sub, safe='')}"
        )
        return None if data is None else _validate(PrincipalState, data, "principal state")

    async def report_revocation(
        self,
        tenant: str,
        *,
        sub: str,
        kind: Literal["logout_all", "logout_session"],
        sid: str | None,
    ) -> bool:
        """Report a back-channel logout so other gateways apply it too (best effort)."""
        try:
            response = await self._http.post(
                f"/internal/v1/tenants/{quote(tenant, safe='')}/revocations",
                json={"sub": sub, "kind": kind, "sid": sid},
                headers=self._request_headers(),
            )
        except httpx.HTTPError:
            _LOG.warning("revocation report could not be delivered")
            return False
        return response.status_code < 300  # noqa: PLR2004

    async def verify_kiosk(
        self,
        tenant: str,
        *,
        device_id: str | None = None,
        secret: str | None = None,
        enrolment_code: str | None = None,
    ) -> KioskDevice | None:
        """Verify a device secret or redeem an enrolment code; ``None`` when unknown."""
        body: dict[str, str] = {"tenant": tenant}
        if enrolment_code is not None:
            body["enrolment_code"] = enrolment_code
        elif device_id is not None and secret is not None:
            body |= {"device_id": device_id, "secret": secret}
        else:
            return None
        try:
            response = await self._http.post(
                "/internal/v1/kiosk-devices:verify", json=body, headers=self._request_headers()
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code in {403, 404}:
            return None
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for kiosk")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for kiosk") from exc
        return _validate(KioskDevice, data, "kiosk device")

    async def claim_notice_mails(self, limit: int) -> list[NoticeMail]:
        """Lease up to ``limit`` composed notices (``POST /internal/v1/notice-mail:claim``).

        An older control plane without the route answers 404: nothing to send.
        """
        try:
            response = await self._http.post(
                "/internal/v1/notice-mail:claim",
                json={"limit": limit},
                headers=self._request_headers(),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code == 404:  # noqa: PLR2004
            return []
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for notices")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for notices") from exc
        return _validate(_NoticeMailBatch, data, "notice mails").items

    async def report_notice_mail(self, mail_id: str, *, delivered: bool) -> None:
        """Report the outcome of one notice (no relay answer: it may quote the address)."""
        try:
            response = await self._http.post(
                f"/internal/v1/notice-mail/{quote(mail_id, safe='')}:result",
                json={"delivered": delivered},
                headers=self._request_headers(),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for notices")

    async def claim_catalog_fetches(self, limit: int) -> list[CatalogFetchJob]:
        """Lease due app catalog sources (``POST /internal/v1/app-catalog-fetch:claim``).

        An older control plane without the route answers 404: nothing to fetch.
        """
        try:
            response = await self._http.post(
                "/internal/v1/app-catalog-fetch:claim",
                json={"limit": limit},
                headers=self._request_headers(),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code == 404:  # noqa: PLR2004
            return []
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for catalogs")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for catalogs") from exc
        return _validate(_CatalogFetchBatch, data, "catalog fetches").items

    async def put_catalog_bundle(self, job: CatalogFetchJob, sha256: str, data: bytes) -> bool:
        """Hand one fetched bundle over; ``False`` when the control plane refused it."""
        path = (
            f"/internal/v1/app-catalog-fetch/{quote(job.tenant, safe='')}/"
            f"{quote(job.source, safe='')}/bundles/{sha256}"
        )
        try:
            response = await self._http.put(
                path,
                content=data,
                headers=self._request_headers(**{"Content-Type": "application/zip"}),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for a bundle")
        try:
            return response.json().get("stored") is True
        except (ValueError, AttributeError) as exc:
            raise ControlPlaneError("control plane sent invalid JSON for a bundle") from exc

    async def report_catalog_fetch(self, job: CatalogFetchJob, body: dict[str, Any]) -> None:
        """Report what was fetched (index and signature base64) or the problem."""
        path = (
            f"/internal/v1/app-catalog-fetch/{quote(job.tenant, safe='')}/"
            f"{quote(job.source, safe='')}:result"
        )
        try:
            response = await self._http.post(path, json=body, headers=self._request_headers())
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for catalogs")

    async def claim_studio_notices(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        """Lease review and share notices (``POST /internal/v1/studio-notices:claim``).

        An older control plane without the route answers 404: nothing to send.
        """
        try:
            response = await self._http.post(
                "/internal/v1/studio-notices:claim", json=body, headers=self._request_headers()
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code == 404:  # noqa: PLR2004
            return []
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for notices")
        try:
            data = response.json()
        except ValueError as exc:
            raise ControlPlaneError("control plane sent invalid JSON for notices") from exc
        batch = _validate(_StudioNoticeBatch, data, "studio notices")
        return [item.model_dump() for item in batch.items]

    async def report_studio_notice(self, notice_id: str, report: dict[str, Any]) -> None:
        """Report counts of one notice (never who received it, beyond named people held back)."""
        try:
            response = await self._http.post(
                f"/internal/v1/studio-notices/{quote(notice_id, safe='')}:result",
                json=report,
                headers=self._request_headers(),
            )
        except httpx.HTTPError as exc:
            raise ControlPlaneError(f"control plane unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise ControlPlaneError(f"control plane answered {response.status_code} for notices")

    async def report_security_events(self, tenant: str, events: list[dict[str, Any]]) -> bool:
        """Forward security events (``POST /internal/v1/tenants/{t}/security-events``).

        Best effort: returns ``False`` when the control plane does not offer
        the route (older control planes answer 404) or is unreachable; the
        events are in the gateway's own log streams either way.
        """
        if not events:
            return True
        try:
            response = await self._http.post(
                f"/internal/v1/tenants/{quote(tenant, safe='')}/security-events",
                json={"events": events},
                headers=self._request_headers(),
            )
        except httpx.HTTPError:
            return False
        return response.status_code < 300  # noqa: PLR2004


def _json_of(response: httpx.Response, what: str) -> Any:
    """The JSON body of a ``200``; anything else is a :class:`ControlPlaneError`."""
    if response.status_code != 200:  # noqa: PLR2004
        raise ControlPlaneError(f"control plane answered {response.status_code} for {what}")
    try:
        return response.json()
    except ValueError as exc:
        raise ControlPlaneError(f"control plane sent invalid JSON for {what}") from exc


def _validate[M: BaseModel](model: type[M], data: Any, what: str) -> M:
    if data is None:
        raise ControlPlaneError(f"{what} not found")
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ControlPlaneError(f"{what} does not match the contract") from exc
