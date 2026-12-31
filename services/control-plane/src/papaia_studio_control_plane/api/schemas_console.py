"""Request and response models of the console-facing routes added in ADR-0023.

Runner (launch descriptor, problem reports), catalog search and duplicate
detection, draft files and previews, publish preview, commit diffs, quotas,
compliance views and the qualification self view. Field names follow the
console's wire types (``apps/console/src/api/types.ts``) where the console
already had them, so the console can switch to generated types without
renaming; every response is a closed model so the OpenAPI document is the
contract (ADR-0015).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Final, Literal

from pydantic import Field, computed_field, model_validator

from papaia_studio_control_plane.answer_by import answer_by
from papaia_studio_control_plane.api.schemas import ApprovalOut, Input, Output

__all__ = [
    "CapabilityChangeOut",
    "CatalogFacetsOut",
    "CheckFindingOut",
    "CheckReportOut",
    "CommitDiffOut",
    "DataAccessItemOut",
    "DataSheetOut",
    "DiffHunkOut",
    "DiffLineOut",
    "DraftBundleOut",
    "DraftChangeIn",
    "DraftCommitIn",
    "DraftDetailOut",
    "DraftFileContentOut",
    "DraftFileOut",
    "DraftFilesOut",
    "FileDiffOut",
    "FramePolicyOut",
    "HomeScreenOut",
    "KillImpactAppOut",
    "KillImpactOut",
    "KillNoticeOut",
    "KillTargetIn",
    "KillTargetOut",
    "KillTargetsOut",
    "LaunchOut",
    "PersonRefOut",
    "PreviewOut",
    "ProblemReportIn",
    "ProblemReportOut",
    "ProblemReportReceiptOut",
    "PublishAuthorizationOut",
    "PublishPreviewOut",
    "ReviewDiffOut",
    "QualificationModuleOut",
    "QualificationSelfOut",
    "QuizAnswersIn",
    "QuizOptionOut",
    "QuizOut",
    "QuizQuestionOut",
    "QuizAnswerResultOut",
    "QuotaIn",
    "QuotaOut",
    "RestoreIn",
    "SaveFileIn",
    "SimilarAppOut",
    "SimilarAppsOut",
    "SubjectMatchOut",
    "SubjectRequestRejectIn",
    "SubjectRequestSummaryOut",
    "WorksCouncilItemOut",
]

DataClassName = Literal[
    "public",
    "internal",
    "partner_contact",
    "personal",
    "employee",
    "confidential",
    "special",
    "professional_secret",
]
Tier = Literal["G", "T", "H", "K"]


class PersonRefOut(Output):
    """A person as the API shows them: display name only, never the subject id."""

    display_name: str


# -- runner ---------------------------------------------------------------------------


class DataAccessItemOut(Output):
    """One line of the frame bar's data-access summary.

    ``label`` is a resource name only when the user may see the resource
    (spec 5.3: never reveal resource names the user cannot see).
    """

    kind: Literal["tool", "view", "llm", "store", "export", "egress", "media", "offline"]
    scope: str | None
    access: Literal["read", "write", "delete"] | None
    label: str | None
    data_class: DataClassName
    with_data: bool
    granted: bool
    #: ``granted``, ``granted_with_constraints`` or ``denied``.
    outcome: Literal["granted", "granted_with_constraints", "denied"]
    reason_code: str
    message_key: str
    #: Whose rights reach the source (S5): ``person`` (the signed-in person's
    #: own token or row-level context) or ``platform`` (the platform's own
    #: login, limited by groups, parameters and ``k_min``); ``None`` for
    #: scopes that reach no source (store, export, LLM, egress).
    identity: Literal["person", "platform"] | None = None


class KillNoticeOut(Output):
    """Kill-switch state for the user's view of an app."""

    level: Literal["tenant", "app", "release", "owner", "connector", "source", "view", "scope"]
    support_code: str | None
    since: datetime


class FramePolicyOut(Output):
    """How the shell must frame the app (spec section 3)."""

    sandbox: str
    allow: str
    referrer_policy: str
    csp_connect_src: str
    network: Literal["none"]


class LinkPolicyOut(Output):
    """Tenant policy for external links requested by the app (ADR-0010).

    Delivered with the launch so the shell bridge can decide ``ui.openLink``
    without another round trip; the shell still asks the user to confirm.
    """

    allow_hosts: list[str]
    allow_unlisted: bool


class HomeScreenOut(Output):
    """How the app looks on a home screen (ADR-0105)."""

    name: str
    icon: str
    color: str


class LaunchOut(Output):
    """Signed launch descriptor: everything the runner needs to start one release.

    ``signature`` is an HMAC over the other fields (ADR-0023); the gateway or
    the control plane can check that the shell did not alter release id,
    digest or granted scopes. The descriptor never grants anything by itself:
    the gateway re-evaluates every call.
    """

    app_id: uuid.UUID
    slug: str
    name: str
    owner: PersonRefOut | None
    team: str | None
    #: ``private``/``testgroup``: live, unreviewed, with that reach;
    #: ``post_review_pending``: live while its retrospective review is open;
    #: ``reviewed``: passed the review its tier requires; ``preview``: draft
    #: previews only, never a release (B-BADGE).
    status: Literal[
        "private",
        "testgroup",
        "post_review_pending",
        "reviewed",
        "self_approved",
        "no_approval_needed",
        "rejected",
        "preview",
    ]
    state: str
    release_id: uuid.UUID
    release_number: int
    digest: str
    entry: str
    bundle_path: str | None
    bundle_url: str | None
    frame_policy: FramePolicyOut
    granted_scopes: list[str]
    data_access: list[DataAccessItemOut]
    session_label_ceiling: DataClassName
    killed: KillNoticeOut | None
    criticality: Literal["low", "medium", "high"] | None
    frozen: bool
    llm_notice: bool
    link_policy: LinkPolicyOut
    #: Class of the ``media`` permission (S6): the shell's photo dialog names
    #: it, and every photo is labelled with it. ``None`` without photo capture.
    media_class: DataClassName | None = None
    #: Class of the ``media`` entry that lets the app take files (ADR-0117): the
    #: shell's file dialog names it. ``None`` without file capture.
    file_class: DataClassName | None = None
    #: Store tables whose inserts the shell may queue offline (C2,
    #: ``spec.offline.tables``); the gateway still decides every insert.
    offline_tables: list[str] = []
    #: Name, symbol and colour on a home screen (``spec.home_screen``, else the defaults).
    home_screen: HomeScreenOut
    issued_at: datetime
    expires_at: datetime
    signature: str


class ProblemReportIn(Input):
    """A problem report from the frame bar (no app data)."""

    category: Literal["wrong_data", "not_working", "suspicious", "access", "other"]
    message: Annotated[str, Field(min_length=3, max_length=4000)]
    inner_path: Annotated[str, Field(max_length=512)] | None = None


class ProblemReportReceiptOut(Output):
    """Receipt with a support code the user can quote."""

    id: uuid.UUID
    support_code: str


class ProblemReportOut(Output):
    """A problem report as owners and the helpdesk see it (reporter stays pseudonymous)."""

    id: uuid.UUID
    app_id: uuid.UUID
    release_id: uuid.UUID | None
    category: str
    message: str
    inner_path: str | None
    support_code: str
    status: Literal["open", "resolved"]
    created_at: datetime
    resolved_at: datetime | None


# -- catalog ---------------------------------------------------------------------------


class CatalogAppOut(Output):
    """A catalog card: what a person needs to decide whether to open an app.

    Only facts of the current release and the accountable person's display
    name; never the subject id, never resource names (spec section 5.3).
    """

    id: uuid.UUID
    slug: str
    name: str
    description: str
    purpose: str | None
    team: str
    department: str | None
    owner: PersonRefOut | None
    #: ``private``/``testgroup``: live, unreviewed, with that reach;
    #: ``post_review_pending``: live while its retrospective review is open;
    #: ``reviewed``: passed the review its tier requires; ``preview``: draft
    #: previews only, never a release (B-BADGE).
    status: Literal[
        "private",
        "testgroup",
        "post_review_pending",
        "reviewed",
        "self_approved",
        "no_approval_needed",
        "rejected",
        "preview",
    ]
    state: str
    tier: Tier
    data_class: DataClassName
    reach: str
    criticality: Literal["low", "medium", "high"] | None
    release_number: int
    updated_at: datetime
    #: ``display``: the app only shows data (ADR-0089); ``voice``: it takes spoken
    #: commands or dictation (ADR-0090). Of the current release, in this order.
    features: list[Literal["display", "voice"]]


class CatalogFacetsOut(Output):
    """Filter values over the apps visible to the caller."""

    departments: list[str]
    teams: list[str]
    data_sources: list[str]
    purposes: list[str]
    data_classes: list[DataClassName]
    tiers: list[Tier]


class CatalogSuggestionOut(Output):
    """A corrected search built from the words of the apps the caller can open."""

    suggestion: str | None


class SimilarAppOut(Output):
    """A visible app that looks like the one being planned (duplicate hint)."""

    id: uuid.UUID
    slug: str
    name: str
    description: str
    purpose: str | None
    team: str
    tier: str | None
    score: float
    matched_terms: list[str]
    #: ``display``: only shows data; ``voice``: can be operated by voice.
    features: list[Literal["display", "voice"]] = Field(default_factory=list)


class SimilarAppsOut(Output):
    """Visible apps with a similar purpose, best match first, plus registered legacy tools."""

    items: list[SimilarAppOut]
    legacy_tools: int


# -- drafts and builder -----------------------------------------------------------------


class DraftFileOut(Output):
    """A file of a draft."""

    path: str
    size: int
    sha256: str


class DraftDetailOut(Output):
    """A draft with its head commit and files (console builder and CLI, ADR-0013)."""

    id: str
    app_id: uuid.UUID
    app_name: str
    app_slug: str
    commit_id: str
    head_commit_id: str
    updated_at: datetime
    files: list[DraftFileOut]
    console_url: str | None


class DraftFilesOut(Output):
    """File list of a draft at its head."""

    commit_id: str
    files: list[DraftFileOut]


class DraftFileContentOut(Output):
    """One file of a draft; ``content`` is set for UTF-8 text files."""

    path: str
    sha256: str
    size: int
    content: str | None
    content_b64: str
    commit_id: str
    head_commit_id: str


class BundleFileOut(Output):
    """A file of a bundle."""

    path: str
    content_b64: str


class DraftBundleOut(Output):
    """All files of a draft at its head."""

    commit_id: str
    files: list[BundleFileOut]


class SaveFileIn(Input):
    """Save one file of a draft (optimistic concurrency on the head commit)."""

    content: Annotated[str, Field(max_length=5_000_000)] | None = None
    content_b64: Annotated[str, Field(max_length=7_000_000)] | None = None
    base_commit_id: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    note: Annotated[str, Field(min_length=1, max_length=2000)] = "Edit file"

    @model_validator(mode="after")
    def _one_content(self) -> SaveFileIn:
        if (self.content is None) == (self.content_b64 is None):
            raise ValueError("give exactly one of content and content_b64")
        return self


class DraftChangeIn(Input):
    """One change of a CLI or builder commit (ADR-0013)."""

    path: Annotated[str, Field(min_length=1, max_length=512)]
    op: Literal["put", "delete"]
    content_b64: str | None = None
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def _content(self) -> DraftChangeIn:
        if self.op == "put" and self.content_b64 is None:
            raise ValueError("put needs content_b64")
        if self.op == "delete" and self.content_b64 is not None:
            raise ValueError("delete takes no content")
        return self


class DraftCommitIn(Input):
    """A commit on a draft (``parent`` must be the head, else 409)."""

    parent: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    message: Annotated[str, Field(min_length=1, max_length=2000)]
    source: Literal["cli", "builder", "ui", "api"] = "api"
    changes: list[DraftChangeIn] = Field(min_length=1, max_length=500)


class RestoreIn(Input):
    """Restore an earlier commit as a new commit on a draft."""

    note: Annotated[str, Field(min_length=1, max_length=2000)]
    draft: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")] = "main"


class PreviewOut(Output):
    """A draft build for the builder preview (runs against demo data, ADR-0023)."""

    release_id: str
    digest: str
    bundle_path: str
    bundle_url: str | None
    commit_id: str
    expires_at: datetime


class CheckFindingOut(Output):
    """One check finding."""

    severity: Literal["info", "warn", "block"]
    code: str
    file: str | None
    line: int | None
    message_key: str
    detail: str | None


class CheckReportOut(Output):
    """Check report without the SBOM."""

    blocked: bool
    counts: dict[str, int]
    findings: list[CheckFindingOut]


class CapabilityChangeOut(Output):
    """One capability change (``papaia_studio_core.diff.Change``)."""

    kind: str
    op: Literal["added", "removed", "changed"]
    subject: str
    tier: Tier
    before: str | None
    after: str | None


class FileChangeOut(Output):
    """A file that differs between two versions."""

    path: str
    op: Literal["added", "removed", "changed"]


class ReleaseCompareOut(Output):
    """What changes from one version to another (spec S-12 no. 3)."""

    from_release_id: uuid.UUID
    from_number: int
    to_release_id: uuid.UUID
    to_number: int
    #: Capability changes: functions, views, tables, table rights, reach.
    changes: list[CapabilityChangeOut]
    files: list[FileChangeOut]


class ReviewModelOut(Output):
    """A model a reviewed release uses, with where it runs (usability review).

    ``locations`` and ``hosts`` follow the backends in preference order: the
    first one serves, the others stand in. ``None``/empty when the alias is
    not in the catalog.
    """

    alias: str
    #: The release sends data to it (``llm:<alias>:data``), not only text without data.
    with_data: bool
    locations: list[Literal["local", "eu", "third_country"]] = Field(default_factory=list)
    hosts: list[str] = Field(default_factory=list)
    max_class: str | None = None


class ReviewGrantOut(Output):
    """Who may do what with the rows of one app table."""

    who: Literal["owner", "group", "audience"]
    group: str | None = None
    #: Display name of the group as the builder stored it; never used for decisions.
    label: str | None = None
    operations: list[str]
    rows: str
    assign: bool = False


class NotPersonalOut(Output):
    """The author's declaration that a column or table holds no personal data (ADR-0061)."""

    column: str | None = Field(description="The column; empty for the whole table.")
    reason: str


class ReviewTableOut(Output):
    """One app table of a reviewed release in words: class, personal columns, rights."""

    name: str
    data_class: DataClassName
    columns: int
    personal_columns: list[str]
    grants: list[ReviewGrantOut]
    not_personal: list[NotPersonalOut] = Field(
        default_factory=list,
        description="Columns and the table the author declared not personal, with the reason.",
    )


class ReviewDataSheetOut(Output):
    """The data sheet of a reviewed release: its tables and how long rows are kept."""

    retention_days: int | None
    tables: list[ReviewTableOut]


class ReviewDiffOut(Output):
    """What a reviewer needs to decide: typed changes and findings of the release."""

    review_id: uuid.UUID
    release_id: uuid.UUID
    previous_release_id: uuid.UUID | None
    tier: str
    risk: dict[str, object]
    changes: list[CapabilityChangeOut]
    blocked: bool
    counts: dict[str, int]
    findings: list[CheckFindingOut]
    approved_scopes: list[str]
    company_memory_models: list[str] = Field(
        description="Model aliases that get what the company keeps (ADR-0102).",
    )
    models: list[ReviewModelOut] = Field(default_factory=list)
    data_sheet: ReviewDataSheetOut | None = None


class DataSheetOut(Output):
    """What a release does with which data, for whom."""

    purpose: str | None
    retention_days: int | None
    data_classes: list[DataClassName]
    personal_data: bool
    reach: str
    audience_size: int
    llm_with_data: bool
    export_formats: list[str]
    egress_targets: list[str]
    sources: list[str]


class PublishAuthorizationOut(Output):
    """Whether the caller's qualification allows the request (spec principle 6)."""

    allowed: bool
    reason_code: str
    message_key: str
    required_level: str | None


class PublishOwnersOut(Output):
    """The owner rule of spec 6.4, checked up front (ADR-0060)."""

    required: bool = Field(description="The draft is shared, so it needs owners.")
    accountable_missing: bool
    deputy_missing: bool
    deputy: str | None = Field(description="Display name of the current deputy.")
    emergency_contact_missing: bool
    may_choose_deputy: bool = Field(description="The caller is the accountable person.")


class TeamChangeOut(Output):
    """The team in the draft's manifest differs from the app's current team."""

    before: str
    after: str


class PublishPreviewOut(Output):
    """What requesting a release of the draft head would do (nothing is written)."""

    commit_id: str
    #: Who approves this version and when; ``None`` while the draft is not valid.
    approval: ApprovalOut | None = None
    capability_diff: list[CapabilityChangeOut]
    tier: Tier
    approvers: list[str]
    sla_working_days: int
    review_required: bool
    outcome: Literal["review", "post_review", "auto_promote", "blocked"]
    data_sheet: DataSheetOut
    check_report: CheckReportOut
    purpose_required: bool
    retention_required: bool
    forbidden_purpose: bool
    works_council: str
    authorization: PublishAuthorizationOut
    triggers: list[str]
    owners: PublishOwnersOut
    team_change: TeamChangeOut | None = Field(
        default=None, description="The draft moves the app to another team."
    )


class DiffLineOut(Output):
    """One line of a hunk."""

    op: Literal[" ", "+", "-"]
    text: str


class DiffHunkOut(Output):
    """A hunk of a unified diff."""

    header: str
    lines: list[DiffLineOut]


class FileDiffOut(Output):
    """Diff of one file."""

    path: str
    status: Literal["added", "removed", "modified"]
    binary: bool
    hunks: list[DiffHunkOut]


class CommitDiffOut(Output):
    """Changes a commit made against its parent."""

    commit_id: str
    base_commit_id: str | None
    files: list[FileDiffOut]


class ReviewCodeDiffOut(Output):
    """Every file that differs from the last version a reviewer approved."""

    release_number: int
    #: ``None``: no version was approved in a review yet, so every file is new.
    base_release_number: int | None
    files: list[FileDiffOut]


class ReviewPreviewOut(Output):
    """What the review page can show of the version before the decision (usability review).

    ``blocks``: the version is a block app; ``screens`` is its ``app.screens.json``,
    which the console renders with its own block runtime on generated sample data
    (no gateway call, no real data). ``code``: the version runs its own code, which
    is not executed outside the sandbox before approval; the page shows the code.
    """

    kind: Literal["blocks", "code"]
    screens: dict[str, Any] | None = None


# -- kill switches -----------------------------------------------------------------------


class KillTargetIn(Input):
    """Target of a kill switch (impact preview)."""

    level: Literal["tenant", "app", "release", "owner", "connector", "source", "view", "scope"]
    target: Annotated[str, Field(min_length=1, max_length=300, pattern=r"^\S+$")]


class KillTargetOut(Output):
    """Something a kill switch can stop, by name."""

    #: What goes into ``target`` of the switch.
    id: str
    name: str
    #: Short name of the app (app and release levels).
    slug: str | None
    release_number: int | None


class KillTargetsOut(Output):
    """Matches of a search for a target."""

    items: list[KillTargetOut]
    #: More targets match than the answer holds.
    more: bool


class KillImpactAppOut(Output):
    """An app a kill switch would stop."""

    id: uuid.UUID
    name: str
    slug: str
    criticality: str | None
    tier: str | None
    #: Users in the last 30 days, ``None`` below the k-anonymity threshold.
    active_users: int | None
    emergency_contact: str | None


class KillImpactOut(Output):
    """Impact preview before triggering."""

    apps: list[KillImpactAppOut]
    total_apps: int
    high_criticality: int
    users: int | None


# -- quotas --------------------------------------------------------------------------------


class QuotaOut(Output):
    """A budget and its use: LLM tokens per month, or what an app keeps (ADR-0118)."""

    id: str
    scope: Literal["app", "team", "default_app", "default_team"]
    target: str
    kind: Literal["llm_tokens", "store_rows", "file_bytes"]
    #: The limit set here; ``None``: none of its own (the default applies, or none).
    limit: int | None
    #: The limit that applies, also when it comes from the default.
    effective_limit: int | None = None
    used: int
    period: Literal["month", "total"]
    enforced_by: Literal["gateway"]


class QuotaIn(Input):
    """New limit (``null`` removes the budget)."""

    limit: Annotated[int, Field(ge=0, le=10**12)] | None


# -- compliance ------------------------------------------------------------------------------


class WorksCouncilItemOut(Output):
    """An app release that involves the works council (no individual performance data)."""

    id: uuid.UUID
    app: dict[str, str]
    release_number: int
    category: Literal["allowed", "case_by_case", "forbidden"]
    state: Literal["information", "pending", "approved", "objected", "blocked"]
    objection_deadline: datetime | None
    data_classes: list[DataClassName]
    purpose: str | None
    reach: str
    #: Users in the last 30 days, ``None`` below k (never per person).
    active_users: int | None
    created_at: datetime


class SubjectMatchOut(Output):
    """Rows found for a data subject in one app table."""

    app_id: uuid.UUID
    app: str
    table: str
    rows: int
    data_class: DataClassName | None
    #: Rows the person created without being named in them: part of a copy, not of an erasure.
    written: bool = False


#: Status of a correction request -> its state in the list. No other kind uses them.
_CORRECTION_STATES: Final = {
    "rectification_open": "open",
    "rectified": "completed",
    "rectification_rejected": "rejected",
}


class SubjectRequestSummaryOut(Output):
    """A data subject request in the coordinators' list (no identifiers)."""

    id: uuid.UUID
    reference: str
    kind: Literal["access", "erasure", "rectification"]
    status: str
    #: ``open``: a correction that a privacy coordinator still has to close.
    state: Literal[
        "awaiting_second_person", "approved", "completed", "rejected", "searching", "open"
    ]
    created_at: datetime
    completed_at: datetime | None
    is_own: bool
    matches: list[SubjectMatchOut]

    @model_validator(mode="before")
    @classmethod
    def _a_correction_is_never_shown_as_another_kind(cls, data: Any) -> Any:
        """The status alone says that a request is a correction, and its state."""
        if not isinstance(data, dict):
            return data
        state = _CORRECTION_STATES.get(str(data.get("status")))
        return data if state is None else {**data, "kind": "rectification", "state": state}

    @computed_field  # type: ignore[prop-decorator]
    @property
    def due_at(self) -> datetime:
        """Until when the person must have an answer: one calendar month."""
        return answer_by(self.created_at)


class SubjectRequestRejectIn(Input):
    """Reject a request (another person while the platform four-eyes setting is on)."""

    reason: Annotated[str, Field(min_length=3, max_length=2000)] | None = None


# -- qualification ---------------------------------------------------------------------------


class QualificationModuleOut(Output):
    """A learning or quiz module."""

    id: str
    title: str
    level: int
    duration_minutes: int
    completed_at: datetime | None
    has_quiz: bool
    version: str


class QualificationSelfOut(Output):
    """The caller's qualification and the modules on offer."""

    level: int
    level_name: str
    maintenance_level: str
    state: str
    achieved_at: datetime | None
    valid_until: datetime | None
    grace_until: datetime | None
    reminder_days: int | None
    source: str | None
    modules: list[QualificationModuleOut]


class QuizOptionOut(Output):
    """An answer option (never marked correct)."""

    id: str
    text: str


class QuizQuestionOut(Output):
    """A question without its answer key."""

    id: str
    text: str
    options: list[QuizOptionOut]
    multiple: bool


class QuizOut(Output):
    """A quiz module in one locale (no answer key)."""

    id: str
    version: str
    level: str
    title: str
    questions: list[QuizQuestionOut]


class QuizAnswersIn(Input):
    """Answers per question id; ``version`` defaults to the module's current version."""

    answers: dict[
        Annotated[str, Field(max_length=64)],
        list[Annotated[str, Field(max_length=64)]],
    ] = Field(max_length=200)
    version: Annotated[str, Field(max_length=64)] | None = None


class QuizAnswerResultOut(Output):
    """Pass/fail and the resulting level; scores are never stored (spec 6.1)."""

    passed: bool
    level: int
    level_name: str
    state: str
