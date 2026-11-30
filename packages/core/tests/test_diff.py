"""Capability diff sensitivity and auto-promotion sampling (spec section 6.3)."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.diff import (
    CapabilityDiff,
    ChangeKind,
    ChangeOp,
    ReleaseSnapshot,
    capability_diff,
    promotion_decision,
)
from papaia_studio_core.manifest import Manifest
from papaia_studio_core.presets import Preset
from papaia_studio_core.risk import RiskTier

SEARCH = {
    "kind": "tool",
    "connector": "paperless",
    "tools": ["search_documents"],
    "constraints": {"tag": {"in": ["a"]}},
}
STORE = {"tables": [{"name": "requests", "columns": [{"name": "title", "type": "text"}]}]}
LLM = {"kind": "llm", "models": ["default"], "with_data": True}


@pytest.fixture
def base(make_manifest: Any) -> Manifest:
    result: Manifest = make_manifest(
        [SEARCH, LLM, {"kind": "store", "tables": ["requests"]}],
        reach="team",
        spec={"store": STORE, "llm": {"system_prompts": ["prompts/a.md"]}},
    )
    return result


def _snap(manifest: Manifest, **kwargs: Any) -> ReleaseSnapshot:
    defaults: dict[str, Any] = {
        "prompt_digests": {"prompts/a.md": "h1"},
        "dependencies": {"chart-lib": "1.0.0 sha512-x"},
        "store_form_fields": frozenset({"requests.title"}),
    }
    defaults.update(kwargs)
    return ReleaseSnapshot(manifest=manifest, **defaults)


def _diff(old: ReleaseSnapshot, new: ReleaseSnapshot, catalog: CatalogView) -> CapabilityDiff:
    return capability_diff(old, new, catalog=catalog)


def test_identical_releases_have_empty_diff(base: Manifest, catalog: CatalogView) -> None:
    diff = _diff(_snap(base), _snap(base), catalog)
    assert diff.changes == ()
    assert not diff.requires_review
    assert diff.max_tier is RiskTier.G


def test_cosmetic_metadata_change_is_not_a_capability_change(
    base: Manifest, catalog: CatalogView
) -> None:
    renamed = base.model_copy(
        update={
            "metadata": base.metadata.model_copy(update={"name": "New name", "description": "x"})
        }
    )
    assert not _diff(_snap(base), _snap(renamed), catalog).requires_review


def test_prompt_change(base: Manifest, catalog: CatalogView) -> None:
    diff = _diff(_snap(base), _snap(base, prompt_digests={"prompts/a.md": "h2"}), catalog)
    (change,) = diff.changes
    assert change.kind is ChangeKind.SYSTEM_PROMPT and change.op is ChangeOp.CHANGED
    assert change.tier is RiskTier.H  # LLM gets data, so prompts steer data processing


def test_prompt_change_without_data_is_team_tier(make_manifest: Any, catalog: CatalogView) -> None:
    manifest = make_manifest([{"kind": "llm", "models": ["default"]}])
    diff = _diff(
        _snap(manifest),
        _snap(manifest, prompt_digests={"prompts/a.md": "h2", "prompts/b.md": "h3"}),
        catalog,
    )
    assert {c.op for c in diff.changes} == {ChangeOp.CHANGED, ChangeOp.ADDED}
    assert diff.max_tier is RiskTier.T


def test_dependency_change(base: Manifest, catalog: CatalogView) -> None:
    diff = _diff(
        _snap(base),
        _snap(base, dependencies={"chart-lib": "1.0.1 sha512-y", "new-lib": "2.0.0"}),
        catalog,
    )
    kinds = {(c.kind, c.op, c.subject) for c in diff.changes}
    assert (ChangeKind.DEPENDENCY, ChangeOp.CHANGED, "chart-lib") in kinds
    assert (ChangeKind.DEPENDENCY, ChangeOp.ADDED, "new-lib") in kinds
    removed = _diff(_snap(base), _snap(base, dependencies={}), catalog)
    assert removed.changes[0].op is ChangeOp.REMOVED and removed.requires_review


def test_new_store_column(base: Manifest, catalog: CatalogView, make_manifest: Any) -> None:
    store = {
        "tables": [
            {
                "name": "requests",
                "columns": [
                    {"name": "title", "type": "text"},
                    {"name": "requester", "type": "principal", "personal": True},
                ],
            }
        ]
    }
    new = make_manifest(
        [SEARCH, LLM, {"kind": "store", "tables": ["requests"]}],
        reach="team",
        spec={"store": store, "llm": {"system_prompts": ["prompts/a.md"]}},
    )
    diff = _diff(_snap(base), _snap(new), catalog)
    (change,) = diff.changes
    assert (change.kind, change.op, change.subject) == (
        ChangeKind.STORE_COLUMN,
        ChangeOp.ADDED,
        "requests.requester",
    )
    assert change.tier is RiskTier.H


def test_store_table_and_column_changes(make_manifest: Any, catalog: CatalogView) -> None:
    old = make_manifest([], spec={"store": STORE})
    changed_type = make_manifest(
        [],
        spec={
            "store": {
                "tables": [{"name": "requests", "columns": [{"name": "title", "type": "json"}]}]
            }
        },
    )
    assert _diff(_snap(old), _snap(changed_type), catalog).changes[0].op is ChangeOp.CHANGED
    reclassified = make_manifest(
        [],
        spec={
            "store": {
                "tables": [
                    {
                        "name": "requests",
                        "class": "employee",
                        "columns": [{"name": "title", "type": "text"}],
                    }
                ]
            }
        },
    )
    diff = _diff(_snap(old), _snap(reclassified), catalog)
    assert diff.max_tier is RiskTier.K
    assert {c.kind for c in diff.changes} == {ChangeKind.STORE_TABLE, ChangeKind.STORE_COLUMN}
    dropped_col = make_manifest(
        [],
        spec={
            "store": {
                "tables": [{"name": "requests", "columns": [{"name": "other", "type": "text"}]}]
            }
        },
    )
    ops = {(c.op, c.subject) for c in _diff(_snap(old), _snap(dropped_col), catalog).changes}
    assert (ChangeOp.REMOVED, "requests.title") in ops and (ChangeOp.ADDED, "requests.other") in ops
    no_store = make_manifest([])
    removed = _diff(_snap(old), _snap(no_store), catalog).changes
    assert removed[0].kind is ChangeKind.STORE_TABLE and removed[0].op is ChangeOp.REMOVED
    added = _diff(_snap(no_store), _snap(old), catalog).changes
    assert added[0].kind is ChangeKind.STORE_TABLE and added[0].op is ChangeOp.ADDED


@pytest.mark.parametrize(
    ("old_reach", "new_reach", "tier"),
    [
        ("private", "team", RiskTier.T),
        ("team", "org", RiskTier.H),
        ("org", "team", RiskTier.G),
        ("private", "testgroup", RiskTier.G),
    ],
)
def test_reach_changes(
    old_reach: str, new_reach: str, tier: RiskTier, make_manifest: Any, catalog: CatalogView
) -> None:
    diff = _diff(
        _snap(make_manifest([], reach=old_reach)),
        _snap(make_manifest([], reach=new_reach)),
        catalog,
    )
    (change,) = diff.changes
    assert change.kind is ChangeKind.VISIBILITY and change.tier is tier
    assert diff.requires_review


def test_group_and_user_changes(make_manifest: Any, catalog: CatalogView) -> None:
    old = make_manifest([], spec={"visibility": {"reach": "team", "groups": ["a"]}})
    wider = make_manifest([], spec={"visibility": {"reach": "team", "groups": ["a", "b"]}})
    narrower = make_manifest([], spec={"visibility": {"reach": "team", "groups": []}})
    assert _diff(_snap(old), _snap(wider), catalog).max_tier is RiskTier.T
    assert _diff(_snap(old), _snap(narrower), catalog).max_tier is RiskTier.G
    t1 = make_manifest([], spec={"visibility": {"reach": "testgroup", "users": ["a"]}})
    t2 = make_manifest([], spec={"visibility": {"reach": "testgroup", "users": ["a", "b"]}})
    (change,) = _diff(_snap(t1), _snap(t2), catalog).changes
    assert change.subject == "users" and change.after == "2"


@pytest.mark.parametrize(
    ("reach", "tier"),
    [("team", RiskTier.T), ("department", RiskTier.T), ("private", RiskTier.G)],
)
def test_team_change_is_a_visibility_change(
    reach: str, tier: RiskTier, make_manifest: Any, catalog: CatalogView
) -> None:
    """Moving an app to another team moves its audience and its reviewers (ADR-0060)."""
    old = make_manifest([], reach=reach, metadata={"team": "controlling"})
    new = make_manifest([], reach=reach, metadata={"team": "purchasing"})
    (change,) = _diff(_snap(old), _snap(new), catalog).changes
    assert change.kind is ChangeKind.VISIBILITY and change.subject == "team"
    assert (change.before, change.after, change.tier) == ("controlling", "purchasing", tier)


def test_permission_and_constraint_changes(
    base: Manifest, make_manifest: Any, catalog: CatalogView
) -> None:
    looser = make_manifest(
        [
            {**SEARCH, "constraints": {"tag": {"in": ["a", "hr"]}}},
            LLM,
            {"kind": "store", "tables": ["requests"]},
        ],
        reach="team",
        spec={"store": STORE, "llm": {"system_prompts": ["prompts/a.md"]}},
    )
    (change,) = _diff(_snap(base), _snap(looser), catalog).changes
    assert change.kind is ChangeKind.CONSTRAINT
    more = make_manifest(
        [
            SEARCH,
            LLM,
            {"kind": "store", "tables": ["requests"]},
            {"kind": "tool", "connector": "crm", "tools": ["customers"]},
            {"kind": "egress", "channel": "mail", "targets": ["boss"]},
        ],
        reach="team",
        spec={"store": STORE, "llm": {"system_prompts": ["prompts/a.md"]}},
    )
    diff = _diff(_snap(base), _snap(more), catalog)
    kinds = {(c.kind, c.subject, c.tier) for c in diff.changes}
    assert (ChangeKind.PERMISSION, "tool:crm/customers:read", RiskTier.H) in kinds
    assert (ChangeKind.EGRESS_TARGET, "egress:mail/boss", RiskTier.H) in kinds
    back = _diff(_snap(more), _snap(base), catalog)
    assert {c.op for c in back.changes} == {ChangeOp.REMOVED} and back.max_tier is RiskTier.G


def test_unknown_class_without_catalog_is_critical(base: Manifest, make_manifest: Any) -> None:
    more = make_manifest([SEARCH, {"kind": "tool", "connector": "crm", "tools": ["contacts"]}])
    diff = capability_diff(_snap(base), _snap(more))
    assert diff.max_tier is RiskTier.K


def test_view_params_change(make_manifest: Any, catalog: CatalogView) -> None:
    old = make_manifest(
        [
            {
                "kind": "view",
                "view": "open-orders",
                "params": {"region": {"from_claim": "department"}},
            }
        ]
    )
    new = make_manifest(
        [{"kind": "view", "view": "open-orders", "params": {"region": {"value": "all"}}}]
    )
    (change,) = _diff(_snap(old), _snap(new), catalog).changes
    assert change.kind is ChangeKind.VIEW_PARAMS


def test_llm_tool_use_and_governance(make_manifest: Any, catalog: CatalogView) -> None:
    write = {"kind": "tool", "connector": "paperless", "tools": ["tag_document"], "access": "write"}
    old = make_manifest([{"kind": "llm", "models": ["default"]}, write])
    new = make_manifest([{"kind": "llm", "models": ["default"], "tool_use": True}, write])
    (change,) = _diff(_snap(old), _snap(new), catalog).changes
    assert change.kind is ChangeKind.LLM_TOOL_USE and change.tier is RiskTier.K
    no_write_old = make_manifest([{"kind": "llm", "models": ["default"]}])
    no_write_new = make_manifest([{"kind": "llm", "models": ["default"], "tool_use": True}])
    assert _diff(_snap(no_write_old), _snap(no_write_new), catalog).max_tier is RiskTier.H
    assert _diff(_snap(no_write_new), _snap(no_write_old), catalog).max_tier is RiskTier.G
    rr = make_manifest(
        [], metadata={"report_relevant": True, "purpose_category": "x", "retention_days": 5}
    )
    diff = _diff(_snap(make_manifest([])), _snap(rr), catalog)
    assert {c.subject for c in diff.changes} == {
        "report_relevant",
        "purpose_category",
        "retention_days",
    }
    assert diff.max_tier is RiskTier.K
    assert _diff(_snap(rr), _snap(make_manifest([])), catalog).changes[0].tier is RiskTier.G


def test_form_fields(base: Manifest, catalog: CatalogView) -> None:
    diff = _diff(
        _snap(base), _snap(base, store_form_fields=frozenset({"requests.amount"})), catalog
    )
    assert {(c.op, c.subject) for c in diff.changes} == {
        (ChangeOp.ADDED, "requests.amount"),
        (ChangeOp.REMOVED, "requests.title"),
    }


def test_first_release_against_nothing(make_manifest: Any, catalog: CatalogView) -> None:
    manifest = make_manifest(
        [SEARCH, {"kind": "store", "tables": ["requests"]}],
        reach="org",
        spec={"store": STORE},
        metadata={"report_relevant": True},
    )
    diff = capability_diff(None, _snap(manifest), catalog=catalog)
    kinds = {c.kind for c in diff.changes}
    assert {
        ChangeKind.PERMISSION,
        ChangeKind.STORE_TABLE,
        ChangeKind.VISIBILITY,
        ChangeKind.GOVERNANCE,
    } <= kinds
    assert diff.max_tier is RiskTier.K
    private = capability_diff(None, ReleaseSnapshot(make_manifest([])), catalog=catalog)
    assert not private.requires_review


def test_promotion_sampling_is_deterministic(preset: Preset) -> None:
    empty = CapabilityDiff(())
    decisions = [
        promotion_decision(empty, preset, release_digest=f"d{i}", report_relevant=False)
        for i in range(400)
    ]
    sampled = sum(d.sampled_for_review for d in decisions)
    assert 15 <= sampled <= 70  # around 10 %
    assert all(d.auto_promote for d in decisions)
    again = promotion_decision(empty, preset, release_digest="d1", report_relevant=False)
    assert again == decisions[1]
    always = promotion_decision(empty, preset, release_digest="d1", report_relevant=True)
    assert always.sampled_for_review and always.auto_promote


def test_non_empty_diff_never_auto_promotes(
    base: Manifest, catalog: CatalogView, preset: Preset
) -> None:
    diff = _diff(_snap(base), _snap(base, dependencies={}), catalog)
    decision = promotion_decision(diff, preset, release_digest="x", report_relevant=False)
    assert not decision.auto_promote and not decision.sampled_for_review


def test_a_new_write_action_is_a_permission_change_that_needs_review(
    base: Manifest, make_manifest: Any, catalog: CatalogView, preset: Preset
) -> None:
    """STU-03-A4: adding a writing function to a released app needs a new review."""
    with_write = make_manifest(
        [
            SEARCH,
            LLM,
            {"kind": "store", "tables": ["requests"]},
            {"kind": "tool", "connector": "paperless", "tools": ["add_note"], "access": "write"},
        ],
        reach="team",
        spec={"store": STORE, "llm": {"system_prompts": ["prompts/a.md"]}},
    )
    diff = _diff(_snap(base), _snap(with_write), catalog)
    (change,) = diff.changes
    assert change.kind is ChangeKind.PERMISSION and change.op is ChangeOp.ADDED
    assert change.subject == "tool:paperless/add_note:write"
    assert diff.requires_review
    decision = promotion_decision(diff, preset, release_digest="sha256:x", report_relevant=False)
    assert not decision.auto_promote
