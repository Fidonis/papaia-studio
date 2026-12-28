"""Who approves a version, and when: the administrators' rules (ADR-0109).

The risk tier says how much a version matters (:mod:`papaia_studio_core.risk`);
the preset says who approves which tier. An :class:`ApprovalRules` document
replaces the preset's answer for the tiers T and H and may add approvers for a
connection, a target or a team. :func:`effective_requirement` is the only place
that combines the three, for the preview the author reads and for the request.

Some things no document can change:

* G is never approved, and K always is: by the preset's approvers (data owner
  and data protection at least), before use, by different people.
* H always needs an approval; "live first" is one, afterwards.
* The works council's approval is added on top wherever the preset asks for it.
* Rules only add: their order changes nothing, and none makes a row weaker.
* What comes from outside (an import) or from a service account is approved
  even where the row says "no approval".

An **entry** is a list of alternatives: named people, groups of the directory
(by id) and approver roles. Any one of them decides the entry, so a stand-in is
just another name. Two entries are two decisions.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import Manifest
from papaia_studio_core.risk import ApproverRole, RiskAssessment, RiskTier, WorksCouncilRoute
from papaia_studio_core.scopes import ScopeKind, scopes_from_manifest

if TYPE_CHECKING:
    from papaia_studio_core.presets import Preset

__all__ = [
    "AdditionalRule",
    "Approver",
    "ApprovalEntry",
    "ApprovalFacts",
    "CONFIGURABLE_ROLES",
    "ERASED_PREFIX",
    "ApprovalMode",
    "ApprovalRequirement",
    "ApprovalRules",
    "Condition",
    "ConditionKind",
    "EntrySpec",
    "TierRule",
    "alternatives_of",
    "effective_requirement",
    "entries_from_roles",
    "facts_from_manifest",
    "tier_requirement",
]

#: Longest entry key; reviews, decisions and delegations store it in 32 characters.
_KEY_HASH = 12


class ApprovalMode(StrEnum):
    """When a version is approved."""

    NONE = "none"
    LIVE_FIRST = "live_first"
    BEFORE_USE = "before_use"


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Label(_Spec):
    """A name as it was when it was written down, in both console languages."""

    de: Annotated[str, Field(max_length=200)]
    en: Annotated[str, Field(max_length=200)]


#: Start of the id of an approver whose personal data were erased; a pseudonym
#: follows. Nobody signs in with such an id, so the entry waits for others.
ERASED_PREFIX = "erased:"

#: Roles that may be alternatives. The works council is not one: its approval
#: is added by the preset and cannot be shared with anybody else.
CONFIGURABLE_ROLES = frozenset(ApproverRole) - {ApproverRole.WORKS_COUNCIL}


class Approver(_Spec):
    """One alternative of an entry: a person, a group of the directory or a role.

    ``id`` is the account id, the directory's group id or the role's name.
    ``label`` is filled in by the server for people and groups.
    """

    kind: Literal["person", "group", "role"]
    id: Annotated[str, Field(min_length=1, max_length=255)]
    label: Label | None = None

    @model_validator(mode="after")
    def _known_role(self) -> Self:
        if self.kind == "role" and self.id not in {r.value for r in ApproverRole}:
            raise ValueError("unknown approver role")
        return self


class EntrySpec(_Spec):
    """One decision: any one of the alternatives gives it."""

    alternatives: Annotated[tuple[Approver, ...], Field(min_length=1, max_length=20)]

    @model_validator(mode="after")
    def _checked(self) -> Self:
        if len({(a.kind, a.id) for a in self.alternatives}) != len(self.alternatives):
            raise ValueError("an approver is named twice in one entry")
        if any(a.kind == "role" and a.id not in CONFIGURABLE_ROLES for a in self.alternatives):
            raise ValueError("the works council cannot be configured as an approver")
        return self


class TierRule(_Spec):
    """The administrators' answer for one tier."""

    mode: ApprovalMode
    #: Working days to check a version that went live first.
    days: Annotated[int, Field(ge=1, le=90)] | None = None
    #: What happens to a live version whose check is overdue.
    on_overdue: Literal["notify", "revert_private"] | None = None
    entries: Annotated[tuple[EntrySpec, ...], Field(max_length=2)] = ()

    @model_validator(mode="after")
    def _checked(self) -> Self:
        if (self.mode is ApprovalMode.NONE) == bool(self.entries):
            raise ValueError("'none' has no entries; every other choice has one or two")
        if (self.mode is ApprovalMode.LIVE_FIRST) != (self.days is not None):
            raise ValueError("'days' belongs to 'live_first', and only there")
        if self.on_overdue is not None and self.mode is not ApprovalMode.LIVE_FIRST:
            raise ValueError("'on_overdue' belongs to 'live_first'")
        return self


ConditionKind = Literal["connection", "data_source", "target", "team"]


class Condition(_Spec):
    """When an additional rule applies.

    ``connection``: the app uses this connection; ``data_source``: a data view
    of this source; ``target``: it sends to ``<channel>/<target>``; ``team``: it
    belongs to this team.
    """

    kind: ConditionKind
    id: Annotated[str, Field(min_length=1, max_length=300)]


class AdditionalRule(_Spec):
    """One more entry for versions that meet the condition."""

    when: Condition
    entry: EntrySpec

    def as_entry(self) -> ApprovalEntry:
        """The entry the rule adds; its alternatives in a fixed order."""
        ordered = tuple(sorted(self.entry.alternatives, key=lambda a: (a.kind, a.id)))
        return _entry(ordered, "additional", self.when)


class ApprovalRules(_Spec):
    """The document ``approval-rules/default``. A tier without a row follows the preset."""

    tiers: dict[Literal["T", "H"], TierRule] = Field(default_factory=dict)
    additional: Annotated[tuple[AdditionalRule, ...], Field(max_length=100)] = ()

    @model_validator(mode="after")
    def _checked(self) -> Self:
        high = self.tiers.get("H")
        if high is not None and high.mode is ApprovalMode.NONE:
            raise ValueError("tier H always needs an approval")
        return self

    def row(self, tier: RiskTier) -> TierRule | None:
        """The row of ``tier``; ``None`` for G, K and tiers left to the preset."""
        return self.tiers.get(tier.value)  # type: ignore[call-overload,no-any-return]

    def approvers(self) -> list[Approver]:
        """Every alternative of the document."""
        entries = [e for row in self.tiers.values() for e in row.entries]
        entries.extend(rule.entry for rule in self.additional)
        return [a for e in entries for a in e.alternatives]


# -- the effective requirement ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApprovalFacts:
    """What the rules ask about a version, besides its tier."""

    team: str = ""
    connections: frozenset[str] = frozenset()
    data_sources: frozenset[str] = frozenset()
    #: ``<channel>/<target>``.
    targets: frozenset[str] = frozenset()
    #: Why the version must be approved although the row says "no approval".
    untrusted: Literal["import", "service_account"] | None = None

    def meets(self, condition: Condition) -> bool:
        """Whether an additional rule applies."""
        if condition.kind == "team":
            return condition.id == self.team
        values = {
            "connection": self.connections,
            "data_source": self.data_sources,
            "target": self.targets,
        }[condition.kind]
        return condition.id in values


def facts_from_manifest(manifest: Manifest, view_sources: Mapping[str, str]) -> ApprovalFacts:
    """What a manifest says about the conditions; ``view_sources``: data view to its source."""
    scopes = scopes_from_manifest(manifest)
    views = {s.resource for s in scopes if s.kind is ScopeKind.VIEW}
    return ApprovalFacts(
        team=manifest.metadata.team,
        connections=frozenset(
            s.connector for s in scopes if s.kind is ScopeKind.TOOL and s.connector
        ),
        data_sources=frozenset(view_sources[v] for v in views if v in view_sources),
        targets=frozenset(s.resource for s in scopes if s.kind is ScopeKind.EGRESS),
    )


EntryOrigin = Literal["preset", "rule", "additional", "egress", "works_council"]


@dataclass(frozen=True, slots=True)
class ApprovalEntry:
    """One decision a version needs.

    ``key`` identifies it on the review, its decisions and delegations: the role
    for an entry of one role, else a short digest of the alternatives.
    """

    key: str
    alternatives: tuple[Approver, ...]
    origin: EntryOrigin
    #: The condition that added it.
    because: Condition | None = None

    @classmethod
    def from_dict(cls, frozen: Mapping[str, Any]) -> ApprovalEntry:
        """The entry of a frozen form."""
        because = frozen.get("because")
        return cls(
            key=str(frozen["key"]),
            alternatives=tuple(Approver.model_validate(a) for a in alternatives_of(frozen)),
            origin=frozen.get("origin", "preset"),
            because=None if because is None else Condition.model_validate(because),
        )

    def to_dict(self) -> dict[str, Any]:
        """The frozen form on the release and the review."""
        return {
            "key": self.key,
            "origin": self.origin,
            "because": None if self.because is None else self.because.model_dump(mode="json"),
            "alternatives": [a.model_dump(mode="json") for a in self.alternatives],
        }


@dataclass(frozen=True, slots=True)
class ApprovalRequirement:
    """Everything the review of a version needs to know, frozen when it is requested."""

    mode: ApprovalMode
    entries: tuple[ApprovalEntry, ...] = ()
    #: Working days until the decision is due.
    days: int = 0
    #: ``None``: the active preset decides when the check is overdue.
    on_overdue: Literal["notify", "revert_private"] | None = None
    #: The administrators' document said something about this version.
    configured: bool = False
    #: Why an approval is needed although the row says "no approval".
    untrusted: Literal["import", "service_account"] | None = None
    #: Version of the document (0: there was none).
    rules_version: int = field(default=0)

    def to_dict(self) -> dict[str, Any]:
        """The frozen form in ``Release.risk["requirement"]``."""
        return {
            "mode": self.mode.value,
            "entries": [e.to_dict() for e in self.entries],
            "days": self.days,
            "on_overdue": self.on_overdue,
            "configured": self.configured,
            "untrusted": self.untrusted,
            "rules_version": self.rules_version,
        }

    @property
    def keys(self) -> tuple[str, ...]:
        """Entry keys in order."""
        return tuple(e.key for e in self.entries)


def _identity(alternatives: Iterable[Approver]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((a.kind, a.id) for a in alternatives))


def _key(alternatives: tuple[Approver, ...]) -> str:
    if len(alternatives) == 1 and alternatives[0].kind == "role":
        return alternatives[0].id
    text = json.dumps(_identity(alternatives), separators=(",", ":"), ensure_ascii=False)
    return f"entry-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:_KEY_HASH]}"


def _numbered(entries: Iterable[ApprovalEntry]) -> tuple[ApprovalEntry, ...]:
    """Entries with distinct keys; the same alternatives twice are two decisions."""
    seen: dict[str, int] = {}
    result: list[ApprovalEntry] = []
    for entry in entries:
        seen[entry.key] = seen.get(entry.key, 0) + 1
        count = seen[entry.key]
        result.append(entry if count == 1 else replace(entry, key=f"{entry.key}-{count}"))
    return tuple(result)


def _entry(
    alternatives: tuple[Approver, ...], origin: EntryOrigin, because: Condition | None = None
) -> ApprovalEntry:
    return ApprovalEntry(_key(alternatives), alternatives, origin, because)


def _role_entry(role: ApproverRole, origin: EntryOrigin) -> ApprovalEntry:
    return _entry((Approver(kind="role", id=role.value),), origin)


def entries_from_roles(roles: Iterable[str]) -> list[dict[str, Any]]:
    """Frozen entries for reviews of earlier releases, which stored role names only."""
    known = {r.value for r in ApproverRole}
    return [_role_entry(ApproverRole(role), "preset").to_dict() for role in roles if role in known]


def effective_requirement(
    assessment: RiskAssessment,
    preset: Preset,
    rules: ApprovalRules | None = None,
    facts: ApprovalFacts | None = None,
    *,
    rules_version: int = 0,
    always: bool = False,
) -> ApprovalRequirement:
    """Who approves the version, and when. Without ``rules``: exactly the preset's answer.

    ``always`` asks for approvers even where the row says "no approval": an
    open review that is reassigned still needs a decision.
    """
    facts = facts or ApprovalFacts()
    tier = assessment.tier
    if tier is RiskTier.G:
        return ApprovalRequirement(ApprovalMode.NONE, rules_version=rules_version)
    row = rules.row(tier) if rules is not None else None
    base = _preset_entries(assessment, preset)
    requirement = ApprovalRequirement(
        ApprovalMode.LIVE_FIRST if assessment.post_review_allowed else ApprovalMode.BEFORE_USE,
        tuple(base),
        days=preset.post_review.days
        if assessment.post_review_allowed
        else max(assessment.sla_working_days, 1),
        rules_version=rules_version,
    )
    if row is not None:
        entries = [_entry(e.alternatives, "rule") for e in row.entries]
        if assessment.works_council is WorksCouncilRoute.APPROVAL:
            entries.append(_role_entry(ApproverRole.WORKS_COUNCIL, "works_council"))
        requirement = replace(
            requirement,
            mode=row.mode if not (row.mode is ApprovalMode.NONE and entries) else _BEFORE,
            entries=tuple(entries),
            days=row.days or max(assessment.sla_working_days, 1),
            on_overdue=(row.on_overdue or "revert_private")
            if row.mode is ApprovalMode.LIVE_FIRST
            else None,
            configured=True,
        )
    requirement = _with_additional(requirement, rules, facts)
    if row is not None and row.mode is ApprovalMode.NONE:
        # Without a row like this, only a change of rights is reviewed, as before.
        requirement = replace(requirement, untrusted=facts.untrusted)
    if requirement.mode is ApprovalMode.NONE:
        if requirement.untrusted is None and not always:
            return replace(requirement, days=0)
        requirement = replace(requirement, mode=_BEFORE, entries=tuple(base))
    return replace(requirement, entries=_numbered(requirement.entries))


_BEFORE = ApprovalMode.BEFORE_USE


def _preset_entries(assessment: RiskAssessment, preset: Preset) -> list[ApprovalEntry]:
    """The preset's approvers with what the assessment added (information security, council)."""
    listed = set(preset.review_requirement(assessment.tier).approver_roles)
    entries: list[ApprovalEntry] = []
    for role in assessment.required_approver_roles:
        origin: EntryOrigin = "preset"
        if role not in listed:
            origin = "works_council" if role is ApproverRole.WORKS_COUNCIL else "egress"
        entries.append(_role_entry(role, origin))
    return entries


def _with_additional(
    requirement: ApprovalRequirement, rules: ApprovalRules | None, facts: ApprovalFacts
) -> ApprovalRequirement:
    """The entries of the rules that apply. One that is there already is not asked for twice."""
    matching = [r for r in (rules.additional if rules is not None else ()) if facts.meets(r.when)]
    if not matching:
        return requirement
    present = {_identity(e.alternatives) for e in requirement.entries}
    added: dict[tuple[tuple[str, str], ...], ApprovalEntry] = {}
    for rule in sorted(matching, key=lambda r: (r.when.kind, r.when.id)):
        identity = _identity(rule.entry.alternatives)
        if identity not in present:
            added.setdefault(identity, rule.as_entry())
    return replace(
        requirement,
        mode=_BEFORE if requirement.mode is ApprovalMode.NONE else requirement.mode,
        entries=(*requirement.entries, *(added[k] for k in sorted(added))),
        configured=True,
    )


def tier_requirement(
    tier: RiskTier, preset: Preset, rules: ApprovalRules | None = None
) -> ApprovalRequirement:
    """What a version of ``tier`` needs before anything else is known about it."""
    needed = preset.review_requirement(tier)
    return effective_requirement(
        RiskAssessment(
            tier=tier,
            triggers=(),
            required_approver_roles=needed.approver_roles,
            sla_working_days=needed.sla_working_days,
            post_review_allowed=preset.post_review_allowed(tier),
            data_class=DataClass.PUBLIC,
            works_council=WorksCouncilRoute.NOT_REQUIRED,
        ),
        preset,
        rules,
    )


def alternatives_of(entry: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The alternatives of a frozen entry; malformed ones are left out."""
    found = entry.get("alternatives")
    if not isinstance(found, list):
        return []
    return [a for a in found if isinstance(a, Mapping) and a.get("kind") and a.get("id")]
