"""The administrators' approval rules: what they change, and what they never can (ADR-0109)."""

from __future__ import annotations

import itertools
from typing import Any

import pytest
from pydantic import ValidationError

from papaia_studio_core.approvals import (
    ApprovalEntry,
    ApprovalFacts,
    ApprovalMode,
    ApprovalRequirement,
    ApprovalRules,
    effective_requirement,
    entries_from_roles,
    tier_requirement,
)
from papaia_studio_core.classes import DataClass
from papaia_studio_core.presets import BUILTIN_PRESETS, Preset, load_preset
from papaia_studio_core.risk import (
    ApproverRole,
    RiskAssessment,
    RiskTier,
    WorksCouncilRoute,
)

ROLES = tuple(r.value for r in ApproverRole)


def _role(name: str) -> dict[str, Any]:
    return {"kind": "role", "id": name}


def _person(sub: str) -> dict[str, Any]:
    return {"kind": "person", "id": sub}


def _group(ident: str) -> dict[str, Any]:
    return {"kind": "group", "id": ident}


def _entry(*alternatives: dict[str, Any]) -> dict[str, Any]:
    return {"alternatives": list(alternatives)}


def _row(mode: str = "before_use", *entries: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"mode": mode, "entries": list(entries), **more}


def _rules(
    tiers: dict[str, Any] | None = None, additional: list[dict[str, Any]] | None = None
) -> ApprovalRules:
    return ApprovalRules.model_validate({"tiers": tiers or {}, "additional": additional or []})


def _assessment(
    tier: RiskTier,
    preset: Preset,
    *extra: ApproverRole,
    council: WorksCouncilRoute = WorksCouncilRoute.NOT_REQUIRED,
) -> RiskAssessment:
    needed = preset.review_requirement(tier)
    return RiskAssessment(
        tier=tier,
        triggers=(),
        required_approver_roles=(*needed.approver_roles, *extra),
        sla_working_days=needed.sla_working_days,
        post_review_allowed=preset.post_review_allowed(tier),
        data_class=DataClass.PUBLIC,
        works_council=council,
    )


# -- without a document ----------------------------------------------------------------


@pytest.mark.parametrize("name", BUILTIN_PRESETS)
@pytest.mark.parametrize("tier", list(RiskTier))
def test_without_rules_every_preset_answers_as_before(name: str, tier: RiskTier) -> None:
    preset = load_preset(name)
    assessment = _assessment(tier, preset)
    for rules in (None, ApprovalRules()):
        needed = effective_requirement(assessment, preset, rules)
        assert needed.keys == tuple(r.value for r in assessment.required_approver_roles)
        assert not needed.configured
        if tier is RiskTier.G:
            assert needed.mode is ApprovalMode.NONE
        elif preset.post_review_allowed(tier):
            assert (needed.mode, needed.days) == (ApprovalMode.LIVE_FIRST, preset.post_review.days)
        else:
            sla = preset.review_requirement(tier).sla_working_days
            assert (needed.mode, needed.days) == (ApprovalMode.BEFORE_USE, max(sla, 1))


def test_the_additions_of_the_assessment_stay_and_say_why() -> None:
    preset = load_preset("midsize")
    egress = effective_requirement(_assessment(RiskTier.H, preset, ApproverRole.ISO), preset)
    assert [(e.key, e.origin) for e in egress.entries] == [
        ("data_owner", "preset"),
        ("iso", "egress"),
    ]


# -- rows --------------------------------------------------------------------------------


def test_no_approval_for_a_team() -> None:
    preset = load_preset("midsize")
    needed = tier_requirement(RiskTier.T, preset, _rules({"T": _row("none")}))
    assert (needed.mode, needed.entries, needed.days) == (ApprovalMode.NONE, (), 0)
    # The other tiers keep the preset's answer.
    assert tier_requirement(RiskTier.H, preset, _rules({"T": _row("none")})).keys == ("data_owner",)


def test_live_first_has_its_own_period_and_consequence() -> None:
    preset = load_preset("midsize")
    row = _row("live_first", _entry(_role("data_owner")), days=5)
    needed = tier_requirement(RiskTier.H, preset, _rules({"H": row}))
    assert (needed.mode, needed.days) == (ApprovalMode.LIVE_FIRST, 5)
    assert needed.on_overdue == "revert_private"


def test_a_row_for_h_replaces_information_security_but_never_the_works_council() -> None:
    preset = load_preset("codetermined")
    rules = _rules({"H": _row("before_use", _entry(_person("u-1")))})
    assessment = _assessment(
        RiskTier.H,
        preset,
        ApproverRole.ISO,
        ApproverRole.WORKS_COUNCIL,
        council=WorksCouncilRoute.APPROVAL,
    )
    needed = effective_requirement(assessment, preset, rules)
    assert [e.origin for e in needed.entries] == ["rule", "works_council"]
    assert "iso" not in needed.keys
    # "No approval" for a team still leaves the council's.
    team = effective_requirement(
        _assessment(
            RiskTier.T, preset, ApproverRole.WORKS_COUNCIL, council=WorksCouncilRoute.APPROVAL
        ),
        preset,
        _rules({"T": _row("none")}),
    )
    assert (team.mode, team.keys) == (ApprovalMode.BEFORE_USE, ("works_council",))


@pytest.mark.parametrize("name", [n for n in BUILTIN_PRESETS if n != "small"])
def test_k_and_g_cannot_be_configured(name: str) -> None:
    preset = load_preset(name)
    rules = _rules({"T": _row("none"), "H": _row("before_use", _entry(_person("u-1")))})
    critical = tier_requirement(RiskTier.K, preset, rules)
    assert critical.mode is ApprovalMode.BEFORE_USE
    assert {"data_owner", "dpo"} <= set(critical.keys)
    assert tier_requirement(RiskTier.G, preset, rules).mode is ApprovalMode.NONE


@pytest.mark.parametrize(
    "document",
    [
        {"tiers": {"K": _row("none")}},
        {"tiers": {"G": _row("before_use", _entry(_role("dpo")))}},
        {"tiers": {"H": _row("none")}},
        {"tiers": {"T": _row("none", _entry(_role("dpo")))}},
        {"tiers": {"T": _row("before_use")}},
        {"tiers": {"T": _row("before_use", *[_entry(_role(r)) for r in ("dpo", "iso", "peer")])}},
        {"tiers": {"T": _row("live_first", _entry(_role("peer")))}},
        {"tiers": {"T": _row("before_use", _entry(_role("peer")), days=3)}},
        {"tiers": {"T": _row("before_use", _entry(_role("peer")), on_overdue="notify")}},
        {"tiers": {"H": _row("before_use", _entry(_role("works_council")))}},
        {"tiers": {"H": _row("before_use", _entry(_role("auditor")))}},
        {"tiers": {"T": _row("before_use", _entry(_person("u-1"), _person("u-1")))}},
        {"tiers": {"T": _row("before_use", _entry())}},
        {"four_eyes": "off"},
    ],
)
def test_what_a_document_cannot_say(document: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ApprovalRules.model_validate(document)


# -- additional rules --------------------------------------------------------------------

_ADDITIONAL = [
    {"when": {"kind": "connection", "id": "crm"}, "entry": _entry(_group("g-sales"))},
    {"when": {"kind": "target", "id": "mail/partner"}, "entry": _entry(_person("u-9"))},
    {"when": {"kind": "team", "id": "legal"}, "entry": _entry(_role("dpo"))},
    {"when": {"kind": "data_source", "id": "erp"}, "entry": _entry(_role("iso"), _person("u-2"))},
]
_FACTS = ApprovalFacts(
    team="legal",
    connections=frozenset({"crm"}),
    data_sources=frozenset({"erp"}),
    targets=frozenset({"mail/partner"}),
)


def test_the_order_of_additional_rules_changes_nothing() -> None:
    preset = load_preset("midsize")
    assessment = _assessment(RiskTier.H, preset)
    results = {
        effective_requirement(assessment, preset, _rules(additional=list(order)), _FACTS).keys
        for order in itertools.permutations(_ADDITIONAL)
    }
    assert len(results) == 1
    [keys] = results
    assert keys[0] == "data_owner" and len(keys) == 5


@pytest.mark.parametrize("name", BUILTIN_PRESETS)
@pytest.mark.parametrize("tier", [RiskTier.T, RiskTier.H, RiskTier.K])
@pytest.mark.parametrize("count", range(len(_ADDITIONAL) + 1))
def test_additional_rules_never_weaken(name: str, tier: RiskTier, count: int) -> None:
    preset = load_preset(name)
    assessment = _assessment(tier, preset)
    before = effective_requirement(assessment, preset, None, _FACTS)
    after = effective_requirement(
        assessment, preset, _rules(additional=_ADDITIONAL[:count]), _FACTS
    )
    assert set(before.keys) <= set(after.keys)
    assert after.mode is before.mode and after.days == before.days


def test_an_additional_rule_ends_no_approval() -> None:
    preset = load_preset("midsize")
    rules = _rules({"T": _row("none")}, _ADDITIONAL[:1])
    assessment = _assessment(RiskTier.T, preset)
    needed = effective_requirement(assessment, preset, rules, _FACTS)
    assert needed.mode is ApprovalMode.BEFORE_USE
    assert [e.origin for e in needed.entries] == ["additional"]
    assert needed.entries[0].because is not None and needed.entries[0].because.id == "crm"
    assert effective_requirement(assessment, preset, rules).mode is ApprovalMode.NONE


def test_an_additional_rule_leaves_harmless_versions_alone() -> None:
    preset = load_preset("midsize")
    needed = effective_requirement(
        _assessment(RiskTier.G, preset), preset, _rules(additional=_ADDITIONAL), _FACTS
    )
    assert needed.mode is ApprovalMode.NONE


def test_the_same_approvers_are_not_asked_twice() -> None:
    preset = load_preset("midsize")
    twice = [{"when": {"kind": "team", "id": "legal"}, "entry": _entry(_role("data_owner"))}]
    needed = effective_requirement(
        _assessment(RiskTier.H, preset), preset, _rules(additional=twice), _FACTS
    )
    assert needed.keys == ("data_owner",)


# -- from outside, keys, frozen form -------------------------------------------------------


@pytest.mark.parametrize("origin", ["import", "service_account"])
def test_what_comes_from_outside_is_always_approved(origin: Any) -> None:
    preset = load_preset("midsize")
    needed = effective_requirement(
        _assessment(RiskTier.T, preset),
        preset,
        _rules({"T": _row("none")}),
        ApprovalFacts(untrusted=origin),
    )
    assert (needed.mode, needed.keys) == (ApprovalMode.BEFORE_USE, ("team_reviewer",))
    assert needed.untrusted == origin


def test_two_entries_of_the_same_group_are_two_decisions() -> None:
    preset = load_preset("midsize")
    rules = _rules({"H": _row("before_use", _entry(_group("g")), _entry(_group("g")))})
    first, second = tier_requirement(RiskTier.H, preset, rules).keys
    assert second == f"{first}-2"


def test_keys_fit_the_columns_and_ignore_names_and_order() -> None:
    preset = load_preset("midsize")
    one = {**_person("u" * 255), "label": {"de": "Ada", "en": "Ada"}}
    keys = {
        tier_requirement(RiskTier.H, preset, _rules({"H": _row("before_use", _entry(*order))})).keys
        for order in ((one, _group("g")), (_group("g"), _person("u" * 255)))
    }
    assert len(keys) == 1
    assert all(len(k) <= 30 for k in next(iter(keys)))
    assert all(len(r) <= 30 for r in ROLES)


def test_the_frozen_form_can_be_read_back() -> None:
    preset = load_preset("midsize")
    needed = effective_requirement(
        _assessment(RiskTier.H, preset), preset, _rules(additional=_ADDITIONAL), _FACTS
    )
    frozen = needed.to_dict()
    assert tuple(ApprovalEntry.from_dict(e) for e in frozen["entries"]) == needed.entries
    assert ApprovalRequirement(ApprovalMode.NONE).to_dict()["entries"] == []
    assert [e["key"] for e in entries_from_roles(["dpo", "gone"])] == ["dpo"]
