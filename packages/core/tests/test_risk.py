"""Risk classification: one table row per trigger of spec section 6.2."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.classes import DataClass
from papaia_studio_core.presets import Preset, load_preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import (
    ApproverRole,
    RiskTier,
    TriggerCode,
    WorksCouncilRoute,
    class_tier,
    classify,
    max_tier,
    scope_tier,
)
from papaia_studio_core.scopes import Scope, scopes_from_manifest

AUTHOR = Principal(sub="u-author", tenant="acme", groups=frozenset({"sales", "legal", "hr"}))

T_PAPERLESS = {"kind": "tool", "connector": "paperless", "tools": ["search_documents"]}
STORE_INTERNAL = {"tables": [{"name": "notes", "columns": [{"name": "text", "type": "text"}]}]}
STORE_PERSONAL = {
    "tables": [
        {"name": "notes", "columns": [{"name": "who", "type": "principal", "personal": True}]}
    ]
}

CASES: list[tuple[str, dict[str, Any], RiskTier, TriggerCode | None]] = [
    ("private internal", {"permissions": [T_PAPERLESS]}, RiskTier.G, None),
    (
        "store internal",
        {
            "permissions": [{"kind": "store", "tables": ["notes"]}],
            "spec": {"store": STORE_INTERNAL},
        },
        RiskTier.G,
        None,
    ),
    (
        "llm without data",
        {"permissions": [{"kind": "llm", "models": ["default"]}]},
        RiskTier.G,
        None,
    ),
    (
        "team reach",
        {"permissions": [T_PAPERLESS], "reach": "team"},
        RiskTier.T,
        TriggerCode.REACH_TEAM,
    ),
    (
        "department reach",
        {"permissions": [], "reach": "department"},
        RiskTier.T,
        TriggerCode.REACH_TEAM,
    ),
    (
        "partner contact",
        {"permissions": [{"kind": "tool", "connector": "crm", "tools": ["contacts"]}]},
        RiskTier.T,
        TriggerCode.CLASS_PARTNER_CONTACT,
    ),
    (
        "personal tool",
        {"permissions": [{"kind": "tool", "connector": "crm", "tools": ["customers"]}]},
        RiskTier.H,
        TriggerCode.CLASS_PERSONAL,
    ),
    (
        "personal store",
        {"permissions": [], "spec": {"store": STORE_PERSONAL}},
        RiskTier.H,
        TriggerCode.CLASS_PERSONAL,
    ),
    (
        "confidential",
        {"permissions": [{"kind": "tool", "connector": "crm", "tools": ["contracts"]}]},
        RiskTier.H,
        TriggerCode.CLASS_CONFIDENTIAL,
    ),
    (
        "write",
        {
            "permissions": [
                {
                    "kind": "tool",
                    "connector": "paperless",
                    "tools": ["tag_document"],
                    "access": "write",
                }
            ]
        },
        RiskTier.H,
        TriggerCode.WRITE_ACCESS,
    ),
    (
        "delete",
        {
            "permissions": [
                {
                    "kind": "tool",
                    "connector": "paperless",
                    "tools": ["delete_document"],
                    "access": "delete",
                }
            ]
        },
        RiskTier.H,
        TriggerCode.WRITE_ACCESS,
    ),
    (
        "egress",
        {"permissions": [{"kind": "egress", "channel": "mail", "targets": ["x"]}]},
        RiskTier.H,
        TriggerCode.EGRESS,
    ),
    (
        "llm with data",
        {"permissions": [{"kind": "llm", "models": ["default"], "with_data": True}]},
        RiskTier.H,
        TriggerCode.LLM_WITH_DATA,
    ),
    ("org reach", {"permissions": [], "reach": "org"}, RiskTier.H, TriggerCode.REACH_ORG),
    (
        "view beyond author",
        {"permissions": [{"kind": "view", "view": "board-minutes"}]},
        RiskTier.H,
        TriggerCode.BEYOND_AUTHOR_RIGHTS,
    ),
    (
        "legacy passthrough",
        {"permissions": [{"kind": "tool", "connector": "legacy", "tools": ["orders"]}]},
        RiskTier.H,
        TriggerCode.LEGACY_PASSTHROUGH,
    ),
    (
        "employee",
        {"permissions": [{"kind": "view", "view": "absence-stats"}]},
        RiskTier.K,
        TriggerCode.CLASS_EMPLOYEE,
    ),
    (
        "special",
        {"permissions": [{"kind": "tool", "connector": "hr", "tools": ["health"]}]},
        RiskTier.K,
        TriggerCode.CLASS_SPECIAL,
    ),
    (
        "professional secret",
        {"permissions": [{"kind": "tool", "connector": "casefiles", "tools": ["cases"]}]},
        RiskTier.K,
        TriggerCode.CLASS_PROFESSIONAL_SECRET,
    ),
    (
        "report relevant",
        {"permissions": [], "metadata": {"report_relevant": True}},
        RiskTier.K,
        TriggerCode.REPORT_RELEVANT,
    ),
    (
        "unknown tool",
        {"permissions": [{"kind": "tool", "connector": "nope", "tools": ["x"]}]},
        RiskTier.K,
        TriggerCode.UNKNOWN_RESOURCE,
    ),
    (
        "unknown view",
        {"permissions": [{"kind": "view", "view": "nope"}]},
        RiskTier.K,
        TriggerCode.UNKNOWN_RESOURCE,
    ),
    (
        "write-capable llm tools",
        {
            "permissions": [
                {"kind": "llm", "models": ["default"], "tool_use": True},
                {
                    "kind": "tool",
                    "connector": "paperless",
                    "tools": ["tag_document"],
                    "access": "write",
                },
            ]
        },
        RiskTier.K,
        TriggerCode.LLM_WRITE_TOOLS,
    ),
]


@pytest.mark.parametrize(("name", "params", "tier", "trigger"), CASES, ids=[c[0] for c in CASES])
def test_tier_triggers(  # noqa: PLR0917 - parametrized test
    name: str,
    params: dict[str, Any],
    tier: RiskTier,
    trigger: TriggerCode | None,
    make_manifest: Any,
    catalog: CatalogView,
    preset: Preset,
) -> None:
    manifest = make_manifest(
        params["permissions"],
        reach=params.get("reach", "private"),
        metadata=params.get("metadata"),
        spec=params.get("spec"),
    )
    author = AUTHOR if name != "view beyond author" else Principal(sub="u", tenant="acme")
    result = classify(manifest, catalog, author, preset=preset)
    assert result.tier is tier, result.triggers
    if trigger is None:
        assert result.triggers == ()
    else:
        assert trigger in result.trigger_codes
        assert max_tier(t.tier for t in result.triggers) is tier


def test_beyond_author_rights_for_tools(make_manifest: Any, catalog: CatalogView) -> None:
    manifest = make_manifest([{"kind": "tool", "connector": "crm", "tools": ["customers"]}])
    result = classify(manifest, catalog, Principal(sub="u", tenant="acme"))
    assert TriggerCode.BEYOND_AUTHOR_RIGHTS in result.trigger_codes


def test_reach_threshold(make_manifest: Any, catalog: CatalogView, preset: Preset) -> None:
    manifest = make_manifest([T_PAPERLESS], reach="team")
    assert classify(manifest, catalog, AUTHOR, preset=preset, audience_size=25).tier is RiskTier.T
    over = classify(manifest, catalog, AUTHOR, preset=preset, audience_size=26)
    assert over.tier is RiskTier.H
    assert TriggerCode.REACH_THRESHOLD in over.trigger_codes


def test_testgroup(make_manifest: Any, catalog: CatalogView, preset: Preset) -> None:
    small = make_manifest(
        [T_PAPERLESS],
        reach="testgroup",
        spec={"visibility": {"reach": "testgroup", "users": ["a", "b"]}},
    )
    assert classify(small, catalog, AUTHOR, preset=preset).tier is RiskTier.G
    users = [f"u{i}" for i in range(6)]
    big = make_manifest([T_PAPERLESS], spec={"visibility": {"reach": "testgroup", "users": users}})
    assert classify(big, catalog, AUTHOR, preset=preset).tier is RiskTier.T


def test_template_without_new_scopes_stays_green(make_manifest: Any, catalog: CatalogView) -> None:
    manifest = make_manifest([T_PAPERLESS], reach="team")
    template = scopes_from_manifest(manifest)
    assert classify(manifest, catalog, AUTHOR, template_scopes=template).tier is RiskTier.G
    extra = make_manifest([T_PAPERLESS, {"kind": "view", "view": "open-orders"}], reach="team")
    assert classify(extra, catalog, AUTHOR, template_scopes=template).tier is RiskTier.T
    org = make_manifest([T_PAPERLESS], reach="org")
    assert classify(org, catalog, AUTHOR, template_scopes=template).tier is RiskTier.H


def test_approver_roles_and_sla(make_manifest: Any, catalog: CatalogView, preset: Preset) -> None:
    team = classify(make_manifest([], reach="team"), catalog, AUTHOR, preset=preset)
    assert team.required_approver_roles == (ApproverRole.TEAM_REVIEWER,)
    assert team.sla_working_days == 2
    egress = classify(
        make_manifest([{"kind": "egress", "channel": "mail", "targets": ["x"]}]),
        catalog,
        AUTHOR,
        preset=preset,
    )
    assert egress.required_approver_roles == (ApproverRole.DATA_OWNER, ApproverRole.ISO)
    critical = classify(
        make_manifest([], metadata={"report_relevant": True}), catalog, AUTHOR, preset=preset
    )
    assert critical.required_approver_roles == (ApproverRole.DATA_OWNER, ApproverRole.DPO)
    assert critical.sla_working_days == 10
    green = classify(make_manifest([]), catalog, AUTHOR, preset=preset)
    assert green.required_approver_roles == () and green.data_class is DataClass.PUBLIC


def test_post_review_flag(make_manifest: Any, catalog: CatalogView) -> None:
    small = load_preset("small")
    assert classify(
        make_manifest([], reach="team"), catalog, AUTHOR, preset=small
    ).post_review_allowed
    critical = classify(
        make_manifest([], metadata={"report_relevant": True}), catalog, AUTHOR, preset=small
    )
    assert not critical.post_review_allowed


def _with_works_council(preset: Preset) -> Preset:
    council = preset.works_council.model_copy(update={"enabled": True})
    return preset.model_copy(update={"works_council": council})


@pytest.mark.parametrize(
    ("category", "with_data", "route"),
    [
        ("absence_statistics_aggregated", False, WorksCouncilRoute.INFO),
        ("absence_statistics_aggregated", True, WorksCouncilRoute.APPROVAL),
        ("workforce_planning", False, WorksCouncilRoute.APPROVAL),
        (None, False, WorksCouncilRoute.APPROVAL),
        ("employee_ranking", False, WorksCouncilRoute.FORBIDDEN),
    ],
)
def test_works_council_routes(
    category: str | None,
    with_data: bool,
    route: WorksCouncilRoute,
    make_manifest: Any,
    catalog: CatalogView,
) -> None:
    perms: list[dict[str, Any]] = [{"kind": "view", "view": "absence-stats"}]
    if with_data:
        perms.append({"kind": "llm", "models": ["local"], "with_data": True})
    metadata = {"purpose_category": category} if category else None
    # Works council routes need a preset with a works council (release 0.2:
    # the default ``midsize`` profile has none, see the next test).
    result = classify(
        make_manifest(perms, metadata=metadata),
        catalog,
        AUTHOR,
        preset=_with_works_council(load_preset("midsize")),
    )
    assert result.works_council is route
    assert result.blocked is (route is WorksCouncilRoute.FORBIDDEN)
    assert (ApproverRole.WORKS_COUNCIL in result.required_approver_roles) is (
        route is WorksCouncilRoute.APPROVAL
    )


def test_no_works_council_without_employee_data(make_manifest: Any, catalog: CatalogView) -> None:
    result = classify(make_manifest([T_PAPERLESS]), catalog, AUTHOR)
    assert result.works_council is WorksCouncilRoute.NOT_REQUIRED


def test_triggers_are_sorted_by_severity(make_manifest: Any, catalog: CatalogView) -> None:
    manifest = make_manifest(
        [
            {"kind": "view", "view": "absence-stats"},
            {"kind": "egress", "channel": "mail", "targets": ["x"]},
        ],
        reach="team",
    )
    tiers = [t.tier for t in classify(manifest, catalog, AUTHOR).triggers]
    assert tiers == sorted(tiers, reverse=True)


def test_scope_and_class_tiers(make_manifest: Any, catalog: CatalogView) -> None:
    manifest = make_manifest([], spec={"store": STORE_PERSONAL})
    assert scope_tier(Scope.tool("paperless", "search_documents"), catalog, None) is RiskTier.G
    assert scope_tier(Scope.tool("paperless", "search_documents"), None, None) is RiskTier.K
    assert scope_tier(Scope.store("notes"), None, manifest) is RiskTier.H
    assert scope_tier(Scope.egress("mail", "x"), None, None) is RiskTier.H
    assert scope_tier(Scope.export("csv"), None, None) is RiskTier.G
    assert class_tier(DataClass.INTERNAL) is RiskTier.G
    assert RiskTier.K > RiskTier.H >= RiskTier.H and RiskTier.G < RiskTier.T <= RiskTier.T
    with pytest.raises(TypeError):
        _ = RiskTier.G < "T"
    assert max_tier([]) is RiskTier.G


def test_default_preset_is_used(make_manifest: Any, catalog: CatalogView) -> None:
    assert classify(make_manifest([], reach="team"), catalog, AUTHOR).sla_working_days == 2


@pytest.mark.parametrize(
    ("category", "route"),
    [
        ("absence_statistics_aggregated", WorksCouncilRoute.NOT_REQUIRED),
        ("workforce_planning", WorksCouncilRoute.NOT_REQUIRED),
        (None, WorksCouncilRoute.NOT_REQUIRED),
        ("employee_ranking", WorksCouncilRoute.FORBIDDEN),
    ],
)
def test_without_a_works_council_no_approval_is_required_but_forbidden_stays_blocked(
    category: str | None, route: WorksCouncilRoute, make_manifest: Any, catalog: CatalogView
) -> None:
    """``works_council.enabled = false``: nobody could approve, so nothing waits for it."""
    metadata = {"purpose_category": category} if category else None
    result = classify(
        make_manifest([{"kind": "view", "view": "absence-stats"}], metadata=metadata),
        catalog,
        AUTHOR,
        preset=load_preset("midsize"),
    )
    assert result.works_council is route
    assert ApproverRole.WORKS_COUNCIL not in result.required_approver_roles
    assert result.blocked is (route is WorksCouncilRoute.FORBIDDEN)
