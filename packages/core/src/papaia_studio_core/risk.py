"""Risk tiers and the review matrix (spec section 6.2).

:func:`classify` derives the review tier of a release from its manifest, the
catalog (data classes, ACLs, auth modes) and the author. Classification is a
pure maximum over independent triggers: every trigger that fires is reported
with its tier, the release tier is the highest of them, and the required
approver roles follow from the tier plus a few trigger-specific additions
(ISO for egress, works council per framework agreement).

Reporting *all* triggers rather than the first one gives reviewers the full
picture and makes the tier explainable in the review UI.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from papaia_studio_core.catalog import CLASSED_SCOPE_KINDS, AuthMode, CatalogView
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import LlmPermission, Manifest, Reach
from papaia_studio_core.principal import Principal
from papaia_studio_core.scopes import Scope, ScopeKind, format_scope, scopes_from_manifest

if TYPE_CHECKING:
    from papaia_studio_core.presets import Preset

__all__ = [
    "DEFAULT_REVIEW_MATRIX",
    "ApproverRole",
    "ReviewRequirement",
    "RiskAssessment",
    "RiskTier",
    "RiskTrigger",
    "TriggerCode",
    "WorksCouncilRoute",
    "classify",
    "class_tier",
    "max_tier",
    "scope_tier",
]


class RiskTier(StrEnum):
    """Review tiers, ordered G < T < H < K."""

    G = "G"
    T = "T"
    H = "H"
    K = "K"

    @property
    def rank(self) -> int:
        """Position on the risk scale (0 = green)."""
        return _TIER_RANK[self]

    def __lt__(self, other: object) -> bool:
        return self.rank < _require_same(other).rank

    def __le__(self, other: object) -> bool:
        return self.rank <= _require_same(other).rank

    def __gt__(self, other: object) -> bool:
        return self.rank > _require_same(other).rank

    def __ge__(self, other: object) -> bool:
        return self.rank >= _require_same(other).rank

    __hash__ = StrEnum.__hash__


def _require_same(other: object) -> RiskTier:
    """Reject ordering against other types.

    Returning ``NotImplemented`` would make Python fall back to the reflected
    ``str`` comparison, silently ordering alphabetically.
    """
    if not isinstance(other, RiskTier):
        raise TypeError(f"cannot order RiskTier against {type(other).__name__}")
    return other


_TIER_RANK = {tier: index for index, tier in enumerate(RiskTier)}


def max_tier(tiers: Iterable[RiskTier]) -> RiskTier:
    """Highest tier in ``tiers`` (G if empty)."""
    result = RiskTier.G
    for tier in tiers:
        result = max(result, tier)
    return result


class ApproverRole(StrEnum):
    """Roles whose approval a tier requires. All listed roles must approve."""

    TEAM_REVIEWER = "team_reviewer"  # supervisor or Q4 champion of the team
    DATA_OWNER = "data_owner"
    ISO = "iso"
    DPO = "dpo"
    WORKS_COUNCIL = "works_council"
    #: Any other person whose qualification permits sharing at the release's
    #: reach (Q2 for a team). Small organisations have no dedicated team
    #: reviewer (profiles ``small`` and ``professional``, ADR-0037); separation
    #: of duties applies unchanged, so a peer is never the author.
    PEER = "peer"


@dataclass(frozen=True, slots=True)
class ReviewRequirement:
    """Approvers and target SLA for one tier."""

    approver_roles: tuple[ApproverRole, ...]
    sla_working_days: int


DEFAULT_REVIEW_MATRIX: dict[RiskTier, ReviewRequirement] = {
    RiskTier.G: ReviewRequirement((), 0),
    RiskTier.T: ReviewRequirement((ApproverRole.TEAM_REVIEWER,), 2),
    RiskTier.H: ReviewRequirement((ApproverRole.DATA_OWNER,), 5),
    RiskTier.K: ReviewRequirement((ApproverRole.DATA_OWNER, ApproverRole.DPO), 10),
}


class TriggerCode(StrEnum):
    """Why a tier was reached. Values are stable identifiers."""

    CLASS_PARTNER_CONTACT = "class_partner_contact"
    REACH_TEAM = "reach_team"
    CLASS_PERSONAL = "class_personal"
    CLASS_CONFIDENTIAL = "class_confidential"
    WRITE_ACCESS = "write_access"
    EGRESS = "egress"
    LLM_WITH_DATA = "llm_with_data"
    REACH_ORG = "reach_org"
    REACH_THRESHOLD = "reach_threshold"
    BEYOND_AUTHOR_RIGHTS = "beyond_author_rights"
    LEGACY_PASSTHROUGH = "legacy_passthrough"
    CLASS_EMPLOYEE = "class_employee"
    CLASS_SPECIAL = "class_special"
    CLASS_PROFESSIONAL_SECRET = "class_professional_secret"  # noqa: S105 - identifier, not a credential
    LLM_WRITE_TOOLS = "llm_write_tools"
    REPORT_RELEVANT = "report_relevant"
    UNKNOWN_RESOURCE = "unknown_resource"
    #: The app offers a query to assistants (ADR-0072): its data becomes
    #: reachable from chat rooms and mail outside the console.
    ASSISTANT_EXPOSED = "assistant_exposed"


@dataclass(frozen=True, slots=True)
class RiskTrigger:
    """A fired trigger. ``detail`` is a canonical scope string where relevant."""

    tier: RiskTier
    code: TriggerCode
    detail: str | None = None


class WorksCouncilRoute(StrEnum):
    """How the works council is involved (spec section 6.2)."""

    NOT_REQUIRED = "not_required"
    INFO = "info"  # "allowed" category: info feed with objection period
    APPROVAL = "approval"  # "case_by_case": active approval
    FORBIDDEN = "forbidden"  # hard block


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    """Result of :func:`classify`."""

    tier: RiskTier
    triggers: tuple[RiskTrigger, ...]
    required_approver_roles: tuple[ApproverRole, ...]
    sla_working_days: int
    post_review_allowed: bool
    data_class: DataClass
    works_council: WorksCouncilRoute

    @property
    def blocked(self) -> bool:
        """True when the app may not be released at all (forbidden purpose)."""
        return self.works_council is WorksCouncilRoute.FORBIDDEN

    @property
    def trigger_codes(self) -> frozenset[TriggerCode]:
        """Codes of all fired triggers."""
        return frozenset(t.code for t in self.triggers)


_CLASS_TRIGGERS: dict[DataClass, tuple[RiskTier, TriggerCode]] = {
    DataClass.PARTNER_CONTACT: (RiskTier.T, TriggerCode.CLASS_PARTNER_CONTACT),
    DataClass.PERSONAL: (RiskTier.H, TriggerCode.CLASS_PERSONAL),
    DataClass.CONFIDENTIAL: (RiskTier.H, TriggerCode.CLASS_CONFIDENTIAL),
    DataClass.EMPLOYEE: (RiskTier.K, TriggerCode.CLASS_EMPLOYEE),
    DataClass.SPECIAL: (RiskTier.K, TriggerCode.CLASS_SPECIAL),
    DataClass.PROFESSIONAL_SECRET: (RiskTier.K, TriggerCode.CLASS_PROFESSIONAL_SECRET),
}


def class_tier(data_class: DataClass) -> RiskTier:
    """Tier implied by a data class alone."""
    entry = _CLASS_TRIGGERS.get(data_class)
    return entry[0] if entry is not None else RiskTier.G


def scope_tier(scope: Scope, catalog: CatalogView | None, manifest: Manifest | None) -> RiskTier:
    """Tier implied by one scope in isolation (used by the capability diff).

    Without a catalog, tool and view classes are unknown and therefore the
    highest class, which yields K: an unknown capability is never cheap.
    """
    if scope.kind is ScopeKind.EGRESS or scope.with_data or scope.is_mutating:
        base = RiskTier.H
    elif scope.kind is ScopeKind.ASSISTANT:
        # Data reachable from channels outside the console: at least a team
        # review, more when the query returns more sensitive data (ADR-0072).
        data_class = (catalog or CatalogView()).class_of(scope, manifest)
        return max(RiskTier.T, class_tier(data_class))
    else:
        base = RiskTier.G
    if scope.kind in CLASSED_SCOPE_KINDS:
        data_class = (catalog or CatalogView()).class_of(scope, manifest)
        return max(base, class_tier(data_class))
    return base


def _scope_classes(
    manifest: Manifest, catalog: CatalogView, scopes: frozenset[Scope]
) -> tuple[dict[Scope, DataClass], list[RiskTrigger]]:
    classes: dict[Scope, DataClass] = {}
    unknown: list[RiskTrigger] = []
    for scope in sorted(scopes):
        if scope.kind is ScopeKind.TOOL:
            known = catalog.tool(scope) is not None
        elif scope.kind is ScopeKind.VIEW:
            known = scope.resource in catalog.views
        elif scope.kind in {ScopeKind.STORE, ScopeKind.OFFLINE, ScopeKind.MEDIA}:
            known = True
        else:
            continue
        if not known:
            unknown.append(
                RiskTrigger(RiskTier.K, TriggerCode.UNKNOWN_RESOURCE, format_scope(scope))
            )
        classes[scope] = catalog.class_of(scope, manifest)
    return classes, unknown


def classify(
    manifest: Manifest,
    catalog: CatalogView,
    author: Principal,
    *,
    preset: Preset | None = None,
    audience_size: int | None = None,
    template_scopes: frozenset[Scope] | None = None,
) -> RiskAssessment:
    """Classify a release into a review tier.

    ``audience_size`` is the number of principals the visibility resolves to
    (known to the control plane, not to the manifest). ``template_scopes`` is
    the scope set of the template the app was created from; an app that adds
    no scopes to its template and stays at ``internal`` or below may be shared
    within a team without review (tier G, "template without new scopes").
    """
    if preset is None:
        from papaia_studio_core.presets import load_preset  # noqa: PLC0415 - avoids import cycle

        preset = load_preset()
    scopes = scopes_from_manifest(manifest)
    classes, triggers = _scope_classes(manifest, catalog, scopes)
    data_class = max([manifest.store_class, *classes.values()], default=DataClass.PUBLIC)
    present_classes = {manifest.store_class, *classes.values()}

    for cls in sorted(present_classes):
        entry = _CLASS_TRIGGERS.get(cls)
        if entry is not None:
            triggers.append(RiskTrigger(entry[0], entry[1]))

    triggers.extend(
        _reach_triggers(
            manifest,
            preset,
            audience_size=audience_size,
            scopes=scopes,
            data_class=data_class,
            template_scopes=template_scopes,
        )
    )
    triggers.extend(_capability_triggers(manifest, catalog, author, scopes))
    if manifest.metadata.report_relevant:
        triggers.append(RiskTrigger(RiskTier.K, TriggerCode.REPORT_RELEVANT))

    unique = tuple(
        sorted(set(triggers), key=lambda t: (-t.tier.rank, t.code.value, t.detail or ""))
    )
    tier = max_tier(t.tier for t in unique)
    works_council = _works_council_route(manifest, preset, present_classes, scopes)
    requirement = preset.review_requirement(tier)
    roles = list(requirement.approver_roles)
    codes = {t.code for t in unique}
    if TriggerCode.EGRESS in codes and ApproverRole.ISO not in roles:
        roles.append(ApproverRole.ISO)
    if works_council is WorksCouncilRoute.APPROVAL and ApproverRole.WORKS_COUNCIL not in roles:
        roles.append(ApproverRole.WORKS_COUNCIL)
    return RiskAssessment(
        tier=tier,
        triggers=unique,
        required_approver_roles=tuple(roles),
        sla_working_days=requirement.sla_working_days,
        post_review_allowed=preset.post_review_allowed(tier),
        data_class=data_class,
        works_council=works_council,
    )


def _reach_triggers(
    manifest: Manifest,
    preset: Preset,
    *,
    audience_size: int | None,
    scopes: frozenset[Scope],
    data_class: DataClass,
    template_scopes: frozenset[Scope] | None,
) -> list[RiskTrigger]:
    reach = manifest.spec.visibility.reach
    result: list[RiskTrigger] = []
    from_template = (
        template_scopes is not None
        and scopes <= template_scopes
        and data_class <= DataClass.INTERNAL
    )
    if reach is Reach.ORG:
        result.append(RiskTrigger(RiskTier.H, TriggerCode.REACH_ORG))
    else:
        # A test group beyond its preset size is effectively a team release.
        shared = reach in {Reach.TEAM, Reach.DEPARTMENT} or (
            reach is Reach.TESTGROUP and len(manifest.spec.visibility.users) > preset.testgroup_max
        )
        if shared and not from_template:
            result.append(RiskTrigger(RiskTier.T, TriggerCode.REACH_TEAM))
    if audience_size is not None and audience_size > preset.reach_review_threshold:
        result.append(RiskTrigger(RiskTier.H, TriggerCode.REACH_THRESHOLD))
    return result


def _capability_triggers(
    manifest: Manifest, catalog: CatalogView, author: Principal, scopes: frozenset[Scope]
) -> list[RiskTrigger]:
    result: list[RiskTrigger] = []
    mutating = sorted(s for s in scopes if s.is_mutating)
    for scope in mutating:
        result.append(RiskTrigger(RiskTier.H, TriggerCode.WRITE_ACCESS, format_scope(scope)))
    for scope in sorted(scopes):
        if scope.kind is ScopeKind.EGRESS:
            result.append(RiskTrigger(RiskTier.H, TriggerCode.EGRESS, format_scope(scope)))
        elif scope.with_data:
            result.append(RiskTrigger(RiskTier.H, TriggerCode.LLM_WITH_DATA, format_scope(scope)))
        elif scope.kind is ScopeKind.TOOL:
            connector = catalog.connector_for(scope)
            if connector is not None and connector.auth_mode is AuthMode.LEGACY_PASSTHROUGH:
                result.append(
                    RiskTrigger(RiskTier.H, TriggerCode.LEGACY_PASSTHROUGH, format_scope(scope))
                )
            entry = catalog.tool(scope)
            if entry is not None and not entry.permits(author.groups):
                result.append(
                    RiskTrigger(RiskTier.H, TriggerCode.BEYOND_AUTHOR_RIGHTS, format_scope(scope))
                )
        elif scope.kind is ScopeKind.VIEW:
            view = catalog.views.get(scope.resource)
            if view is not None and not view.permits(author.groups):
                result.append(
                    RiskTrigger(RiskTier.H, TriggerCode.BEYOND_AUTHOR_RIGHTS, format_scope(scope))
                )
        elif scope.kind is ScopeKind.ASSISTANT:
            result.append(
                RiskTrigger(RiskTier.T, TriggerCode.ASSISTANT_EXPOSED, format_scope(scope))
            )
    if mutating and any(p.tool_use for p in manifest.permissions_of(LlmPermission)):
        result.append(RiskTrigger(RiskTier.K, TriggerCode.LLM_WRITE_TOOLS))
    return result


def _works_council_route(
    manifest: Manifest,
    preset: Preset,
    present_classes: set[DataClass],
    scopes: frozenset[Scope],
) -> WorksCouncilRoute:
    if DataClass.EMPLOYEE not in present_classes:
        return WorksCouncilRoute.NOT_REQUIRED
    category = preset.works_council.category_of(manifest.metadata.purpose_category)
    if category == "forbidden":
        return WorksCouncilRoute.FORBIDDEN
    if not preset.works_council.enabled:
        # No works council in this organisation (profiles small, professional,
        # midsize): nobody could hold the approver role, so requiring it would
        # stall every review. Forbidden purposes stay blocked above (floor).
        return WorksCouncilRoute.NOT_REQUIRED
    if category == "allowed" and not any(s.with_data for s in scopes):
        return WorksCouncilRoute.INFO
    # case_by_case, unknown purposes, and LLM processing of employee data all
    # need an active decision of the works council.
    return WorksCouncilRoute.APPROVAL
