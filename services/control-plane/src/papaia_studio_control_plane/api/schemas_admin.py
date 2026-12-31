"""Models of the administration API (``/api/v1/admin``, ``/api/v1/config``, ADR-0023)
and typed replacements for responses that were plain dictionaries before.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from papaia_studio_control_plane.api.schemas import Input, Output

__all__ = [
    "AccessSimulationIn",
    "AccessSimulationOut",
    "ApplyResultOut",
    "AppAccessOut",
    "AppFlowsOut",
    "ConfigChangeOut",
    "ConfigDecisionIn",
    "ConfigDocumentOut",
    "DashboardOut",
    "EvidenceAdminOut",
    "FlowSinkOut",
    "FlowSourceOut",
    "GrantQualificationIn",
    "InventoryRowOut",
    "JournalReapplyOut",
    "MetricsOut",
    "PresetSelectIn",
    "RbacOverviewOut",
    "RevokeIn",
    "ScopeDecisionOut",
    "SecurityAckIn",
    "SecurityBulkAckIn",
    "SecurityBulkAckOut",
    "SecurityEventOut",
    "SinkCheckOut",
    "SubjectExportTableOut",
    "TenantSettingsOut",
    "UserDetailOut",
    "UserOut",
]

DataClassName = str


# -- typed replacements --------------------------------------------------------------------


class InventoryRowOut(Output):
    """One inventory row (app or legacy tool)."""

    kind: Literal["app", "legacy_tool"]
    id: str
    name: str
    slug: str | None
    team: str | None
    state: str | None
    tier: str | None
    data_class: str | None
    reach: str | None
    criticality: str | None
    accountable: str | None
    deputy: str | None
    location: str | None
    legacy_kind: str | None
    target_date: str | None
    next_recertification: str | None
    forked_from: str | None


class MetricsAppsOut(Output):
    """App counts."""

    by_state: dict[str, int]
    by_tier: dict[str, int]
    total: int


class MetricsReviewsOut(Output):
    """Review figures."""

    open: int
    overdue: int
    closed_last_year: int
    closed_within_sla_percent: str | None


class MetricsRecertOut(Output):
    """Recertification figures."""

    due_last_year: int
    on_time_percent: str | None


class MetricsQualificationOut(Output):
    """People per level (``None`` below k)."""

    principals_by_level: dict[str, int | None]


class MetricsUsageOut(Output):
    """Usage of one app over 30 days (suppressed below k)."""

    app: str | None
    max_daily_users: int | None
    calls: int | None


class MetricsLegacyOut(Output):
    """Legacy tool counts."""

    by_status: dict[str, int]
    total: int


class MetricsOut(Output):
    """Aggregated platform metrics (spec 11; figures about fewer than k people suppressed)."""

    generated_at: datetime
    k_min: int
    apps: MetricsAppsOut
    reviews: MetricsReviewsOut
    recertification: MetricsRecertOut
    qualification: MetricsQualificationOut
    usage_last_30_days: list[MetricsUsageOut]
    legacy_tools: MetricsLegacyOut


class SubjectExportTableOut(Output):
    """Rows of one app table for a data subject (Art. 15 copy; content is the subject's data)."""

    app: str
    table: str
    data_class: str | None
    rows: list[dict[str, Any]]


class JournalReapplyOut(Output):
    """Rows deleted again from the journal."""

    rows_deleted: int


# -- dashboard ---------------------------------------------------------------------------------


class ClassCountOut(Output):
    """Apps per data class."""

    data_class: DataClassName
    apps: int


class DashboardOut(Output):
    """Key figures of the administration start page."""

    generated_at: datetime
    apps_total: int
    apps_by_tier: dict[str, int]
    apps_by_state: dict[str, int]
    pending_reviews: int
    overdue_reviews: int
    frozen_apps: int
    killed_apps: int
    inactive_apps: int
    expiring_qualifications: int | None
    top_data_classes: list[ClassCountOut]
    open_security_events: int
    unacknowledged_high: int
    active_kill_switches: int
    unconfirmed_kill_switches: int
    pending_config_changes: int
    pending_policies: int
    drifted_tools: int
    open_problem_reports: int


# -- RBAC --------------------------------------------------------------------------------------


class RoleMappingOut(Output):
    """IdP groups mapped to platform roles (four-eyes configuration)."""

    name: str
    idp_groups: list[str]
    roles: list[str]
    qualification: str | None


class RoleHoldersOut(Output):
    """How many active accounts hold a platform role."""

    role: str
    holders: int
    via_mappings: list[str]


class AppAccessOut(Output):
    """Who can reach an app and what its sources require."""

    app_id: uuid.UUID
    slug: str
    name: str
    team: str
    reach: str
    groups: list[str]
    testgroup_size: int
    data_class: DataClassName | None
    tier: str | None
    required_groups: dict[str, list[str]]
    label_ceiling: DataClassName
    author_level: str | None
    #: Every scope the current release declares (models, storage and exports
    #: included); ``required_groups`` names only those with a group requirement.
    scopes: list[str] = Field(default_factory=list)


class RbacOverviewOut(Output):
    """IdP groups -> platform roles -> qualification -> effective app permissions."""

    mappings: list[RoleMappingOut]
    roles: list[RoleHoldersOut]
    qualification_by_level: dict[str, int | None]
    apps: list[AppAccessOut]
    k_min: int


class ScopeDecisionOut(Output):
    """The decision for one scope with the rule trace."""

    scope: str
    kind: str
    data_class: DataClassName
    outcome: Literal["granted", "granted_with_constraints", "denied"]
    allow: bool
    reason_code: str
    obligations: list[str]
    trace: list[dict[str, str]]


class SinkCheckOut(Output):
    """Whether the session's highest label may reach a sink."""

    sink: str
    target: str
    scope: str | None
    label: DataClassName
    allowed: bool
    reason_code: str
    obligations: list[str]


class AccessSimulationIn(Input):
    """Simulate a user's access to an app (no call is made)."""

    sub: Annotated[str, Field(min_length=1, max_length=255)]
    app_id: uuid.UUID
    release_id: uuid.UUID | None = None
    scopes: list[Annotated[str, Field(max_length=300)]] | None = Field(default=None, max_length=256)
    arguments: dict[str, dict[str, Any]] = Field(default_factory=dict, max_length=256)


class AccessSimulationOut(Output):
    """What the gateway would decide for this user and release."""

    sub: str
    display_name: str | None
    app_id: uuid.UUID
    release_id: uuid.UUID
    visible: bool
    visibility_reason: str
    qualification: str
    groups: list[str]
    roles: list[str]
    session_label_ceiling: DataClassName
    decisions: list[ScopeDecisionOut]
    sinks: list[SinkCheckOut]
    notes: list[str]


_GROUP_NAME = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[\x21-\x7e]+$")]


class GroupSimulationIn(Input):
    """Simulate a member of these groups and roles across every live app (no call is made)."""

    groups: list[_GROUP_NAME] = Field(default_factory=list, max_length=64)
    roles: list[_GROUP_NAME] = Field(default_factory=list, max_length=64)
    #: Only these apps; all apps with a live version when left out.
    app_ids: list[uuid.UUID] | None = Field(default=None, max_length=500)


class GroupAppOut(Output):
    """What a member of the group may do in one app, and why."""

    app_id: uuid.UUID
    slug: str
    name: str
    release_id: uuid.UUID
    visible: bool
    visibility_reason: str
    granted: int
    denied: int
    session_label_ceiling: DataClassName
    decisions: list[ScopeDecisionOut]


class GroupSimulationOut(Output):
    """Per app: may a member of the group open it, which scopes are granted and why not."""

    groups: list[str]
    roles: list[str]
    apps: list[GroupAppOut]
    notes: list[str]


# -- information flows -------------------------------------------------------------------------


class FlowSourceOut(Output):
    """A declared data source with its class and whom the downstream system sees."""

    scope: str
    kind: str
    data_class: DataClassName
    #: Connector auth mode (``service_view`` for views); ``None`` for app storage.
    auth_mode: str | None = None
    #: ``user``: the person running the app; ``service``: the platform's credential.
    downstream_identity: Literal["user", "service"] | None = None


class ObservedOut(Output):
    """What the gateway observed at a sink in the last 30 days."""

    allowed: int
    denied: int
    max_class: DataClassName | None
    last_day: date | None


class FlowSinkOut(Output):
    """A sink with its policy for the app's highest label."""

    sink: str
    target: str
    scope: str | None
    max_class_in: DataClassName
    allowed: bool
    reason_code: str
    obligations: list[str]
    observed: ObservedOut
    status: Literal["ok", "blocked_by_policy", "violation"]
    note: str | None


class AppFlowsOut(Output):
    """Information flows of one app (current release)."""

    app_id: uuid.UUID
    slug: str
    name: str
    release_id: uuid.UUID | None
    label_ceiling: DataClassName
    sources: list[FlowSourceOut]
    sinks: list[FlowSinkOut]
    warnings: list[str]


# -- security events ---------------------------------------------------------------------------


class SecurityEventOut(Output):
    """A security event (pseudonymous actor, no payloads)."""

    id: uuid.UUID
    occurred_at: datetime
    source: str
    kind: str
    severity: str
    reason_code: str | None
    app_id: uuid.UUID | None
    release_id: str | None
    scope: str | None
    data_class: str | None
    sink: str | None
    actor_pseudonym: str | None
    count: int
    details: dict[str, Any]
    response: str | None
    acknowledged_at: datetime | None
    ack_note: str | None


class SecurityAckIn(Input):
    """Acknowledge an event."""

    note: Annotated[str, Field(min_length=1, max_length=2000)] | None = None


class SecurityBulkAckIn(Input):
    """Acknowledge several events with one note (F10)."""

    ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=200)]
    #: Required: a bulk acknowledgement must say why the events need no further action.
    note: Annotated[str, Field(min_length=3, max_length=2000)]


class SecurityBulkAckOut(Output):
    """What a bulk acknowledgement did."""

    acknowledged: list[uuid.UUID]
    #: Already acknowledged or unknown in this tenant.
    skipped: int


# -- settings and users ------------------------------------------------------------------------


class TenantSettingsOut(Output):
    """Tenant settings plus the active preset."""

    settings: dict[str, Any]
    version: int | None
    active_preset: str
    active_preset_version: int | None
    builtin_presets: list[str]
    #: Set (HTTP 202) when the change weakened link, budget or anomaly settings
    #: and waits for an approval; ``settings`` shows what is in force.
    pending_change_id: uuid.UUID | None = None


class PresetSelectIn(Input):
    """Propose switching to a built-in preset (an administrator approves)."""

    preset: Annotated[str, Field(min_length=1, max_length=64)]


class UserOut(Output):
    """An account from the principal cache."""

    sub: str
    display_name: str | None
    department: str | None
    account_type: str
    active: bool
    roles: list[str]
    groups: list[str]
    last_seen_at: datetime | None


class EvidenceAdminOut(Output):
    """A stored qualification record (no scores; spec 6.1)."""

    id: uuid.UUID
    level: str
    source: str
    achieved_at: datetime
    valid_until: datetime | None
    module_version: str | None
    revoked_at: datetime | None
    signature_valid: bool


class UserDetailOut(UserOut):
    """An account with qualification evidence and effective app access."""

    qualification: str
    qualification_state: str
    evidence: list[EvidenceAdminOut]
    apps: list[dict[str, Any]]


class GrantQualificationIn(Input):
    """Record evidence for a person (administrator import)."""

    level: Annotated[str, Field(pattern=r"^[Qq]?[0-4]$")]
    valid_until: datetime | None = None
    note: Annotated[str, Field(min_length=3, max_length=500)]


class RevokeIn(Input):
    """Revoke evidence."""

    reason: Annotated[str, Field(min_length=3, max_length=500)]


# -- configuration as code ---------------------------------------------------------------------


class ApplyResultOut(Output):
    """Result of applying one configuration document."""

    collection: str
    name: str
    status: Literal["applied", "unchanged", "dry_run", "pending_confirmation"]
    changed: bool
    diff: str
    change_id: uuid.UUID | None


class ConfigDocumentOut(Output):
    """A configuration document as it is in force."""

    collection: str
    name: str
    spec: dict[str, Any]
    version: int | None
    content_hash: str
    updated_at: datetime | None


class ConfigChangeOut(Output):
    """A change waiting for (or decided by) an administrator."""

    id: uuid.UUID
    collection: str
    name: str
    diff: str
    status: str
    proposed_at: datetime
    decided_at: datetime | None
    is_own: bool
    #: The change removes the document instead of replacing it.
    removal: bool = False
    #: Approvals a change still waits for when it needs more than one (ADR-0070):
    #: ``admin`` (a catalog approver) and/or ``data_owner``.
    waiting_for: list[Literal["admin", "data_owner"]] = Field(default_factory=list)
    #: Display names of who proposed and who decided, and the reason given: the
    #: four-eyes list names the requester, and a requester sees why and by whom
    #: her proposal was rejected. Only readers of the change list see them.
    proposed_by_name: str | None = None
    decided_by_name: str | None = None
    decision_reason: str | None = None


class ConfigDecisionIn(Input):
    """Reason for a decision."""

    reason: Annotated[str, Field(min_length=3, max_length=2000)] | None = None
