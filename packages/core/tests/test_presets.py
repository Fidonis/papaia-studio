"""Built-in presets load, validate and enforce the floors."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import yaml

from papaia_studio_core.catalog import LlmLocation
from papaia_studio_core.classes import DataClass
from papaia_studio_core.presets import (
    BUILTIN_PRESETS,
    MANDATORY_FORBIDDEN_PURPOSES,
    PRESET_DIRECTORY,
    ExportRule,
    Preset,
    PresetError,
    list_builtin_presets,
    load_preset,
    parse_preset,
)
from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_core.risk import DEFAULT_REVIEW_MATRIX, ApproverRole, RiskTier


@pytest.mark.parametrize("name", BUILTIN_PRESETS)
def test_every_builtin_preset_loads(name: str) -> None:
    preset = load_preset(name)
    assert preset.name == name
    assert preset.k_min >= 5
    assert preset.testgroup_max == 5
    assert preset.reach_review_threshold == 25
    assert set(preset.works_council.forbidden) >= MANDATORY_FORBIDDEN_PURPOSES
    assert not preset.post_review_allowed(RiskTier.K)
    assert {ApproverRole.DATA_OWNER, ApproverRole.DPO} <= set(
        preset.review_requirement(RiskTier.K).approver_roles
    )
    for cls in (DataClass.SPECIAL, DataClass.PROFESSIONAL_SECRET):
        assert preset.allowed_llm_locations(cls) == {LlmLocation.LOCAL}
        assert preset.export_rule(cls) is ExportRule.DENY


def test_default_is_midsize_and_list() -> None:
    assert load_preset().name == "midsize"
    assert list_builtin_presets() == BUILTIN_PRESETS
    with pytest.raises(PresetError):
        load_preset("nope")


def test_preset_specific_behaviour() -> None:
    small = load_preset("small")
    assert small.post_review_allowed(RiskTier.T) and small.post_review_allowed(RiskTier.H)
    assert not load_preset("midsize").post_review_allowed(RiskTier.T)
    strict = load_preset("strict")
    assert strict.baseline_level is QualificationLevel.Q0
    assert strict.qualification.validity_for(QualificationLevel.Q3) == 12
    assert strict.qualification.validity_for(QualificationLevel.Q0) is None
    assert ApproverRole.ISO in strict.review_requirement(RiskTier.H).approver_roles
    assert load_preset("public_sector").allowed_llm_locations(DataClass.PERSONAL) == {
        LlmLocation.LOCAL
    }
    assert (
        ApproverRole.WORKS_COUNCIL
        in load_preset("codetermined").review_requirement(RiskTier.K).approver_roles
    )
    midsize = load_preset("midsize")
    assert midsize.review_requirement(RiskTier.T).sla_working_days == 2
    assert midsize.sample_rate(report_relevant=False) == 0.1
    assert midsize.sample_rate(report_relevant=True) == 1.0
    ctx = midsize.author_context(datetime(2026, 1, 1, tzinfo=UTC))
    assert ctx.baseline is QualificationLevel.Q1 and ctx.grace_days == 30
    assert midsize.works_council.category_of("absence_statistics_aggregated") == "allowed"
    assert midsize.works_council.category_of("employee_ranking") == "forbidden"
    assert midsize.works_council.category_of(None) == "case_by_case"
    assert midsize.works_council.category_of("unknown_purpose") == "case_by_case"


def _midsize_data() -> dict[str, object]:
    path = (
        __import__("importlib.resources")
        .resources.files("papaia_studio_core")
        .joinpath(PRESET_DIRECTORY, "midsize.yaml")
    )
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _dump(data: dict[str, object]) -> str:
    return yaml.safe_dump(data)


@pytest.mark.parametrize(
    ("path", "value", "fragment"),
    [
        (("k_min",), 3, "greater than or equal"),
        (("testgroup_max",), 30, "less than or equal"),
        (("reach_review_threshold",), 3, "testgroup_max"),
        (("review_sample_rate",), 1.5, "less than or equal"),
        (("llm_routing", "special"), ["local", "third_country"], "more locations"),
        (("llm_routing", "professional_secret"), ["local", "eu"], "more locations"),
        (("export_rules", "special"), "allow", "laxer"),
        (("post_review",), {"enabled": True, "days": 5, "tiers": ["K"]}, "never allowed"),
        (("post_review",), {"enabled": True, "days": 5, "tiers": ["G"]}, "needs no review"),
        (("post_review",), {"enabled": True, "days": 0, "tiers": ["T"]}, "days >= 1"),
        (
            ("review_matrix",),
            {"K": {"approver_roles": ["data_owner"], "sla_working_days": 5}},
            "dpo",
        ),
        (
            ("review_matrix",),
            {"G": {"approver_roles": ["iso"], "sla_working_days": 0}},
            "never reviewed",
        ),
        (("works_council", "forbidden"), ["employee_ranking"], "must include"),
        (("works_council", "allowed"), ["employee_ranking"], "only one category"),
        (("unknown_key",), 1, "Extra inputs"),
    ],
)
def test_floors_are_enforced(path: tuple[str, ...], value: object, fragment: str) -> None:
    data = _midsize_data()
    target: dict[str, object] = data
    for key in path[:-1]:
        nested = target[key]
        assert isinstance(nested, dict)
        target = nested
    target[path[-1]] = value
    with pytest.raises(PresetError, match=fragment):
        parse_preset(_dump(data))


def test_routing_must_cover_every_class() -> None:
    data = _midsize_data()
    routing = data["llm_routing"]
    assert isinstance(routing, dict)
    del routing["employee"]
    with pytest.raises(PresetError, match="every data class"):
        parse_preset(_dump(data))
    data = _midsize_data()
    rules = data["export_rules"]
    assert isinstance(rules, dict)
    del rules["public"]
    with pytest.raises(PresetError, match="every data class"):
        parse_preset(_dump(data))


def test_parse_errors() -> None:
    with pytest.raises(PresetError, match="mapping"):
        parse_preset("- a\n")
    with pytest.raises(PresetError, match="YAML"):
        parse_preset("a: [\n")


def test_missing_rules_default_to_deny() -> None:
    preset = load_preset()
    assert isinstance(preset, Preset)
    trimmed = preset.model_copy(update={"export_rules": {}, "llm_routing": {}})
    assert trimmed.export_rule(DataClass.PUBLIC) is ExportRule.DENY
    assert trimmed.allowed_llm_locations(DataClass.PUBLIC) == frozenset()
    assert ExportRule.AGGREGATE_ONLY.permissiveness == 1


@pytest.mark.parametrize(
    "cls", ["partner_contact", "personal", "employee", "confidential", "special"]
)
def test_personal_data_never_routed_to_third_countries(cls: str) -> None:
    """EGR-02: third-country backends only without personal data."""
    data = _midsize_data()
    routing = data["llm_routing"]
    assert isinstance(routing, dict)
    order = ["public", "internal", "partner_contact", "personal", "employee", "confidential"]
    for name in order[: order.index(cls) + 1] if cls in order else order:
        routing[name] = ["local", "eu", "third_country"]
    if cls == "special":
        routing["special"] = ["local", "eu", "third_country"]
    with pytest.raises(PresetError, match="third countries"):
        parse_preset(_dump(data))


@pytest.mark.parametrize("cls", ["special", "professional_secret"])
def test_special_classes_only_local(cls: str) -> None:
    data = _midsize_data()
    routing = data["llm_routing"]
    assert isinstance(routing, dict)
    routing["special"] = ["local", "eu"]
    routing["professional_secret"] = ["local", "eu"] if cls == "professional_secret" else ["local"]
    with pytest.raises(PresetError, match="only be routed to local"):
        parse_preset(_dump(data))


def test_employee_data_views_only_cannot_be_disabled() -> None:
    """WC-03: row-level employee data through tools must stay impossible."""
    data = _midsize_data()
    data["employee_data_views_only"] = False
    with pytest.raises(PresetError, match="employee_data_views_only"):
        parse_preset(_dump(data))


@pytest.mark.parametrize("tier", ["T", "H"])
def test_a_tier_without_approvers_keeps_those_of_the_specification(tier: str) -> None:
    """An empty list opened a review nobody could decide; it never means "no review"."""
    data = _midsize_data()
    data["review_matrix"] = {tier: {"approver_roles": [], "sla_working_days": 7}}
    requirement = parse_preset(_dump(data)).review_requirement(RiskTier(tier))
    assert requirement.approver_roles == DEFAULT_REVIEW_MATRIX[RiskTier(tier)].approver_roles
    assert requirement.approver_roles and requirement.sla_working_days == 7
