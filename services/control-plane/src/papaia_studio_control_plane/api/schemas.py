"""Request and response models of the public API (``/api/v1``).

Models are strict on input (``extra="forbid"``) so that typos in governance
calls fail loudly instead of being ignored, and explicit on output so the
generated OpenAPI document is the contract (spec section 8).
"""

from __future__ import annotations

import ipaddress
import re
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from papaia_studio_control_plane.answer_by import answer_by
from papaia_studio_control_plane.gitstore import BRANCH_PATTERN
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import SLUG_PATTERN
from papaia_studio_core.policy import KillLevel
from papaia_studio_core.write_actions import MAX_WRITE_ACTIONS, WriteAction

Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]
Sub = Annotated[str, Field(min_length=1, max_length=255)]
Reason = Annotated[str, Field(min_length=3, max_length=2000)]


class Input(BaseModel):
    """Base for request bodies."""

    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    """Base for responses (built from ORM rows)."""

    model_config = ConfigDict(from_attributes=True)


# -- me, notifications ---------------------------------------------------------


class QualificationOut(Output):
    """Effective qualification of a principal."""

    level: str
    maintenance_level: str
    state: str
    valid_until: datetime | None = None
    grace_until: datetime | None = None
    reminder_days: int | None = None


class MyQualificationOut(QualificationOut):
    """The caller's qualification, and whether reviews may wait for them."""

    #: The caller may decide reviews without holding a review role (as a
    #: colleague). A hint for the navigation; every decision is checked again.
    reviewer: bool = False


class UiProfileOut(Output):
    """What the console hides or shows (display only; the server enforces everything)."""

    size_profile: Literal["small", "professional", "midsize", "large"] | None
    hidden_areas: list[str]
    works_council_features: bool
    #: Feed items that still hold or wait (``open``, ``objected``,
    #: ``awaiting_decision``). The console keeps the feed in the menu while
    #: there are any, even after the works council was switched off (UI-10).
    works_council_pending: int = 0
    #: ``false`` in the papaia stack: audit is read in papaia-audit, so the
    #: console drops its own audit page (GV-01, ISB-P16).
    module_audit_view: bool = True


class MeOut(Output):
    """The caller as seen by the control plane."""

    sub: str
    tenant: str
    roles: list[str]
    groups: list[str]
    qualification: QualificationOut
    #: Console profile (M9).
    ui_profile: UiProfileOut | None = None
    #: Longest deputy period in days the server accepts (ADR-0074): the console
    #: shows it as the bound of the date picker.
    deputy_max_days: int
    #: Platform four-eyes setting in effect (Fidonis/papaia#808): ``on`` means a
    #: second person decides what the caller submitted; ``off`` lets her decide
    #: it herself. The console enables its decision buttons by it; the server
    #: checks every decision again.
    four_eyes: Literal["on", "off"] = "on"


class NotificationOut(Output):
    """One notification."""

    id: uuid.UUID
    kind: str
    app_id: uuid.UUID | None
    data: dict[str, Any]
    read_at: datetime | None
    created_at: datetime


# -- apps -----------------------------------------------------------------------


class FileIn(Input):
    """A file in a commit; ``content_base64=null`` deletes it."""

    path: Annotated[str, Field(min_length=1, max_length=512)]
    content_base64: str | None


class AppCreate(Input):
    """Create an app (empty starter or with initial files)."""

    slug: Annotated[str, Field(pattern=SLUG_PATTERN)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    team: Name
    description: Annotated[str, Field(max_length=2000)] = ""
    files: list[FileIn] | None = Field(default=None, max_length=500)
    via: Literal["ui", "cli", "builder", "api"] = "api"


class ForkCreate(Input):
    """Fork an app (code only)."""

    slug: Annotated[str, Field(pattern=SLUG_PATTERN)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    team: Name
    via: Literal["ui", "cli", "builder", "api"] = "api"


class AppPatch(Input):
    """Mutable app metadata outside the manifest."""

    emergency_contact: Annotated[str, Field(max_length=255)] | None = None


class AppOut(Output):
    """An app."""

    id: uuid.UUID
    slug: str
    name: str
    description: str
    team: str
    state: str
    tier: str | None
    data_class: str | None
    reach: str
    criticality: str
    emergency_contact: str | None
    seasonal: bool
    forked_from_app_id: uuid.UUID | None
    current_release_id: uuid.UUID | None
    next_recert_due_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime
    #: Forced by the administration: every change needs review (S11).
    audit_relevant_forced: bool = False
    #: Why the app is frozen (``works_council_objection`` only the works council lifts).
    freeze_reasons: list[str] = []


class DraftCreate(Input):
    """Start a new draft from a commit."""

    name: Annotated[str, Field(pattern=BRANCH_PATTERN)]
    from_commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")] | None = None


class DraftOut(Output):
    """A draft (branch)."""

    name: str
    head_sha: str
    updated_at: datetime


class CommitCreate(Input):
    """Commit changes to a draft; ``parent`` must be the current draft head."""

    draft: Annotated[str, Field(pattern=BRANCH_PATTERN)] = "main"
    parent: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    message: Annotated[str, Field(min_length=1, max_length=2000)]
    changes: list[FileIn] = Field(min_length=1, max_length=500)
    via: Literal["ui", "cli", "builder", "api"] = "api"


class CommitOut(Output):
    """A commit index entry. Authors are shown as trail pseudonyms."""

    sha: str
    parent_sha: str | None
    draft: str
    message: str
    via: str
    created_at: datetime


class FileListOut(Output):
    """Files of a commit."""

    commit: str
    files: dict[str, int]


class FileOut(Output):
    """One file of a commit."""

    path: str
    content_base64: str


class ReleaseCreate(Input):
    """Request a release (the human publish click)."""

    draft: Annotated[str, Field(pattern=BRANCH_PATTERN)] = "main"
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")] | None = None
    promote_on_approval: bool = True


class NameOut(Output):
    """A name in both console languages, as it was when it was written down."""

    de: str
    en: str


class ApproverOut(Output):
    """One of the alternatives that may decide an entry.

    ``role`` is set for an approver role, ``label`` for a person or a group; an
    account id or a group id is never part of it.
    """

    kind: Literal["person", "group", "role"]
    role: str | None = None
    label: NameOut | None = None


class ApprovalBecauseOut(Output):
    """The condition of the additional rule that asked for an entry."""

    kind: Literal["connection", "data_source", "target", "team"]
    id: str


class ApprovalEntryOut(Output):
    """One decision a version needs; any one of ``alternatives`` gives it (ADR-0109)."""

    #: What claim, approve, reject, request-changes and delegate name in ``role``.
    key: str
    #: ``preset``, ``rule`` (the administrators' row), ``additional`` (one of
    #: their additional rules), ``egress`` or ``works_council``.
    origin: Literal["preset", "rule", "additional", "egress", "works_council"]
    because: ApprovalBecauseOut | None = None
    alternatives: list[ApproverOut]


class ApprovalOut(Output):
    """Who approves a version, and when: what the author reads before submitting."""

    #: ``none``: it goes live at once and nobody has to approve it.
    when: Literal["none", "live_first", "before_use"]
    #: Why: ``harmless`` (tier G), ``unchanged`` (no change that needs a review),
    #: ``rule`` (the administrators ask for no approval), ``required``,
    #: ``import`` / ``service_account`` (always approved), ``owed`` (the open
    #: review of the live version passes to this one).
    reason: Literal[
        "harmless", "unchanged", "rule", "required", "import", "service_account", "owed", "rejected"
    ]
    entries: list[ApprovalEntryOut]
    #: Working days until the decision is due (0 without one).
    days: int
    #: Two entries need two different people.
    distinct_people: bool
    #: Version of the approval rules (0: none, the preset decides).
    rules_version: int


class ReleaseDecisionOut(Output):
    """One approver decision as the people responsible for the app see it: no name.

    ``reason`` is set for a rejection and for requested changes.
    """

    role: str
    #: The author approved her own version ("Selbst freigegeben").
    self_approval: bool = False
    decision: str
    created_at: datetime
    reason: str | None = None


class ReleaseReviewOut(Output):
    """Where the review of a release stands: who has to approve, who has, until when."""

    status: str
    required_roles: list[str]
    entries: list[ApprovalEntryOut] = Field(default_factory=list)
    due_at: datetime
    decisions: list[ReleaseDecisionOut]


class ReleaseWorksCouncilOut(Output):
    """The works council's state of a release; reasons without the name of who objected."""

    status: str
    objection_deadline: datetime | None = None
    #: The release cannot go live now, whatever the review says.
    holds: bool
    reasons: list[str]


class ReleaseOut(Output):
    """An immutable release."""

    id: uuid.UUID
    app_id: uuid.UUID
    number: int
    commit_sha: str
    digest: str
    status: str
    tier: str
    data_class: str
    reviewed: bool
    sampled: bool
    approved_scopes: list[str]
    risk: dict[str, Any]
    diff: list[dict[str, Any]]
    promoted_at: datetime | None
    created_at: datetime
    #: The earlier release this one restores (spec S-12); ``None`` otherwise.
    restored_from_release_id: uuid.UUID | None = None
    #: Only for the app's owners and internal readers, on the release list and the release.
    review: ReleaseReviewOut | None = None
    works_council: ReleaseWorksCouncilOut | None = None


class ReleaseDetailOut(ReleaseOut):
    """Release with manifest, check report and SBOM."""

    manifest: dict[str, Any]
    check_report: dict[str, Any]
    sbom: dict[str, Any]


class OwnersIn(Input):
    """New owners of an app."""

    accountable: Sub
    deputy: Sub | None = None


class OwnersOut(Output):
    """Owners of an app, with their display names where the directory knows them."""

    accountable: str | None = None
    deputy: str | None = None
    accountable_name: str | None = None
    deputy_name: str | None = None


class DeputyCandidateOut(Output):
    """A team member the accountable person may choose as deputy (ADR-0060).

    Only the display name and an opaque handle: no account id, e-mail, user
    name, department or qualification.
    """

    handle: str
    display_name: str
    current: bool


class DeputyCandidatesOut(Output):
    """Deputy picker answer: the app's team and at most 20 names."""

    team: str
    team_display_name: str
    current: str | None = Field(description="Display name of the current deputy, if any.")
    items: list[DeputyCandidateOut]
    truncated: bool = Field(description="More people match; narrow the search.")


class DeputyChoiceIn(Input):
    """The chosen person, by the handle from the candidate list."""

    handle: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")]


class DeputyChoiceOut(Output):
    """The deputy now in place."""

    deputy: str


class AccountableChoiceOut(Output):
    """The accountable person now in place."""

    accountable: str


class OwnershipOut(Output):
    """One ownership entry."""

    app_id: uuid.UUID
    sub: str
    role: str


# -- reviews ----------------------------------------------------------------------


class ReviewDecisionOut(Output):
    """One approver decision on a review.

    ``decided_by_name`` is the display name of the person who decided (never
    the subject id): the next approver must know whom to ask (ADR-0065).
    ``reason`` is what the person wrote; everybody who may read the review reads it.
    """

    role: str
    decision: str
    created_at: datetime
    decided_by_name: str | None = None
    reason: str | None = None
    #: The author approved her own version ("Selbst freigegeben").
    self_approval: bool = False


class ReviewOut(Output):
    """A review."""

    id: uuid.UUID
    app_id: uuid.UUID
    release_id: uuid.UUID
    kind: str
    tier: str
    #: Keys of the entries; ``entries`` says who may decide each.
    required_roles: list[str]
    entries: list[ApprovalEntryOut]
    status: str
    claimed_by: str | None
    due_at: datetime
    closed_at: datetime | None
    created_at: datetime
    #: Display context for the queue (filled by the reviews API; ADR-0026).
    app_name: str | None
    app_slug: str | None
    #: True when the caller holds the claim; the console never compares subject ids.
    claimed_by_me: bool
    #: Decisions so far, by role, with the decider's display name (ADR-0065).
    decisions: list[ReviewDecisionOut]
    #: Summary of the reviewed release for the queue and the review header
    #: (ADR-0065): version number, the team it belongs to, its data class, the
    #: requester's display name (never the subject id), stated purpose and reach.
    release_number: int | None = None
    team: str | None = None
    data_class: str | None = None
    requested_by_name: str | None = None
    purpose: str | None = None
    reach: str | None = None
    #: Keys of the entries the caller may act under on this open review right now
    #: (the same eligibility check as claim and approve; empty when closed or
    #: when the caller requested the release). A hint: every call is checked again.
    my_roles: list[str] = Field(default_factory=list)
    #: Approved, but not running: an owner of the app puts the version live. So it is when
    #: another version went live since the review was opened.
    waits_for_owner: bool = False


class ReviewRoleIn(Input):
    """Act on one entry of the review.

    ``role`` is the entry's ``key``: the name of an approver role
    (``team_reviewer``, ``data_owner``, ``iso``, ``dpo``, ``works_council``,
    ``peer``) for an entry of that role alone, else ``entry-…``.
    """

    role: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]


class ReviewApproveIn(ReviewRoleIn):
    """Approval with an optional comment."""

    comment: Annotated[str, Field(max_length=2000)] | None = None


class ReviewRejectIn(ReviewRoleIn):
    """Rejection with a mandatory reason."""

    reason: Reason


class ReviewChangesIn(ReviewRoleIn):
    """Send a review back for changes, with what should change (ADR-0065)."""

    comment: Reason


class ReviewReassignIn(Input):
    """Move the review to the approvers of the rule in force today."""

    reason: Reason


class ReviewDelegateIn(ReviewRoleIn):
    """Delegate a role on one review."""

    to: Sub


# -- qualification ------------------------------------------------------------------


class EvidenceIn(Input):
    """One evidence record (JSON import)."""

    sub: Sub
    level: Annotated[str, Field(pattern=r"^[Qq]?[0-4]$")]
    source: Literal["lms", "admin_import", "idp_group"] = "lms"
    achieved_at: datetime
    valid_until: datetime | None = None
    module_version: Annotated[str, Field(max_length=64)] | None = None


class EvidenceImport(Input):
    """JSON import."""

    records: list[EvidenceIn] = Field(min_length=1, max_length=10_000)


class ImportResult(Output):
    """Number of imported records."""

    imported: int


class QuizSubmit(Input):
    """Answers to a quiz module."""

    version: Annotated[str, Field(max_length=64)]
    answers: dict[str, list[str]] = Field(max_length=200)


class QuizResult(Output):
    """Pass/fail and the resulting qualification."""

    passed: bool
    qualification: QualificationOut


# -- inventory ----------------------------------------------------------------------


class LegacyToolIn(Input):
    """Register a tool that is not hosted on papaia Studio."""

    name: Annotated[str, Field(min_length=1, max_length=120)]
    kind: Literal["spreadsheet", "desktop_db", "low_code", "external_web", "chat_artifact", "other"]
    location: Annotated[str, Field(min_length=1, max_length=500)]
    team: Name
    accountable: Sub
    deputy: Sub | None = None
    data_class: DataClass
    purpose: Annotated[str, Field(max_length=2000)] = ""
    criticality: Literal["low", "medium", "high"] = "low"
    target_date: date | None = None


class LegacyToolPatch(Input):
    """Update a legacy tool."""

    location: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    data_class: DataClass | None = None
    purpose: Annotated[str, Field(max_length=2000)] | None = None
    criticality: Literal["low", "medium", "high"] | None = None
    target_date: date | None = None
    status: Literal["active", "migrating", "decommissioned"] | None = None
    decommission_evidence: Annotated[str, Field(max_length=4000)] | None = None
    migrated_to_app_id: uuid.UUID | None = None


class LegacyToolOut(Output):
    """A legacy tool."""

    id: uuid.UUID
    name: str
    kind: str
    location: str
    team: str
    accountable_sub: str
    deputy_sub: str | None
    data_class: str
    purpose: str
    criticality: str
    target_date: date | None
    status: str
    decommission_evidence: str | None
    migrated_to_app_id: uuid.UUID | None
    next_recert_due_at: datetime | None
    created_at: datetime


class HandoverOut(Output):
    """A handover task (the trigger is not exposed)."""

    id: uuid.UUID
    app_id: uuid.UUID | None
    legacy_tool_id: uuid.UUID | None
    team: str
    deadline: datetime
    status: str
    created_at: datetime


class HandoverComplete(Input):
    """New owners."""

    accountable: Sub
    deputy: Sub | None = None


class RecertificationOut(Output):
    """A recertification."""

    id: uuid.UUID
    app_id: uuid.UUID | None
    legacy_tool_id: uuid.UUID | None
    due_at: datetime
    status: str
    confirmed_at: datetime | None
    created_at: datetime


class RecertificationConfirm(Input):
    """Each item must be confirmed (``true``)."""

    purpose: bool
    audience: bool
    scopes: bool
    retention: bool
    criticality: bool


# -- catalog ------------------------------------------------------------------------


#: ``env:NAME`` or ``file:/path``: the gateway resolves credentials locally, so
#: a secret never travels through this API (ADR-0016).
SecretRef = Annotated[str, Field(pattern=r"^(env:[A-Z][A-Z0-9_]{0,127}|file:/\S{1,1023})$")]
HttpUrl = Annotated[str, Field(pattern=r"^https?://\S+$", max_length=2048)]
GroupList = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=255)]], Field(max_length=64)
]


def _outbound_host(url: str) -> str:
    """Refuse URLs that point at link-local, unspecified or cloud metadata addresses.

    The gateway sends user data and tokens to catalog URLs and returns the
    answers to apps, so a URL like ``http://169.254.169.254/`` would turn the
    catalog into a read-anything request forger (SR-02). Loopback and private
    networks stay allowed because connectors usually run next to the gateway.
    """
    try:
        host = (urlsplit(url).hostname or "").rstrip(".").casefold()
    except ValueError as exc:
        raise ValueError("not a valid URL") from exc
    if host in _METADATA_HOSTS:
        raise ValueError("cloud metadata hosts are not allowed")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # ``2852039166`` or ``0xa9.0xfe.0xa9.0xfe`` resolve to IPv4 addresses
        # in most resolvers; only canonical dotted addresses are accepted.
        if _NUMERIC_HOST.fullmatch(host):
            raise ValueError("numeric hosts must be canonical IP addresses") from None
        return url
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if address.is_link_local or address.is_unspecified or address.is_multicast:
        raise ValueError("link-local, unspecified and multicast addresses are not allowed")
    return url


_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata", "instance-data"})
_NUMERIC_HOST = re.compile(r"(?:0x[0-9a-f]*|[0-9]+)(?:\.(?:0x[0-9a-f]*|[0-9]+)){0,3}")

#: An outbound http(s) URL the gateway may call (see :func:`_outbound_host`).
OutboundUrl = Annotated[HttpUrl, AfterValidator(_outbound_host)]


class TokenExchangeIn(Input):
    """How the gateway obtains an IdP token for a ``token_exchange`` connector."""

    kind: Literal["rfc8693", "entra_obo"]
    token_endpoint: HttpUrl
    client_id: Annotated[str, Field(min_length=1, max_length=255)]
    client_secret_ref: SecretRef
    audience: Annotated[str, Field(max_length=255)] | None = None
    scope: Annotated[str, Field(max_length=1000)] | None = None


KnowledgeSource = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$")]
#: ``platform:[core:]<owner>/<id>[@<version>]`` (ADR-0070); absent = registered by hand.
ConnectorOrigin = Annotated[
    str,
    Field(
        max_length=255,
        pattern=(
            r"^platform:(?:core:)?[a-z0-9][a-z0-9_-]{0,63}/[a-z0-9][a-z0-9._-]{0,127}"
            r"(@[A-Za-z0-9._+-]{1,40})?$"
        ),
    ),
]
#: ``person:<sub>`` or ``group:<name>``: who decides about a source's data.
DataOwner = Annotated[str, Field(max_length=300, pattern=r"^(person|group):[^\s:][^\s]{0,254}$")]
#: Dotted path inside a result item, at most three segments (S4).
AttributePath = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}(\.[A-Za-z0-9_-]{1,64}){0,2}$")]


class DocumentClassRuleIn(Input):
    """One rule: items whose attribute matches ``match`` carry at least ``class``."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    match: Annotated[str, Field(min_length=1, max_length=255)]
    data_class: DataClass = Field(alias="class")


class DocumentClassificationIn(Input):
    """Per-item classes from result metadata (S4, ADR-0041).

    The item class is the maximum of the tool class and every matching rule,
    so a rule can raise but never lower what a tool returns.
    """

    tools: list[Name] = Field(min_length=1, max_length=64)
    items: Annotated[str, Field(pattern=r"^([A-Za-z0-9_-]{1,64})?$")] = ""
    attribute: AttributePath
    match_on: Literal["name", "id"] = "name"
    rules: list[DocumentClassRuleIn] = Field(min_length=1, max_length=200)
    when_unreadable: Literal["highest_rule_class", "refuse"] = "highest_rule_class"


class ConnectorIn(Input):
    """Register or update a connector."""

    name: Name
    url: OutboundUrl
    transport: Literal["streamable_http"] = "streamable_http"
    auth_mode: Literal["gateway_sts", "token_exchange", "service_view", "legacy_passthrough"]
    audience: Annotated[str, Field(min_length=1, max_length=255)]
    location: Literal["local", "eu", "third_country"] = "local"
    processor_agreement: bool = False
    token_exchange: TokenExchangeIn | None = None
    timeout_seconds: Annotated[float, Field(gt=0, le=300)] | None = None
    enabled: bool = True
    #: Knowledge-map source id this connector serves (KM-4); changes no data flow.
    knowledge_source: KnowledgeSource | None = None
    #: Whether tool calls carry the app context assertion (S1). Unset means
    #: ``send`` for ``token_exchange`` and ``legacy_passthrough``; ignored otherwise.
    context_assertion: Literal["off", "send"] | None = None
    document_classification: DocumentClassificationIn | None = None
    #: How writing functions are confirmed, named and reversed (S-04 no. 3).
    write_actions: (
        Annotated[dict[Name, WriteAction], Field(max_length=MAX_WRITE_ACTIONS)] | None
    ) = None
    #: Where the entry came from (ADR-0070); unset when registered by hand.
    origin: ConnectorOrigin | None = None
    #: Who approves weakenings of this source (``person:<sub>`` or ``group:<name>``).
    data_owner: DataOwner | None = None


class ConnectorOut(Output):
    """A connector."""

    id: uuid.UUID
    name: str
    url: str
    transport: str
    auth_mode: str
    audience: str
    location: str
    processor_agreement: bool
    config: dict[str, Any]
    enabled: bool
    #: ``active`` or ``pending_creation`` (a new entry waiting for an approval).
    state: Literal["active", "pending_creation"] = "active"
    knowledge_source: str | None = None
    origin: str | None = None
    data_owner: str | None = None
    created_at: datetime
    #: Set when the request changed protection-relevant fields: the change
    #: waits for an approval (``POST /config-changes/{id}:approve``) and
    #: the body shows what is still in force (HTTP 202, ADR-0030).
    pending_change_id: uuid.UUID | None = None


class ToolPin(Input):
    """Pin a tool with its definition as the MCP server lists it."""

    name: Name
    access: Literal["read", "write", "delete"] = "read"
    data_class: DataClass
    required_groups: GroupList = Field(default_factory=list)
    description: Annotated[str, Field(max_length=10_000)] | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] | None = None


class ToolPins(Input):
    """Pin (or re-pin) several tools at once."""

    tools: list[ToolPin] = Field(min_length=1, max_length=256)


class ToolOut(Output):
    """A pinned tool with drift state."""

    name: str
    access: str
    data_class: str
    required_groups: list[str]
    schema_hash: str
    pinned_at: datetime
    observed_schema_hash: str | None
    observed_at: datetime | None
    drift: bool
    missing: bool
    pending_change: dict[str, Any] | None = None


class ToolProtection(BaseModel):
    """Access, data class and groups of a tool."""

    access: str
    data_class: str
    required_groups: list[str]


class ToolChangeOut(BaseModel):
    """A pending weakening of a tool's protection, waiting for a data owner (F2)."""

    connector: str
    tool: str
    current: ToolProtection
    proposed: ToolProtection
    #: Display name of the proposer; never the subject id.
    proposed_by_name: str | None
    proposed_at: datetime | None
    #: The caller proposed it, so they cannot approve it (four eyes).
    mine: bool


class DriftReport(Output):
    """Drift summary of a connector."""

    connector: str
    drifted: list[str]
    missing: list[str]
    checked_at: datetime | None


class UserContextIn(Input):
    """Which claim names the person for row-level security (S5, PostgreSQL only).

    Default ``sub``: the one claim the person can never change (RT-11). The
    gateway uses ``email`` only when the IdP marks it verified, and
    ``preferred_username`` is safe only where people cannot edit it.
    """

    user_claim: Literal["preferred_username", "sub", "email"] = "sub"
    groups: bool = True


#: Options stored in ``data_sources.options`` (no secrets among them).
SOURCE_OPTION_KEYS = (
    "dsn",
    "user_context",
    "token_exchange",
    "dialect",
    "odata_version",
    "path",
    "format",
    "encoding",
    "delimiter",
    "decimal",
    "dataset_id",
    "workspace_id",
)


class DataSourceIn(Input):
    """Where views run. Only secret references, never credentials.

    ``kind`` decides which fields apply (ADR-0039): ``postgres`` (``dsn_ref``),
    ``mssql`` (``dsn`` without password plus ``credential_ref``), ``rest``
    (``base_url``, optional OData ``dialect``), ``file`` (``path`` relative to
    the operator's read-only mount, C3) and ``powerbi`` (``dataset_id``,
    always the person's token, C9). ``identity`` says whose rights the source
    applies: the platform's login (``service``), the person handed to
    PostgreSQL row-level security (``user_context``) or the person's own
    exchanged token (``user_token``).
    """

    name: Name
    kind: Literal["postgres", "mssql", "rest", "file", "powerbi"]
    dsn_ref: SecretRef | None = None
    #: MS SQL connection string without password:
    #: ``mssql://<user>@<host>:<port>/<database>?encrypt=strict``.
    dsn: Annotated[str, Field(min_length=10, max_length=1000)] | None = None
    base_url: OutboundUrl | None = None
    credential_ref: SecretRef | None = None
    pool_max_size: Annotated[int, Field(ge=1, le=64)] = 4
    statement_timeout_ms: Annotated[int, Field(ge=100, le=600_000)] = 15_000
    enabled: bool = True
    identity: Literal["service", "user_context", "user_token"] = "service"
    user_context: UserContextIn | None = None
    token_exchange: TokenExchangeIn | None = None
    dialect: Literal["plain", "odata"] | None = None
    odata_version: Literal["2", "4"] | None = None
    path: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    format: Literal["csv", "datev_extf"] | None = None
    encoding: Literal["utf-8", "utf-8-sig", "cp1252", "latin-1"] | None = None
    delimiter: Annotated[str, Field(min_length=1, max_length=1)] | None = None
    decimal: Literal[",", "."] | None = None
    dataset_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,64}$")] | None = None
    workspace_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,64}$")] | None = None


class DataSourceOut(Output):
    """A data source (references only)."""

    id: uuid.UUID
    name: str
    kind: str
    dsn_ref: str | None
    base_url: str | None
    credential_ref: str | None
    pool_max_size: int
    statement_timeout_ms: int
    enabled: bool
    identity: str = "service"
    #: Kind-specific settings (no secrets): see :data:`SOURCE_OPTION_KEYS`.
    options: dict[str, Any] = Field(default_factory=dict)
    #: ``active`` or ``pending_creation`` (a new entry waiting for an approval).
    state: Literal["active", "pending_creation"] = "active"
    created_at: datetime
    #: Set when the request changed protection-relevant fields: the change
    #: waits for an approval (``POST /config-changes/{id}:approve``) and
    #: the body shows what is still in force (HTTP 202, ADR-0030).
    pending_change_id: uuid.UUID | None = None


class ViewParamSpec(Input):
    """A declared view parameter; undeclared parameters are rejected by the gateway."""

    type: Literal["string", "integer", "number", "boolean", "date"]
    required: bool = False
    max_length: Annotated[int, Field(ge=1, le=4096)] = 256
    enum: list[str | int] | None = Field(default=None, max_length=1000)


Ident = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]


class FileFilterIn(Input):
    """A column of a file view compared for equality with one view parameter."""

    column: Annotated[str, Field(min_length=1, max_length=128)]
    param: Ident


class FileAggregateIn(Input):
    """An aggregate over one column of a file view."""

    column: Annotated[str, Field(min_length=1, max_length=128)]
    fn: Literal["sum", "count", "avg", "min", "max"]


class FileViewIn(Input):
    """Declarative view over a CSV or DATEV file (C3): no query language."""

    columns: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=256
    )
    filters: list[FileFilterIn] = Field(default_factory=list, max_length=32)
    group_by: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default_factory=list, max_length=32
    )
    aggregates: list[FileAggregateIn] = Field(default_factory=list, max_length=32)


class ViewIn(Input):
    """Register or update a data view (ADR-0006).

    ``query`` is SQL (PostgreSQL, MS SQL), a REST path or OData entity set, or
    a DAX query (Power BI); file sources use ``file_view`` instead (C3).
    """

    name: Name
    source: Name
    query: Annotated[str, Field(max_length=65_536)] = ""
    file_view: FileViewIn | None = None
    #: File views: templates warn when the file is older than this (C3).
    stale_after_hours: Annotated[int, Field(ge=1, le=24 * 366)] | None = None
    params: dict[Ident, ViewParamSpec] = Field(default_factory=dict, max_length=64)
    columns: list[Ident] = Field(default_factory=list, max_length=256)
    k_column: Ident = "n"
    max_rows: Annotated[int, Field(ge=1, le=100_000)] = 1000
    rows_path: Annotated[str, Field(max_length=255)] | None = None
    data_class: DataClass
    owner: Sub
    purpose: Annotated[str, Field(min_length=3, max_length=2000)]
    aggregating: bool = False
    k_min: Annotated[int, Field(ge=5, le=1000)] | None = None
    required_groups: GroupList = Field(default_factory=list)
    enabled: bool = True

    @model_validator(mode="after")
    def _has_definition(self) -> ViewIn:
        if not self.query.strip() and self.file_view is None:
            raise ValueError("a view needs a query or a file_view definition")
        if self.query.strip() and self.file_view is not None:
            raise ValueError("a view has either a query or a file_view definition")
        return self


class ViewOut(Output):
    """A data view."""

    id: uuid.UUID
    name: str
    definition: dict[str, Any]
    params: dict[str, Any]
    data_class: str
    owner_sub: str
    purpose: str
    aggregating: bool
    k_min: int | None
    required_groups: list[str]
    enabled: bool
    created_at: datetime
    #: Whose rights the view runs with, from its source (S5, read-only):
    #: ``service`` is the platform's own login ("runs with platform rights").
    identity_mode: Literal["service", "user_context", "user_token"] = "service"
    #: Set when the request changed protection-relevant fields: the change
    #: waits for an approval (``POST /config-changes/{id}:approve``) and
    #: the body shows what is still in force (HTTP 202, ADR-0030).
    pending_change_id: uuid.UUID | None = None


#: Forms of access keys: a known prefix with a long random part, or a signed token.
_KEY_LIKE = re.compile(
    r"(?i:\b(?:bearer\s+\S{8,}|(?:sk-|gsk_|hf_|gh[a-z]_|glpat-|xox[a-z]-)[a-z0-9_-]{16,}))"
    r"|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
)


def _no_key(value: str) -> str:
    """Refuse an access key pasted where a name belongs: names are stored and shown (ADR-0110)."""
    if _KEY_LIKE.search(value):
        raise ValueError("this looks like an access key; name a secret reference instead")
    return value


def _key_reference(ref: str) -> str:
    """Refuse a reference whose name looks like the key itself.

    ``env:`` in front of a pasted key would store and show it. A name consists of
    short words; twenty letters and digits in a row are none.
    """
    for word in re.split(r"[^A-Za-z0-9]+", _no_key(ref)):
        if len(word) >= 20 and re.search(r"\d", word) and re.search(r"[A-Za-z]", word):  # noqa: PLR2004
            raise ValueError("this looks like an access key; name a secret reference instead")
    return ref


def _plain_base_url(url: str) -> str:
    """Refuse credentials and parameters in a model address.

    The address is stored, shown and part of the change a second person reads.
    The gateway appends its paths to it, so a query never worked.
    """
    parts = urlsplit(url)
    if "@" in parts.netloc or "?" in url or "#" in url:
        raise ValueError("no user name, password or parameters in the address")
    return url


class LlmBackendIn(Input):
    """A chat-completions compatible endpoint serving one alias."""

    id: Annotated[Name, AfterValidator(_no_key)]
    base_url: Annotated[OutboundUrl, AfterValidator(_plain_base_url)]
    model: Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_no_key)]
    api_key_ref: Annotated[SecretRef, AfterValidator(_key_reference)] | None = None
    location: Literal["local", "eu", "third_country"]
    max_class: DataClass
    #: The model behind it reads images: apps may send it documents (ADR-0103).
    images: bool = False


class LlmModelIn(Input):
    """Register or update a model alias with backends in preference order."""

    alias: Annotated[Name, AfterValidator(_no_key)]
    backends: list[LlmBackendIn] = Field(min_length=1, max_length=8)
    required_groups: GroupList = Field(default_factory=list)
    enabled: bool = True


class LlmModelOut(Output):
    """A model alias."""

    id: uuid.UUID
    alias: str
    backends: list[dict[str, Any]]
    location: str
    max_class: str
    required_groups: list[str]
    enabled: bool
    #: ``active`` or ``pending_creation`` (a new entry waiting for an approval).
    state: Literal["active", "pending_creation"] = "active"
    created_at: datetime
    #: Set when the request changed protection-relevant fields: the change
    #: waits for an approval (``POST /config-changes/{id}:approve``) and
    #: the body shows what is still in force (HTTP 202, ADR-0030).
    pending_change_id: uuid.UUID | None = None
    #: How the platform catalog bounds the first backend (STU-04-A3): ``none``
    #: stand-alone, ``within`` its class is not above the catalog class,
    #: ``bounded`` it is and the catalog class counts, ``closed`` the catalog
    #: gives its route no usable class and every call is refused.
    platform_bound: Literal["none", "within", "bounded", "closed"] = "none"
    #: The catalog class of that backend's route (``within`` and ``bounded``).
    platform_max_class: str | None = None


# -- kill switches, policies ------------------------------------------------------------


class KillSwitchIn(Input):
    """Trigger a kill switch."""

    level: KillLevel
    target: Annotated[str, Field(min_length=1, max_length=300, pattern=r"^\S+$")]
    reason: Reason


class LiftIn(Input):
    """Lift a kill switch."""

    reason: Reason


class KillSwitchOut(Output):
    """A kill switch."""

    id: uuid.UUID
    level: str
    target: str
    reason: str
    active: bool
    confirmed_at: datetime | None
    escalated_at: datetime | None
    lifted_at: datetime | None
    #: Open request to lift it (KE-15): a different person completes it.
    lift_requested_at: datetime | None = None
    created_at: datetime
    #: True when the caller triggered it: the console disables "confirm" (four eyes).
    is_own: bool
    #: True when the caller requested the open lift: the console disables
    #: completing it (the server refuses the same person as well).
    lift_requested_by_me: bool = False
    #: What the target is called, so nobody confirms a bare id: the app name
    #: (app and release levels; release adds the version number) or the
    #: person's display name (owner level). ``None`` for other levels or an
    #: unknown target.
    target_name: str | None = None
    #: The app an app or release switch stops, for a link to its record.
    target_app_id: uuid.UUID | None = None
    #: Release number of a release switch.
    target_release_number: int | None = None


class ImpactOut(Output):
    """Impact preview."""

    apps: int
    users: int | None
    high_criticality_apps: list[str]


class PolicyIn(Input):
    """Propose a preset version (YAML)."""

    content: Annotated[str, Field(min_length=1, max_length=200_000)]


class PolicyRejectIn(Input):
    """Reject a proposal."""

    reason: Reason


class PolicyOut(Output):
    """A policy version."""

    id: uuid.UUID
    kind: str
    version: int
    name: str
    content_hash: str
    status: str
    decided_at: datetime | None
    created_at: datetime
    #: True when the caller proposed it: the console disables "approve" (four eyes).
    #: Optional on the wire for older clients; the console treats "absent" as own (fail closed).
    is_own: bool | None = None


class PolicyDetailOut(PolicyOut):
    """Policy version with content."""

    content: str


class PresetFieldOut(Output):
    """How the console's preset editor renders one field (C6, core ``field_metadata``)."""

    name: str
    type: str
    allowed: list[str]
    floor_key: str | None
    help_key: str
    minimum: float | None = None
    maximum: float | None = None
    ceiling: str | None = None


class PresetsOut(Output):
    """Built-in presets and the active one."""

    builtin: list[str]
    active_name: str
    active_version: int | None
    active: dict[str, Any]
    #: Field metadata for the console's preset editor (C6); additive.
    fields: list[PresetFieldOut] = Field(default_factory=list)
    #: The shipped presets' content, so the editor can start from any of them (C6).
    builtin_documents: dict[str, dict[str, Any]] = Field(default_factory=dict)


# -- trail, subjects ----------------------------------------------------------------------


class TrailEventOut(Output):
    """A trail event."""

    seq: int
    event_type: str
    actor: str | None
    occurred_at: datetime
    body: dict[str, Any]
    prev_hash: str
    hash: str
    #: The app the event is about (``subject.app_id``), and its current name (F11).
    app_id: str | None = None
    app_name: str | None = None


class TrailPage(Output):
    """A page of trail events (ordered by sequence, ascending or descending)."""

    items: list[TrailEventOut]
    #: Next page of an ascending read (``after_seq``).
    next_after_seq: int | None
    #: Next page of a descending read (``before_seq``).
    next_before_seq: int | None = None


class TrailVerifyOut(Output):
    """Chain verification result."""

    ok: bool
    checked: int
    first_invalid_seq: int | None
    last_seq: int | None
    last_hash: str
    anchor_day: date | None


class ReidentifyIn(Input):
    """Break-glass re-identification."""

    pseudonyms: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(
        min_length=1, max_length=50
    )
    justification: Annotated[str, Field(min_length=20, max_length=4000)]
    incident_reference: Annotated[str, Field(min_length=3, max_length=200)]


class SubjectSearchIn(Input):
    """Open a data subject request."""

    reference: Annotated[str, Field(min_length=3, max_length=120)]
    identifiers: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        min_length=1, max_length=20
    )
    #: ``access`` (Art. 15) or ``erasure`` (Art. 17, the search result is the
    #: erasure request a second coordinator approves; ADR-0023).
    kind: Literal["access", "erasure"] = "access"


class SubjectEraseIn(Input):
    """Request erasure for a searched request."""

    request_id: uuid.UUID


class SubjectRequestCloseIn(Input):
    """Close a correction request (Art. 16): done, or rejected with a reason."""

    outcome: Literal["done", "rejected"]
    reason: Annotated[str, Field(min_length=3, max_length=2000)] | None = None

    @model_validator(mode="after")
    def _a_rejection_has_a_reason(self) -> SubjectRequestCloseIn:
        if self.outcome == "rejected" and (self.reason is None or not self.reason.strip()):
            raise ValueError("a rejection needs a reason")
        return self


class SubjectListOut(Output):
    """How many entries of one of the platform's own lists a request covers."""

    table: Literal["flow_run_starts", "flow_enable_requests", "personal_apps", "approver_names"]
    entries: int


class SubjectRequestOut(Output):
    """A data subject request (no identifiers)."""

    id: uuid.UUID
    reference: str
    kind: str
    status: str
    results: list[dict[str, Any]]
    #: The person's lists on the platform the request covers, as numbers (ADR-0100):
    #: what an approval copies or deletes beside the app stores.
    own_lists: list[SubjectListOut] = []
    #: How many accounts the identifiers named. With 0 the lists were not covered: only
    #: the principal id finds an account for certain. ``None``: not known.
    matched_accounts: int | None = None
    created_at: datetime
    completed_at: datetime | None
    #: The person's own words (self-service requests).
    note: str | None = None
    #: Who asked, for a request from "My data"; ``None`` for one a coordinator opened.
    person_name: str | None = None
    #: Who approved the copy or the erasure.
    approved_by_name: str | None = None

    @field_validator("own_lists", mode="before")
    @classmethod
    def _numbers_only(cls, stored: Any) -> Any:
        """The database keeps row ids; nobody needs them to decide."""
        return [
            {"table": entry["table"], "entries": len(entry["ids"])} if "ids" in entry else entry
            for entry in stored
        ]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def due_at(self) -> datetime:
        """Until when the person must have an answer: one calendar month."""
        return answer_by(self.created_at)
