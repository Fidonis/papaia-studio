"""Release 0.2 rules in the core: presets (M9), policy 5a-5c, audit relevance,
document classification (S4), connector checks (M4/KM-4) and KM-6."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, get_args

import pytest

from papaia_studio_core.catalog import (
    CatalogView,
    ConfigError,
    ConnectorEntry,
    DocumentClassification,
    IdentityMode,
    LlmLocation,
    ToolEntry,
    ViewEntry,
    check_connector_spec,
    passthrough_target_refused,
)
from papaia_studio_core.checks import Bundle, run_checks
from papaia_studio_core.checks.findings import CheckCode
from papaia_studio_core.checks.pipeline import CheckConfig
from papaia_studio_core.classes import DataClass
from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.diff import ChangeKind, ReleaseSnapshot, capability_diff
from papaia_studio_core.knowledge import CLASS_MAPPING, map_model_location
from papaia_studio_core.manifest import Manifest
from papaia_studio_core.messages import message_keys
from papaia_studio_core.policy import CallRequest, ReleaseContext, evaluate
from papaia_studio_core.presets import (
    BUILTIN_PRESETS,
    FLOOR_FIELDS,
    PROFILE_PRESETS,
    Preset,
    PresetError,
    SizeProfile,
    field_metadata,
    load_preset,
    preset_for_profile,
    validate_preset_document,
)
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import RiskTier
from papaia_studio_core.scopes import Scope, scopes_from_manifest

REPO = Path(__file__).resolve().parents[3]

# ---------------------------------------------------------------------------
# Presets (M9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", BUILTIN_PRESETS)
def test_every_builtin_preset_loads(name: str) -> None:
    assert isinstance(load_preset(name), Preset)


@pytest.mark.parametrize(
    ("profile", "council", "expected"),
    [
        ("small", False, "small"),
        ("small", True, "small"),
        ("professional", False, "professional"),
        ("professional", True, "professional"),
        ("midsize", False, "midsize"),
        ("midsize", True, "codetermined"),
        ("large", False, "large"),
        ("large", True, "large"),
    ],
)
def test_preset_for_profile(profile: SizeProfile, council: bool, expected: str) -> None:
    assert preset_for_profile(profile, works_council_present=council) == expected
    assert load_preset(expected).size_profile in {profile, "midsize"}


def test_preset_for_unknown_profile() -> None:
    with pytest.raises(PresetError):
        preset_for_profile("huge", works_council_present=False)  # type: ignore[arg-type]


def test_profile_table_covers_all_profiles() -> None:
    assert set(PROFILE_PRESETS) == set(get_args(SizeProfile))


def test_small_blocks_critical_apps_and_others_do_not() -> None:
    small = load_preset("small")
    assert small.tier_blocked(RiskTier.K)
    assert not small.tier_blocked(RiskTier.H)
    assert not load_preset("large").tier_blocked(RiskTier.K)
    assert not small.works_council_enabled
    assert load_preset("codetermined").works_council_enabled


def _midsize() -> dict[str, Any]:
    return load_preset("midsize").model_dump(mode="json", by_alias=True)


FLOOR_VIOLATIONS: list[tuple[str, Any]] = [
    ("llm_routing", lambda d: d["llm_routing"].pop("special")),
    ("export_rules", lambda d: d["export_rules"].pop("special")),
    ("testgroup_max", lambda d: d.update(testgroup_max=5, reach_review_threshold=3)),
    (
        "review_matrix",
        lambda d: d["review_matrix"].update(
            K={"approver_roles": ["data_owner"], "sla_working_days": 5}
        ),
    ),
    ("k_min", lambda d: d.update(k_min=1)),
    ("role_minimums", lambda d: d.update(role_minimums={"platform_admin": 0, "killswitch": 1})),
    ("recertification_months", lambda d: d["recertification_months"].update(K=None)),
    ("ui_hidden_areas", lambda d: d.update(ui_hidden_areas=["kill_switch"])),
    ("service_view_max_class", lambda d: d.update(service_view_max_class="special")),
    ("offline_max_class", lambda d: d.update(offline_max_class="personal")),
    ("kiosk_max_idle_seconds", lambda d: d.update(kiosk_max_idle_seconds=5)),
    ("kiosk_max_idle_seconds", lambda d: d.update(kiosk_max_idle_seconds=3600)),
    ("mail_external_max_class", lambda d: d.update(mail_external_max_class="personal")),
    # RT-10 (third review round): workflow and webhook sinks have a class floor too.
    ("egress_max_class", lambda d: d.update(egress_max_class="special")),
    ("egress_max_class", lambda d: d.update(egress_max_class="professional_secret")),
    (
        "works_council.objection_period_days",
        lambda d: d["works_council"].update(enabled=True, objection_period_days=3),
    ),
]


@pytest.mark.parametrize(("field", "mutate"), FLOOR_VIOLATIONS)
def test_each_floor_is_enforced(field: str, mutate: Any) -> None:
    data = _midsize()
    mutate(data)
    preset, issues = validate_preset_document(data)
    assert preset is None
    assert any(i.field == field and i.code == f"preset.floor.{field}" for i in issues), issues
    assert all(i.message_key in message_keys() for i in issues)


def test_floor_fields_have_messages() -> None:
    keys = message_keys()
    for field in FLOOR_FIELDS:
        assert f"preset.floor.{field}" in keys


def test_field_metadata_covers_every_preset_field() -> None:
    names = {m.name for m in field_metadata()}
    assert names == set(Preset.model_fields)
    keys = message_keys()
    for meta in field_metadata():
        assert meta.help_key in keys
        assert meta.floor_key is None or meta.floor_key in keys


def test_field_metadata_carries_the_validator_bounds() -> None:
    metas = {m.name: m for m in field_metadata()}
    assert (metas["k_min"].minimum, metas["k_min"].maximum) == (5, 1000)
    assert (metas["kiosk_max_idle_seconds"].minimum, metas["kiosk_max_idle_seconds"].maximum) == (
        30,
        600,
    )
    assert metas["review_sample_rate"].maximum == 1
    assert metas["offline_max_class"].ceiling == "internal"
    assert metas["service_view_max_class"].ceiling == "confidential"
    assert metas["mail_external_max_class"].ceiling == "partner_contact"
    assert metas["name"].minimum is None and metas["name"].ceiling is None


# ---------------------------------------------------------------------------
# Checks: risk.tier_blocked, device findings
# ---------------------------------------------------------------------------

BASE = """apiVersion: papaia-studio/v1
kind: App
metadata: {slug: field-app, name: Field app, team: ops, purpose: Inspections, retention_days: 30}
spec:
  visibility: {reach: team}
"""


def _codes(text: str, preset: str = "midsize") -> set[CheckCode]:
    bundle = Bundle.from_mapping({"papaia-studio.yaml": text, "index.html": "<p>x</p>"})
    report = run_checks(bundle, CheckConfig(preset=load_preset(preset)))
    return {f.code for f in report.findings if f.severity.value == "block"}


def test_tier_blocked_by_small_profile() -> None:
    text = BASE + "  permissions:\n    - {kind: media, capture: [photo], class: employee}\n"
    assert CheckCode.RISK_TIER_BLOCKED in _codes(text, "small")
    assert CheckCode.RISK_TIER_BLOCKED not in _codes(text, "midsize")


def test_media_class_missing_blocks() -> None:
    text = BASE + "  permissions:\n    - {kind: media, capture: [photo]}\n"
    assert CheckCode.MANIFEST_MEDIA_CLASS_MISSING in _codes(text)


def test_offline_table_above_preset_class_blocks() -> None:
    text = BASE + (
        "  store:\n    tables:\n"
        "      - {name: notes, class: personal, columns: [{name: t, type: text}]}\n"
        "  offline: {tables: [notes]}\n"
        "  permissions:\n    - {kind: store, tables: [notes]}\n"
    )
    assert CheckCode.MANIFEST_OFFLINE_CLASS_TOO_HIGH in _codes(text)
    assert CheckCode.MANIFEST_OFFLINE_CLASS_TOO_HIGH not in _codes(
        text.replace("personal", "internal")
    )


# ---------------------------------------------------------------------------
# Policy 5a-5c
# ---------------------------------------------------------------------------


def _release(manifest: Manifest) -> ReleaseContext:
    return ReleaseContext(
        tenant="acme",
        app_id="app-1",
        release_id="rel-1",
        manifest=manifest,
        approved_scopes=scopes_from_manifest(manifest),
        reviewed=True,
        author=Principal(sub="u-author", tenant="acme"),
    )


USER = Principal(sub="u-user", tenant="acme", groups=frozenset({"board"}))


def _catalog(mode: IdentityMode) -> CatalogView:
    return CatalogView.of(
        [ConnectorEntry.of("docs", [ToolEntry("search", DataClass.INTERNAL)])],
        [
            ViewEntry("minutes", DataClass.CONFIDENTIAL, identity_mode=mode),
            ViewEntry("orders", DataClass.INTERNAL, identity_mode=mode),
        ],
    )


@pytest.mark.parametrize(
    ("preset_name", "mode", "denied"),
    [
        ("small", IdentityMode.SERVICE, True),
        ("small", IdentityMode.USER_CONTEXT, False),
        ("small", IdentityMode.USER_TOKEN, False),
        ("midsize", IdentityMode.SERVICE, False),
    ],
)
def test_service_view_class_cap(
    make_manifest: Any, now: datetime, preset_name: str, mode: IdentityMode, denied: bool
) -> None:
    manifest = make_manifest([{"kind": "view", "view": "minutes"}], reach="team")
    decision = evaluate(
        USER,
        _release(manifest),
        _catalog(mode),
        CallRequest(Scope.view("minutes")),
        load_preset(preset_name),
        now=now,
    )
    assert (decision.reason_code is ReasonCode.SERVICE_VIEW_CLASS) is denied


STORE = {
    "tables": [{"name": "notes", "class": "internal", "columns": [{"name": "t", "type": "text"}]}]
}


@pytest.fixture
def offline_manifest(make_manifest: Any) -> Manifest:
    result: Manifest = make_manifest(
        [
            {"kind": "store", "tables": ["notes"]},
            {"kind": "egress", "channel": "workflow", "targets": ["n8n:approve"]},
        ],
        reach="team",
        spec={"store": STORE, "offline": {"tables": ["notes"]}},
        metadata={"retention_days": 30},
    )
    return result


def _decide(manifest: Manifest, call: CallRequest, now: datetime, **kwargs: Any) -> Any:
    return evaluate(
        USER,
        _release(manifest),
        _catalog(IdentityMode.SERVICE),
        call,
        load_preset(),
        now=now,
        **kwargs,
    )


def test_kiosk_refuses_egress_and_offline(offline_manifest: Manifest, now: datetime) -> None:
    egress = CallRequest(Scope.egress("workflow", "n8n:approve"))
    assert _decide(offline_manifest, egress, now).allow
    kiosk = _decide(offline_manifest, egress, now, session_kind="kiosk")
    assert kiosk.reason_code is ReasonCode.KIOSK_NOT_ALLOWED
    offline = CallRequest(Scope.store("notes"), offline=True)
    assert _decide(offline_manifest, offline, now, session_kind="kiosk").reason_code is (
        ReasonCode.KIOSK_NOT_ALLOWED
    )
    assert _decide(
        offline_manifest, CallRequest(Scope.store("notes")), now, session_kind="kiosk"
    ).allow


def test_offline_inserts(offline_manifest: Manifest, make_manifest: Any, now: datetime) -> None:
    assert _decide(offline_manifest, CallRequest(Scope.store("notes"), offline=True), now).allow
    online_only = make_manifest(
        [{"kind": "store", "tables": ["notes"]}],
        reach="team",
        spec={"store": STORE},
        metadata={"retention_days": 30},
    )
    refused = _decide(online_only, CallRequest(Scope.store("notes"), offline=True), now)
    assert refused.reason_code is ReasonCode.OFFLINE_NOT_ALLOWED
    not_store = _decide(
        offline_manifest, CallRequest(Scope.egress("workflow", "n8n:approve"), offline=True), now
    )
    assert not_store.reason_code is ReasonCode.OFFLINE_NOT_ALLOWED


# ---------------------------------------------------------------------------
# Audit relevance (S11)
# ---------------------------------------------------------------------------


def test_audit_relevant_diff(make_manifest: Any) -> None:
    flagged = make_manifest([], metadata={"audit_relevant": True})
    old = ReleaseSnapshot(flagged, bundle_digest="a")
    same = capability_diff(old, ReleaseSnapshot(flagged, bundle_digest="a"))
    assert not same.requires_review
    changed = capability_diff(old, ReleaseSnapshot(flagged, bundle_digest="b"))
    assert [c.kind for c in changed.changes] == [ChangeKind.AUDIT_RELEVANT]
    assert changed.changes[0].tier is RiskTier.T
    unflagged = make_manifest([])
    plain = capability_diff(
        ReleaseSnapshot(unflagged, bundle_digest="a"), ReleaseSnapshot(unflagged, bundle_digest="b")
    )
    assert not plain.requires_review
    forced = capability_diff(
        ReleaseSnapshot(unflagged, bundle_digest="a"),
        ReleaseSnapshot(unflagged, bundle_digest="b"),
        force_review=True,
    )
    assert forced.requires_review
    toggled = capability_diff(ReleaseSnapshot(unflagged, bundle_digest="a"), old)
    assert toggled.requires_review


# ---------------------------------------------------------------------------
# Document classification (S4) and connector checks (M4, KM-4)
# ---------------------------------------------------------------------------

DOC_RULES: dict[str, Any] = {
    "tools": ["search"],
    "attribute": "tags",
    "rules": [
        {"match": "HR", "class": "employee"},
        {"match": "board", "class": "confidential"},
    ],
}


def test_document_classification_raises_per_item() -> None:
    rules = DocumentClassification.model_validate(DOC_RULES)
    result = rules.classify_result(
        {"results": [{"tags": ["hr"]}, {"tags": [{"name": "misc"}]}, {"tags": "Board"}]},
        DataClass.INTERNAL,
    )
    assert result.item_classes == (DataClass.EMPLOYEE, DataClass.INTERNAL, DataClass.CONFIDENTIAL)
    assert result.result_class is DataClass.CONFIDENTIAL
    assert not result.unreadable
    assert rules.applies_to("search") and not rules.applies_to("other")


def test_unreadable_results_never_lower_the_class() -> None:
    rules = DocumentClassification.model_validate(DOC_RULES)
    missing = rules.classify_result({"results": [{"title": "x"}]}, DataClass.INTERNAL)
    assert missing.unreadable and missing.result_class is DataClass.CONFIDENTIAL
    broken = rules.classify_result("not json", DataClass.SPECIAL)
    assert broken.unreadable and broken.result_class is DataClass.SPECIAL


def test_document_classification_validation() -> None:
    with pytest.raises(ValueError, match="unique"):
        DocumentClassification.model_validate({**DOC_RULES, "tools": ["a", "a"]})
    with pytest.raises(ValueError):
        DocumentClassification.model_validate({**DOC_RULES, "rules": []})


@pytest.mark.parametrize(
    ("spec", "code"),
    [
        ({"collections": ["x"]}, "connector.collections_removed"),
        ({"knowledge_source": "Not An Id!"}, "connector.knowledge_source_invalid"),
        ({"context_assertion": "maybe"}, "connector.context_assertion_invalid"),
        (
            {"auth_mode": "legacy_passthrough", "url": "https://flow.corp.example/mcp/use"},
            "connector.passthrough_to_flow_refused",
        ),
        (
            {"auth_mode": "legacy_passthrough", "url": "https://flow.corp.example/x/MCP/admin/"},
            "connector.passthrough_to_flow_refused",
        ),
        ({"document_classification": {"tools": []}}, "connector.document_classification_invalid"),
    ],
)
def test_connector_spec_refusals(spec: dict[str, Any], code: str) -> None:
    with pytest.raises(ConfigError) as info:
        check_connector_spec(spec)
    assert info.value.code == code
    assert code in message_keys()


def test_connector_spec_accepts_new_fields() -> None:
    check_connector_spec(
        {
            "knowledge_source": "dms-main",
            "context_assertion": "off",
            "document_classification": DOC_RULES,
        }
    )
    entry = ConnectorEntry.of(
        "docs",
        [ToolEntry("search", DataClass.INTERNAL)],
        knowledge_source="dms-main",
        document_classification=DocumentClassification.model_validate(DOC_RULES),
    )
    assert entry.knowledge_source == "dms-main"
    assert replace(entry, context_assertion="off").context_assertion == "off"


# ---------------------------------------------------------------------------
# Knowledge map vocabulary (KM-6)
# ---------------------------------------------------------------------------


def test_class_mapping_covers_every_class() -> None:
    assert set(CLASS_MAPPING) == set(DataClass)


def test_class_mapping_matches_governance_doc() -> None:
    doc = REPO / "docs" / "governance" / "knowledge-map.md"
    if not doc.exists():
        pytest.skip("docs/governance/knowledge-map.md is not part of this checkout")
    text = doc.read_text(encoding="utf-8")
    for data_class, (classification, personal) in CLASS_MAPPING.items():
        row = re.compile(
            rf"\|\s*`?{data_class.value}`?\s*\|\s*`?{classification}`?\s*\|\s*`?{personal}`?\s*\|"
        )
        assert row.search(text), f"row for {data_class.value} missing or different"


def test_model_location_mapping() -> None:
    assert map_model_location(LlmLocation.LOCAL, processor_agreement=False) == "local"
    assert map_model_location(LlmLocation.EU, processor_agreement=False) == "eu_hosted"
    assert map_model_location(LlmLocation.THIRD_COUNTRY, processor_agreement=True) == (
        "third_country_contracted"
    )
    assert (
        map_model_location(LlmLocation.THIRD_COUNTRY, processor_agreement=False) == "third_country"
    )


def test_items_per_tool_mapping() -> None:
    """ADR-0046: one document at the top level for some tools, a list for others."""
    rules = DocumentClassification.model_validate(
        {
            **DOC_RULES,
            "tools": ["search", "get"],
            "attribute": "tag_names",
            "items": {"search": "results", "get": ""},
        }
    )
    single = rules.classify_result({"tag_names": ["HR"]}, DataClass.INTERNAL, tool="get")
    assert single.item_classes == (DataClass.EMPLOYEE,)
    listed = rules.classify_result(
        {"results": [{"tag_names": []}]}, DataClass.INTERNAL, tool="search"
    )
    assert listed.item_classes == (DataClass.INTERNAL,)
    assert rules.items_key(None) == "results"
    with pytest.raises(ValueError, match="exactly the listed tools"):
        DocumentClassification.model_validate({**DOC_RULES, "items": {"other": ""}})


@pytest.mark.parametrize(
    ("url", "refused"),
    [
        ("https://flow.corp.example/mcp/use", True),
        ("https://flow.corp.example/mcp/admin", True),
        ("https://flow.corp.example/base/mcp/use/", True),
        ("https://flow.corp.example/mcp/use?x=1", True),
        ("https://flow.corp.example/mcp", False),
        ("https://wiki.corp.example/mcp/user", False),
        ("https://docs.corp.example/mcp/use-cases", False),
    ],
)
def test_passthrough_target_refused(url: str, *, refused: bool) -> None:
    assert passthrough_target_refused(url) is refused


def test_flow_paths_are_fine_with_token_exchange() -> None:
    check_connector_spec(
        {"auth_mode": "token_exchange", "url": "https://flow.corp.example/mcp/use"}
    )
