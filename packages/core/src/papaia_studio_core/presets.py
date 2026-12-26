"""Governance presets.

A preset bundles every tunable governance parameter for one kind of
organisation (spec sections 5.3, 6 and 7): which data classes the UI shows,
where LLM requests with data of each class may be processed, what may be
exported, review matrix overrides, sampling, reach thresholds, qualification
validity, post-review allowance, works council categories and ``k_min``.

Presets are config-as-code (YAML). The model enforces *floors* that no preset
may undercut, because they are fixed by the specification or by law:

* ``k_min`` and ``testgroup_max`` cannot exceed the spec limits in the unsafe
  direction (``k_min >= 5``; ``testgroup_max <= reach_review_threshold``);
* routing and export rules are monotonic: a more sensitive class never gets
  more locations or a more permissive export rule than a less sensitive one;
* ``special`` and ``professional_secret`` never leave for third countries;
* the critical tier (K) can never be post-reviewed and always needs the data
  owner and the data protection officer;
* the purposes that the spec names as forbidden (ranking or scoring
  employees, LLM evaluation of employees) are always forbidden.

Release 0.2 (ADR-0037) adds the size profiles ``small``, ``professional``,
``midsize``/``codetermined`` and ``large`` as shipped presets and the fields
that let a profile fit an organisation without lowering a floor. The new
floors are part of :meth:`Preset._floors`:

* at least one platform administrator and one person who can pull a kill
  switch (``role_minimums``);
* recertification of critical apps when critical apps are allowed at all;
* service views never above ``confidential``, offline queues never above
  ``internal``, external mail never above ``partner_contact``;
* kiosk idle timeouts between 30 and 600 seconds;
* an objection period of at least seven days whenever a works council is
  involved;
* the access simulator and the kill switches can never be hidden (they are
  not in :data:`AdminArea`).

Floor violations carry the error type ``preset_floor`` and the field name,
so :func:`validate_preset_document` can report them as ``preset.floor.<field>``
for the policy editor (C6).
"""

from __future__ import annotations

import functools
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from importlib import resources
from typing import Annotated, Any, Final, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from papaia_studio_core._yaml import YamlDocumentError, load_yaml_document
from papaia_studio_core.catalog import LlmLocation
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import LABEL_PATTERN
from papaia_studio_core.qualification import (
    DEFAULT_GRACE_DAYS,
    AuthorContext,
    QualificationLevel,
)
from papaia_studio_core.risk import (
    DEFAULT_REVIEW_MATRIX,
    ApproverRole,
    ReviewRequirement,
    RiskTier,
)

__all__ = [
    "BUILTIN_PRESETS",
    "DEFAULT_PRESET",
    "FLOOR_FIELDS",
    "MANDATORY_FORBIDDEN_PURPOSES",
    "PROFILE_PRESETS",
    "SPEC_K_MIN",
    "AdminArea",
    "ExportRule",
    "MinimumRole",
    "NotifyRole",
    "PostReview",
    "Preset",
    "PresetError",
    "PresetFieldMeta",
    "PresetIssue",
    "QualificationPolicy",
    "ReviewFallback",
    "ReviewOverride",
    "SizeProfile",
    "TeamFields",
    "WorksCouncilPolicy",
    "field_metadata",
    "list_builtin_presets",
    "load_preset",
    "parse_preset",
    "preset_for_profile",
    "validate_preset_document",
]

BUILTIN_PRESETS: tuple[str, ...] = (
    "small",
    "professional",
    "midsize",
    "codetermined",
    "large",
    "strict",
    "public_sector",
    "association",
)

#: Organisation size profiles (M9). The comments name the person ranges the
#: console shows on the profile cards.
SizeProfile = Literal["small", "professional", "midsize", "large"]
#: Administration areas a profile may hide from the navigation. Hiding is a
#: display choice only: the server enforces everything regardless. The access
#: simulator and the kill switches are deliberately not in this list, so no
#: preset can hide them.
AdminArea = Literal["data-flows", "quotas", "security-events", "llm-models", "policies"]
#: Roles with a minimum number of holders (shown as "required roles").
MinimumRole = Literal["platform_admin", "killswitch", "team_reviewer", "data_owner", "dpo"]
#: Roles that may be notified when a review is overdue.
NotifyRole = Literal[
    "platform_admin", "killswitch", "team_reviewer", "data_owner", "dpo", "iso", "works_council"
]
#: What a team must fill in before sharing (``full`` = every governance field).
TeamFields = Literal["purpose_owner", "purpose_owner_deputy_k", "full"]

#: Built-in preset of each size profile without and with a works council.
PROFILE_PRESETS: Final[Mapping[SizeProfile, tuple[str, str]]] = {
    "small": ("small", "small"),
    "professional": ("professional", "professional"),
    "midsize": ("midsize", "codetermined"),
    "large": ("large", "large"),
}

#: Fields guarded by a floor; each has a message ``preset.floor.<field>``.
FLOOR_FIELDS: Final = (
    "llm_routing",
    "export_rules",
    "testgroup_max",
    "review_matrix",
    "post_review",
    "works_council.forbidden",
    "works_council.objection_period_days",
    "k_min",
    "employee_data_views_only",
    "role_minimums",
    "recertification_months",
    "ui_hidden_areas",
    "service_view_max_class",
    "offline_max_class",
    "kiosk_max_idle_seconds",
    "mail_external_max_class",
    "egress_max_class",
    "assistant_max_class",
)

#: Fields whose plain schema constraints *are* the floor (``ge``/``le`` or a
#: closed literal); their schema errors are reported as floor violations.
_CONSTRAINT_FLOORS: Final = frozenset(
    {"k_min", "kiosk_max_idle_seconds", "ui_hidden_areas", "employee_data_views_only"}
)

SERVICE_VIEW_CEILING: Final = DataClass.CONFIDENTIAL
OFFLINE_CEILING: Final = DataClass.INTERNAL
#: Assistants answer in chat tools and mail, often third-party infrastructure:
#: never more than personal data, and only in a direct conversation (ADR-0072).
ASSISTANT_CEILING: Final = DataClass.PERSONAL
MAIL_EXTERNAL_CEILING: Final = DataClass.PARTNER_CONTACT
#: Workflow and webhook sinks (``egress_max_class``) never carry Art. 9 or
#: section 203 data, like mail (RT-10, third review round).
EGRESS_CEILING: Final = DataClass.CONFIDENTIAL
KIOSK_IDLE_MIN: Final = 30
KIOSK_IDLE_MAX: Final = 600
WORKS_COUNCIL_MIN_PERIOD: Final = 7


def _floor(field: str, message: str) -> PydanticCustomError:
    """A floor violation that names the guarded field (for ``preset.floor.<field>``)."""
    return PydanticCustomError("preset_floor", message, {"field": field})


DEFAULT_PRESET = "midsize"
PRESET_DIRECTORY = "presets"
SPEC_K_MIN = 5
#: Purposes no preset may allow: ranking/scoring employees and LLM evaluation
#: of employees (spec section 6.2), plus the practices prohibited or listed
#: as high-risk for employment by Regulation (EU) 2024/1689 (Art. 5(1)(f)
#: emotion inference at the workplace, Annex III point 4(a) recruitment
#: screening).
MANDATORY_FORBIDDEN_PURPOSES = frozenset(
    {
        "employee_ranking",
        "employee_scoring",
        "llm_employee_evaluation",
        "emotion_inference",
        "recruitment_screening",
    }
)

Purpose = Annotated[str, Field(pattern=LABEL_PATTERN)]


class PresetError(ValueError):
    """Raised when a preset cannot be parsed or violates a floor.

    ``issues`` lists the problems in the form the policy editor shows them.
    """

    def __init__(self, message: str, issues: tuple[PresetIssue, ...] = ()) -> None:
        super().__init__(message)
        self.issues = issues


@dataclass(frozen=True, slots=True)
class PresetIssue:
    """One problem of a preset document: ``preset.floor.<field>`` or ``preset.invalid``."""

    field: str
    code: str

    @property
    def message_key(self) -> str:
        """Key of the plain-language message (same as the code)."""
        return self.code


class ExportRule(StrEnum):
    """Export rule for one data class. Ordered allow > aggregate_only > deny."""

    ALLOW = "allow"
    AGGREGATE_ONLY = "aggregate_only"
    DENY = "deny"

    @property
    def permissiveness(self) -> int:
        """2 = allow, 1 = aggregate only, 0 = deny."""
        return {ExportRule.ALLOW: 2, ExportRule.AGGREGATE_ONLY: 1, ExportRule.DENY: 0}[self]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReviewOverride(_Model):
    """Replacement review requirement for one tier."""

    approver_roles: tuple[ApproverRole, ...]
    sla_working_days: Annotated[StrictInt, Field(ge=0, le=60)]


QualificationName = Literal["Q1", "Q2", "Q3", "Q4"]


def _default_validity() -> dict[QualificationName, int | None]:
    """Spec defaults: Q1 unlimited, Q2 24 months, Q3 12-24 (24), Q4 12 months."""
    return {"Q1": None, "Q2": 24, "Q3": 24, "Q4": 12}


class QualificationPolicy(_Model):
    """Qualification parameters (spec section 6.1)."""

    q1_automatic: StrictBool = True
    validity_months: dict[
        Literal["Q1", "Q2", "Q3", "Q4"], Annotated[StrictInt, Field(ge=1, le=60)] | None
    ] = Field(default_factory=_default_validity)
    grace_days: Annotated[StrictInt, Field(ge=0, le=180)] = DEFAULT_GRACE_DAYS
    reminder_days: tuple[Annotated[StrictInt, Field(ge=1, le=365)], ...] = (30, 7)
    #: Q2 through a short module about sharing only (profile ``small``): the
    #: level and its rights stay the same; only the evidence is lighter.
    short_share_module: StrictBool = False

    def validity_for(self, level: QualificationLevel) -> int | None:
        """Validity in months for evidence of ``level`` (``None`` = unlimited)."""
        if level is QualificationLevel.Q0:
            return None
        return self.validity_months.get(level.name)  # type: ignore[call-overload,no-any-return]


class PostReview(_Model):
    """Release first, review within ``days`` (preset ``small``)."""

    enabled: StrictBool = False
    days: Annotated[StrictInt, Field(ge=0, le=90)] = 0
    tiers: tuple[RiskTier, ...] = ()
    #: What happens when the review is overdue: notify, or turn the release
    #: back to private for everyone but its owners (``small``, ``professional``).
    on_overdue: Literal["notify", "revert_private"] = "notify"

    @model_validator(mode="after")
    def _never_critical(self) -> PostReview:
        if RiskTier.K in self.tiers:
            raise _floor("post_review", "post-review is never allowed for tier K")
        if RiskTier.G in self.tiers:
            raise ValueError("tier G needs no review; do not list it")
        if self.enabled and self.days < 1:
            raise ValueError("enabled post-review needs days >= 1")
        return self


class ReviewFallback(_Model):
    """Who is notified, and which deputies may act, when a review stalls (S2).

    The fallback never changes the *required* approver roles: it widens who is
    told and which named deputies may decide, nothing else.
    """

    after_working_days: Annotated[StrictInt, Field(ge=1, le=20)] = 3
    notify_roles: tuple[NotifyRole, ...] = Field(default=("platform_admin",), min_length=1)


class WorksCouncilPolicy(_Model):
    """Purpose categories for apps processing employee data.

    ``enabled = false`` (organisations without a works council) means no
    information feed and no holds; forbidden purposes stay blocked anyway.
    """

    enabled: StrictBool = True
    feed_mode: Literal["hold_until_deadline", "live_during_period"] = "hold_until_deadline"
    objection_period_days: Annotated[StrictInt, Field(ge=0, le=90)] = 14
    allowed: tuple[Purpose, ...] = ()
    case_by_case: tuple[Purpose, ...] = ()
    forbidden: tuple[Purpose, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> WorksCouncilPolicy:
        groups = [set(self.allowed), set(self.case_by_case), set(self.forbidden)]
        if (groups[0] & groups[1]) or (groups[0] & groups[2]) or (groups[1] & groups[2]):
            raise ValueError("a purpose may appear in only one category")
        missing = MANDATORY_FORBIDDEN_PURPOSES - groups[2]
        if missing:
            raise _floor(
                "works_council.forbidden",
                "forbidden purposes must include: " + ", ".join(sorted(missing)),
            )
        if self.enabled and self.objection_period_days < WORKS_COUNCIL_MIN_PERIOD:
            raise _floor(
                "works_council.objection_period_days",
                "the objection period must be at least 7 days when a works council is involved",
            )
        return self

    def category_of(self, purpose: str | None) -> Literal["allowed", "case_by_case", "forbidden"]:
        """Category of a purpose; unknown or missing purposes are case by case."""
        if purpose in self.forbidden:
            return "forbidden"
        if purpose in self.allowed:
            return "allowed"
        return "case_by_case"


def _default_role_minimums() -> dict[MinimumRole, int]:
    """Two administrators and two kill-switch holders: nobody is a single point."""
    return {"platform_admin": 2, "killswitch": 2}


def _default_recertification() -> dict[RiskTier, int | None]:
    """Spec defaults: yearly for G and T, every six months for H and K."""
    return {RiskTier.G: 12, RiskTier.T: 12, RiskTier.H: 6, RiskTier.K: 6}


class Preset(_Model):
    """A validated governance preset."""

    name: Annotated[str, Field(pattern=LABEL_PATTERN)]
    description: Annotated[str, Field(min_length=1, max_length=1000)]
    visible_classes: tuple[DataClass, ...] = Field(min_length=1)
    llm_routing: dict[DataClass, tuple[LlmLocation, ...]]
    export_rules: dict[DataClass, ExportRule]
    egress_max_class: DataClass = DataClass.PERSONAL
    review_matrix: dict[RiskTier, ReviewOverride] = Field(default_factory=dict)
    review_sample_rate: Annotated[float, Field(ge=0.0, le=1.0)] = 0.1
    report_relevant_sample_rate: Annotated[float, Field(ge=1.0, le=1.0)] = 1.0
    testgroup_max: Annotated[StrictInt, Field(ge=1, le=25)] = 5
    reach_review_threshold: Annotated[StrictInt, Field(ge=1, le=10_000)] = 25
    qualification: QualificationPolicy = Field(default_factory=QualificationPolicy)
    post_review: PostReview = Field(default_factory=PostReview)
    works_council: WorksCouncilPolicy
    k_min: Annotated[StrictInt, Field(ge=SPEC_K_MIN, le=1000)] = SPEC_K_MIN
    #: WC-03 (MUST): employee data reaches apps only through aggregating
    #: views. Fixed to ``true``; the field exists so presets state it explicitly.
    employee_data_views_only: Literal[True] = True

    # -- release 0.2 (contract section 2.2) -----------------------------------
    size_profile: SizeProfile | None = None
    ui_hidden_areas: tuple[AdminArea, ...] = ()
    role_minimums: dict[MinimumRole, Annotated[StrictInt, Field(ge=0, le=50)]] = Field(
        default_factory=_default_role_minimums
    )
    #: Highest tier an app may reach; above it the check ``risk.tier_blocked``
    #: blocks (lowering it only blocks more, so it has no floor).
    max_tier: RiskTier = RiskTier.K
    recertification_months: dict[RiskTier, Annotated[StrictInt, Field(ge=1, le=60)] | None] = Field(
        default_factory=_default_recertification
    )
    required_fields_from_team: TeamFields = "full"
    review_fallback: ReviewFallback = Field(default_factory=ReviewFallback)
    service_view_max_class: DataClass = DataClass.CONFIDENTIAL
    offline_max_class: DataClass = DataClass.INTERNAL
    kiosk_max_idle_seconds: Annotated[StrictInt, Field(ge=KIOSK_IDLE_MIN, le=KIOSK_IDLE_MAX)] = 300
    builder_clients_enabled: StrictBool = True
    mail_external_max_class: DataClass = DataClass.INTERNAL
    #: Most sensitive class an app query may return to an assistant (ADR-0072).
    assistant_max_class: DataClass = DataClass.INTERNAL

    @field_validator("ui_hidden_areas")
    @classmethod
    def _unique_areas(cls, value: tuple[AdminArea, ...]) -> tuple[AdminArea, ...]:
        if len(set(value)) != len(value):
            raise ValueError("ui_hidden_areas must not repeat an area")
        return value

    @model_validator(mode="after")
    def _floors(self) -> Preset:
        all_classes = set(DataClass)
        if set(self.llm_routing) != all_classes:
            raise _floor("llm_routing", "llm_routing must define every data class")
        if set(self.export_rules) != all_classes:
            raise _floor("export_rules", "export_rules must define every data class")
        ordered = DataClass.ordered()
        for lower, higher in zip(ordered, ordered[1:], strict=False):
            if not set(self.llm_routing[higher]) <= set(self.llm_routing[lower]):
                raise _floor(
                    "llm_routing",
                    f"llm_routing must not allow more locations for {higher} than for {lower}",
                )
            if self.export_rules[higher].permissiveness > self.export_rules[lower].permissiveness:
                raise _floor(
                    "export_rules", f"export_rules for {higher} must not be laxer than for {lower}"
                )
        self._check_llm_floors()
        if self.testgroup_max > self.reach_review_threshold:
            raise _floor("testgroup_max", "testgroup_max must not exceed reach_review_threshold")
        critical = self.review_matrix.get(RiskTier.K)
        if critical is not None:
            needed = {ApproverRole.DATA_OWNER, ApproverRole.DPO}
            if not needed <= set(critical.approver_roles):
                raise _floor("review_matrix", "tier K must require data_owner and dpo")
        if RiskTier.G in self.review_matrix and self.review_matrix[RiskTier.G].approver_roles:
            raise _floor("review_matrix", "tier G is never reviewed")
        self._check_release_02_floors()
        return self

    def _check_release_02_floors(self) -> None:
        """Floors of release 0.2 (ADR-0037): profiles adapt effort, never protection."""
        for role in ("platform_admin", "killswitch"):
            if self.role_minimums.get(role, 0) < 1:
                raise _floor(
                    "role_minimums",
                    "role_minimums must require at least one platform_admin and one killswitch",
                )
        if set(self.recertification_months) != set(RiskTier):
            raise _floor("recertification_months", "recertification_months must define every tier")
        if self.max_tier is RiskTier.K and self.recertification_months[RiskTier.K] is None:
            raise _floor(
                "recertification_months",
                "critical apps must be recertified when tier K is allowed",
            )
        if self.service_view_max_class > SERVICE_VIEW_CEILING:
            raise _floor(
                "service_view_max_class", "service views may carry at most confidential data"
            )
        if self.offline_max_class > OFFLINE_CEILING:
            raise _floor("offline_max_class", "offline queues may hold at most internal data")
        if self.assistant_max_class > ASSISTANT_CEILING:
            raise _floor("assistant_max_class", "assistants may receive at most personal data")
        if self.mail_external_max_class > MAIL_EXTERNAL_CEILING:
            raise _floor(
                "mail_external_max_class",
                "external mail recipients may receive at most partner_contact data",
            )
        if self.egress_max_class > EGRESS_CEILING:
            raise _floor(
                "egress_max_class", "workflow and webhook targets may receive at most confidential"
            )

    def _check_llm_floors(self) -> None:
        """EGR-02 (MUST): data-class floors for LLM routing.

        Personal data never leaves the EU/EEA for LLM processing (partner
        contacts are personal data too), and Art. 9 / section 203 data never
        leaves the organisation's own backends.
        """
        for cls in DataClass.ordered():
            if (
                cls >= DataClass.PARTNER_CONTACT
                and LlmLocation.THIRD_COUNTRY in (self.llm_routing[cls])
            ):
                raise _floor("llm_routing", f"{cls} data must never be routed to third countries")
        for cls in (DataClass.SPECIAL, DataClass.PROFESSIONAL_SECRET):
            if set(self.llm_routing[cls]) - {LlmLocation.LOCAL}:
                raise _floor("llm_routing", f"{cls} data may only be routed to local backends")

    # -- derived helpers -----------------------------------------------------
    def review_requirement(self, tier: RiskTier) -> ReviewRequirement:
        """Effective review requirement (preset override or spec default).

        An override without approvers would open reviews nobody can decide, so
        the approvers of the specification apply; it never means "no review".
        """
        override = self.review_matrix.get(tier)
        if override is None:
            return DEFAULT_REVIEW_MATRIX[tier]
        if not override.approver_roles:
            return ReviewRequirement(
                DEFAULT_REVIEW_MATRIX[tier].approver_roles, override.sla_working_days
            )
        return ReviewRequirement(override.approver_roles, override.sla_working_days)

    def tier_blocked(self, tier: RiskTier) -> bool:
        """Whether apps of ``tier`` are blocked by ``max_tier`` (``risk.tier_blocked``)."""
        return tier > self.max_tier

    @property
    def works_council_enabled(self) -> bool:
        """Whether a works council takes part (feed, holds, approvals)."""
        return self.works_council.enabled

    def post_review_allowed(self, tier: RiskTier) -> bool:
        """Whether a release of ``tier`` may go live before its review."""
        return self.post_review.enabled and tier in self.post_review.tiers

    def allowed_llm_locations(self, data_class: DataClass) -> frozenset[LlmLocation]:
        """Locations where data of ``data_class`` may be processed."""
        return frozenset(self.llm_routing.get(data_class, ()))

    def export_rule(self, data_class: DataClass) -> ExportRule:
        """Export rule for ``data_class`` (deny when undefined)."""
        return self.export_rules.get(data_class, ExportRule.DENY)

    def sample_rate(self, *, report_relevant: bool) -> float:
        """Sampling rate for auto-promoted releases (spec section 6.3)."""
        return self.report_relevant_sample_rate if report_relevant else self.review_sample_rate

    @property
    def baseline_level(self) -> QualificationLevel:
        """Level every employee holds without evidence."""
        return QualificationLevel.Q1 if self.qualification.q1_automatic else QualificationLevel.Q0

    def author_context(self, now: datetime) -> AuthorContext:
        """Author-action context derived from this preset."""
        return AuthorContext(
            now=now, baseline=self.baseline_level, grace_days=self.qualification.grace_days
        )


def _issues(exc: ValidationError) -> tuple[PresetIssue, ...]:
    issues: list[PresetIssue] = []
    for error in exc.errors(include_url=False, include_input=False):
        loc = ".".join(str(part) for part in error["loc"])
        ctx = error.get("ctx") or {}
        if error["type"] == "preset_floor":
            field = str(ctx.get("field") or loc or "<root>")
            issues.append(PresetIssue(field, f"preset.floor.{field}"))
            continue
        top = str(error["loc"][0]) if error["loc"] else ""
        if top in _CONSTRAINT_FLOORS:
            issues.append(PresetIssue(top, f"preset.floor.{top}"))
        else:
            issues.append(PresetIssue(loc or "<root>", "preset.invalid"))
    return tuple(issues)


def validate_preset_document(data: Any) -> tuple[Preset | None, tuple[PresetIssue, ...]]:
    """Validate a parsed preset document for the policy editor (C6).

    Returns the preset (or ``None``) and the issues, floors first as
    ``preset.floor.<field>``; never raises for content problems.
    """
    if not isinstance(data, dict):
        return None, (PresetIssue("<root>", "preset.invalid"),)
    try:
        return Preset.model_validate(data), ()
    except ValidationError as exc:
        return None, _issues(exc)


def parse_preset(yaml_text: str) -> Preset:
    """Parse and validate a preset from YAML text (custom presets)."""
    try:
        data, _ = load_yaml_document(yaml_text)
    except YamlDocumentError as exc:
        raise PresetError(str(exc), (PresetIssue("<root>", "preset.invalid"),)) from exc
    if not isinstance(data, dict):
        raise PresetError("preset must be a mapping", (PresetIssue("<root>", "preset.invalid"),))
    try:
        return Preset.model_validate(data)
    except ValidationError as exc:
        raise PresetError(str(exc), _issues(exc)) from exc


def preset_for_profile(profile: SizeProfile, works_council_present: bool) -> str:
    """Built-in preset name for a size profile (M9).

    Only the mid-sized profile has a separate preset for organisations with a
    works council; ``small`` and ``professional`` ship without works council
    features, ``large`` always with them.
    """
    try:
        without, with_council = PROFILE_PRESETS[profile]
    except KeyError as exc:
        raise PresetError(f"unknown size profile {profile!r}") from exc
    return with_council if works_council_present else without


@functools.cache
def load_preset(name: str = DEFAULT_PRESET) -> Preset:
    """Load a built-in preset by name (cached; presets are immutable)."""
    if name not in BUILTIN_PRESETS:
        raise PresetError(f"unknown built-in preset {name!r}")
    # The YAML files live in ``papaia_studio_core/presets/`` next to this module. The
    # directory has no ``__init__.py``, so it never shadows this module.
    text = (
        resources.files("papaia_studio_core")
        .joinpath(PRESET_DIRECTORY, f"{name}.yaml")
        .read_text(encoding="utf-8")
    )
    preset = parse_preset(text)
    if preset.name != name:
        raise PresetError(f"preset file {name}.yaml declares name {preset.name!r}")
    return preset


def list_builtin_presets() -> tuple[str, ...]:
    """Names of the built-in presets."""
    return BUILTIN_PRESETS


# ---------------------------------------------------------------------------
# Field metadata for the policy editor (C6)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PresetFieldMeta:
    """How the console's preset editor renders and explains one field.

    ``type`` is one of ``bool``, ``int``, ``number``, ``string``, ``enum``,
    ``enum_list``, ``class``, ``tier``, ``map`` and ``object``. ``allowed``
    lists the values of enumerations (empty otherwise). ``floor_key`` names
    the message explaining the floor that guards the field, if any; the
    editor shows it as "always on". ``help_key`` is the help text.

    ``minimum`` and ``maximum`` are the numeric bounds of ``int`` and
    ``number`` fields, read from the model so the editor's inputs can never
    drift from the validator. ``ceiling`` is the highest class a ``class``
    field may take (its floor, stated as a ceiling). All three only help the
    form; the validator stays the authority.
    """

    name: str
    type: str
    allowed: tuple[str, ...]
    floor_key: str | None
    help_key: str
    minimum: float | None = None
    maximum: float | None = None
    ceiling: str | None = None


def _literal(values: Any) -> tuple[str, ...]:
    return tuple(str(v) for v in get_args(values))


_CLASSES: Final = tuple(c.value for c in DataClass.ordered())
_TIERS: Final = tuple(t.value for t in RiskTier)

#: (name, type, allowed values) in the order the editor shows them.
_FIELDS: Final[tuple[tuple[str, str, tuple[str, ...]], ...]] = (
    ("name", "string", ()),
    ("description", "string", ()),
    ("size_profile", "enum", _literal(SizeProfile)),
    ("visible_classes", "enum_list", _CLASSES),
    ("llm_routing", "map", tuple(loc.value for loc in LlmLocation)),
    ("export_rules", "map", tuple(rule.value for rule in ExportRule)),
    ("egress_max_class", "class", _CLASSES),
    ("mail_external_max_class", "class", _CLASSES),
    ("max_tier", "tier", _TIERS),
    ("review_matrix", "map", tuple(role.value for role in ApproverRole)),
    ("review_sample_rate", "number", ()),
    ("report_relevant_sample_rate", "number", ()),
    ("review_fallback", "object", _literal(NotifyRole)),
    ("testgroup_max", "int", ()),
    ("reach_review_threshold", "int", ()),
    ("qualification", "object", ()),
    ("post_review", "object", ("notify", "revert_private")),
    ("recertification_months", "map", _TIERS),
    ("required_fields_from_team", "enum", _literal(TeamFields)),
    ("role_minimums", "map", _literal(MinimumRole)),
    ("works_council", "object", ("hold_until_deadline", "live_during_period")),
    ("k_min", "int", ()),
    ("employee_data_views_only", "bool", ()),
    ("service_view_max_class", "class", _CLASSES),
    ("offline_max_class", "class", _CLASSES),
    ("assistant_max_class", "class", _CLASSES),
    ("kiosk_max_idle_seconds", "int", ()),
    ("builder_clients_enabled", "bool", ()),
    ("ui_hidden_areas", "enum_list", _literal(AdminArea)),
)


def _floor_key(name: str) -> str | None:
    if name in FLOOR_FIELDS:
        return f"preset.floor.{name}"
    nested = [f for f in FLOOR_FIELDS if f.startswith(name + ".")]
    return f"preset.floor.{nested[0]}" if nested else None


#: Class fields capped by a floor (``<field> <= ceiling``).
_CLASS_CEILINGS: Final[Mapping[str, DataClass]] = {
    "service_view_max_class": SERVICE_VIEW_CEILING,
    "offline_max_class": OFFLINE_CEILING,
    "assistant_max_class": ASSISTANT_CEILING,
    "mail_external_max_class": MAIL_EXTERNAL_CEILING,
    "egress_max_class": EGRESS_CEILING,
}


def _bounds(name: str) -> tuple[float | None, float | None]:
    """``ge``/``le`` of a numeric preset field, from the model's own constraints."""
    low: float | None = None
    high: float | None = None
    for item in Preset.model_fields[name].metadata:
        ge = getattr(item, "ge", None)
        le = getattr(item, "le", None)
        if isinstance(ge, int | float):
            low = float(ge)
        if isinstance(le, int | float):
            high = float(le)
    return low, high


def field_metadata() -> list[PresetFieldMeta]:
    """Metadata of every top-level preset field, in editor order (C6).

    A test asserts that this list covers every field of :class:`Preset`, so a
    new field cannot reach the editor without help text and floor marking.
    """
    metas: list[PresetFieldMeta] = []
    for name, kind, allowed in _FIELDS:
        low, high = _bounds(name) if kind in {"int", "number"} else (None, None)
        ceiling = _CLASS_CEILINGS.get(name)
        metas.append(
            PresetFieldMeta(
                name,
                kind,
                allowed,
                _floor_key(name),
                f"preset.help.{name}",
                minimum=low,
                maximum=high,
                ceiling=None if ceiling is None else ceiling.value,
            )
        )
    return metas
