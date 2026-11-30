"""Queries offered to assistants (ADR-0072): manifest rules, scopes, risk, lint, diff."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from papaia_studio_core.catalog import CatalogView, ViewEntry
from papaia_studio_core.checks import Bundle
from papaia_studio_core.checks.findings import CheckCode, Severity
from papaia_studio_core.checks.manifest_lint import lint_manifest
from papaia_studio_core.classes import DataClass
from papaia_studio_core.diff import ChangeKind, ReleaseSnapshot, capability_diff
from papaia_studio_core.manifest import Manifest, ManifestError, manifest_from_mapping
from papaia_studio_core.presets import Preset, load_preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import RiskTier, TriggerCode, classify, scope_tier
from papaia_studio_core.scopes import Scope, ScopeError, parse_scope, scopes_from_manifest

AUTHOR = Principal(sub="author", tenant="t", groups=frozenset({"lager"}))
CATALOG = CatalogView.of(
    views=[ViewEntry("stock_by_article", DataClass.INTERNAL, frozenset({"lager"}))]
)


def _doc(queries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "visibility": {"reach": "team"},
        "permissions": [
            {
                "kind": "view",
                "view": "stock_by_article",
                "params": {"plant": {"from_claim": "plant"}},
            },
            {"kind": "store", "tables": ["defects"]},
        ],
        "store": {
            "tables": [
                {
                    "name": "defects",
                    "columns": [
                        {"name": "title", "type": "text"},
                        {"name": "status", "type": "text"},
                        {"name": "reporter", "type": "text", "personal": True},
                        {"name": "photo", "type": "attachment"},
                    ],
                }
            ]
        },
    }
    if queries is not None:
        spec["assistant"] = {"queries": queries}
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "lager", "name": "Lager", "team": "lager", "purpose": "Bestand"},
        "spec": spec,
    }


def _view_query(**extra: Any) -> dict[str, Any]:
    query: dict[str, Any] = {
        "name": "stock_level",
        "title": {"de": "Bestand abfragen", "en": "Check stock"},
        "examples": {"de": ["Wie viel haben wir noch?"], "en": ["How much is left?"]},
        "source": {"view": "stock_by_article"},
        "params": {"article": {"from_input": "article"}},
        "inputs": [{"name": "article", "title": {"de": "Artikel"}, "max_length": 40}],
        "columns": ["article", "quantity"],
    }
    query.update(extra)
    return query


def _table_query(**extra: Any) -> dict[str, Any]:
    query: dict[str, Any] = {
        "name": "open_defects",
        "title": {"de": "Offene Mängel"},
        "examples": {"de": ["Welche Mängel sind offen?"]},
        "source": {"table": "defects"},
        "params": {"status": {"value": "open"}},
        "columns": ["title", "status"],
        "max_rows": 10,
    }
    query.update(extra)
    return query


def _manifest(*queries: dict[str, Any]) -> Manifest:
    return manifest_from_mapping(_doc(list(queries)))


def test_valid_queries_load_and_declare_scopes() -> None:
    manifest = _manifest(_view_query(), _table_query())
    assert [q.name for q in manifest.assistant_queries] == ["stock_level", "open_defects"]
    assert manifest.assistant_query("open_defects") is not None
    assert manifest.assistant_query("missing") is None
    scopes = scopes_from_manifest(manifest)
    assert Scope.assistant("stock_level") in scopes
    assert Scope.assistant("open_defects") in scopes
    assert parse_scope("assistant:stock_level") == Scope.assistant("stock_level")
    assert manifest.assistant_queries[1].max_rows == 10
    assert manifest.assistant_queries[0].max_rows == 20  # default


def test_absent_assistant_section_offers_nothing() -> None:
    manifest = manifest_from_mapping(_doc())
    assert manifest.assistant_queries == ()
    assert not any(s.kind.value == "assistant" for s in scopes_from_manifest(manifest))


@pytest.mark.parametrize("name", ["x", "Upper", "1abc", "a" * 32, "with-dash"])
def test_bad_query_names_are_refused(name: str) -> None:
    with pytest.raises(ManifestError):
        _manifest(_table_query(name=name))
    with pytest.raises(ScopeError):
        Scope.assistant(name)


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"source": {"view": "other_view"}}, "needs a view permission"),
        (
            {"params": {"plant": {"value": "x"}, "article": {"from_input": "article"}}},
            "already bound",
        ),
        ({"source": {"view": "stock_by_article", "table": "defects"}}, "exactly one"),
        ({"params": {"article": {"from_input": "nope"}}}, "undeclared input"),
        ({"params": {}}, "not used"),
        (
            {"params": {"article": {"from_input": "article", "value": "x"}}},
            "exactly one of",
        ),
        ({"columns": []}, "at least 1"),
        ({"max_rows": 51}, "less than or equal"),
        ({"title": {}}, "needs a text"),
    ],
)
def test_invalid_view_queries(change: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ManifestError, match=fragment):
        _manifest(_view_query(**change))


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"source": {"table": "nope"}}, "needs a declaration"),
        ({"columns": ["title", "unknown"]}, "unknown column"),
        ({"params": {"missing": {"value": 1}}}, "unknown column"),
        ({"columns": ["photo"]}, "attachment and JSON"),
        ({"columns": ["title", "title"]}, "duplicate column"),
    ],
)
def test_invalid_table_queries(change: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ManifestError, match=fragment):
        _manifest(_table_query(**change))


def test_table_query_needs_a_store_permission() -> None:
    doc = _doc([_table_query()])
    doc["spec"]["permissions"] = doc["spec"]["permissions"][:1]
    with pytest.raises(ManifestError, match="store permission"):
        manifest_from_mapping(doc)


def test_duplicate_queries_and_inputs_are_refused() -> None:
    with pytest.raises(ManifestError, match="duplicate assistant query"):
        _manifest(_table_query(), _table_query())
    inputs = [{"name": "article", "title": {"de": "A"}}, {"name": "article", "title": {"de": "B"}}]
    with pytest.raises(ManifestError, match="duplicate input"):
        _manifest(_view_query(inputs=inputs))


@pytest.mark.parametrize(
    "spec",
    [
        {"name": "n", "type": "integer", "title": {"de": "N"}, "values": ["a"]},
        {"name": "n", "type": "string", "title": {"de": "N"}, "minimum": 1},
        {"name": "n", "type": "integer", "title": {"de": "N"}, "minimum": 5, "maximum": 1},
        {"name": "n", "title": {"de": "N"}, "max_length": 201},
    ],
)
def test_input_bounds(spec: dict[str, Any]) -> None:
    query = _view_query(inputs=[spec], params={"article": {"from_input": "n"}})
    with pytest.raises(ManifestError):
        _manifest(query)


def test_query_class_comes_from_view_or_selected_columns() -> None:
    manifest = _manifest(
        _view_query(), _table_query(), _table_query(name="reporters", columns=["reporter"])
    )
    assert CATALOG.assistant_query_class("stock_level", manifest) is DataClass.INTERNAL
    assert CATALOG.assistant_query_class("open_defects", manifest) is DataClass.INTERNAL
    assert CATALOG.assistant_query_class("reporters", manifest) is DataClass.PERSONAL
    assert CATALOG.assistant_query_class("missing", manifest) is DataClass.highest()
    assert CatalogView().assistant_query_class("stock_level", manifest) is DataClass.highest()
    assert CATALOG.class_of(Scope.assistant("reporters"), manifest) is DataClass.PERSONAL


def test_exposure_raises_the_review_to_at_least_t() -> None:
    doc = _doc([_table_query()])
    doc["spec"]["visibility"] = {"reach": "private"}
    columns = doc["spec"]["store"]["tables"][0]["columns"]
    doc["spec"]["store"]["tables"][0]["columns"] = [c for c in columns if "personal" not in c]
    exposed = manifest_from_mapping(doc)
    hidden = manifest_from_mapping({**doc, "spec": {**doc["spec"], "assistant": None}})
    assert classify(hidden, CATALOG, AUTHOR, preset=load_preset()).tier is RiskTier.G
    risk = classify(exposed, CATALOG, AUTHOR, preset=load_preset())
    assert risk.tier is RiskTier.T
    assert TriggerCode.ASSISTANT_EXPOSED in risk.trigger_codes
    trigger = next(t for t in risk.triggers if t.code is TriggerCode.ASSISTANT_EXPOSED)
    assert trigger.detail == "assistant:open_defects"


def test_scope_tier_of_an_assistant_query() -> None:
    manifest = _manifest(_table_query(), _table_query(name="reporters", columns=["reporter"]))
    assert scope_tier(Scope.assistant("open_defects"), CATALOG, manifest) is RiskTier.T
    assert scope_tier(Scope.assistant("reporters"), CATALOG, manifest) is RiskTier.H


def _lint(manifest: Manifest, preset: Preset | None = None) -> dict[CheckCode, Severity]:
    bundle = Bundle.from_mapping({"index.html": "<html></html>"})
    findings, _ = lint_manifest(manifest, bundle, preset or load_preset(), catalog=CATALOG)
    return {f.code: f.severity for f in findings}


def test_lint_blocks_answers_above_the_preset_ceiling() -> None:
    codes = _lint(_manifest(_table_query(name="reporters", columns=["reporter"])))
    assert codes[CheckCode.MANIFEST_ASSISTANT_CLASS_TOO_HIGH] is Severity.BLOCK


def test_lint_warns_about_personal_answers_when_the_preset_allows_them() -> None:
    preset = load_preset().model_copy(update={"assistant_max_class": DataClass.PERSONAL})
    codes = _lint(_manifest(_table_query(name="reporters", columns=["reporter"])), preset)
    assert codes[CheckCode.MANIFEST_ASSISTANT_PERSONAL_DATA] is Severity.WARN
    assert CheckCode.MANIFEST_ASSISTANT_CLASS_TOO_HIGH not in codes


def test_lint_warns_without_examples_and_passes_a_good_query() -> None:
    codes = _lint(_manifest(_table_query(examples={})))
    assert codes[CheckCode.MANIFEST_ASSISTANT_NO_EXAMPLES] is Severity.WARN
    clean = _lint(_manifest(_table_query(), _view_query()))
    assert not {c for c in clean if c.value.startswith("manifest.assistant")}


def test_preset_ceiling_for_assistants_has_a_floor() -> None:
    assert load_preset().assistant_max_class is DataClass.INTERNAL
    data = load_preset().model_dump(mode="json")
    data["assistant_max_class"] = "confidential"
    with pytest.raises(ValueError, match="at most personal"):
        Preset.model_validate(data)


def test_diff_reports_new_and_changed_queries() -> None:
    old = _manifest(_table_query())
    added = capability_diff(
        ReleaseSnapshot(old), ReleaseSnapshot(_manifest(_table_query(), _view_query())),
        catalog=CATALOG,
    )  # fmt: skip
    change = next(c for c in added.changes if c.subject == "assistant:stock_level")
    assert change.kind is ChangeKind.PERMISSION
    assert change.tier is RiskTier.T
    changed = capability_diff(
        ReleaseSnapshot(old),
        ReleaseSnapshot(_manifest(_table_query(columns=["title"]))),
        catalog=CATALOG,
    )
    kinds = {c.kind for c in changed.changes}
    assert ChangeKind.ASSISTANT_QUERY in kinds
    item = next(c for c in changed.changes if c.kind is ChangeKind.ASSISTANT_QUERY)
    assert item.before != item.after
    same = capability_diff(
        ReleaseSnapshot(old), ReleaseSnapshot(copy.deepcopy(old)), catalog=CATALOG
    )
    assert not [c for c in same.changes if c.kind is ChangeKind.ASSISTANT_QUERY]


def test_local_text_falls_back_to_the_other_language() -> None:
    query = _manifest(_table_query()).assistant_queries[0]
    assert query.title.text("en") == "Offene Mängel"
    assert query.title.text("de") == "Offene Mängel"


def test_the_assistant_channel_reaches_no_console_api() -> None:
    from papaia_studio_core.channels import channel_allows  # noqa: PLC0415

    for method, path in (("GET", "apps"), ("POST", "apps"), ("GET", "builder/prompt-pack")):
        assert not channel_allows("assistant", method, path)


# ------------------------------------------------------------- group summary (ADR-0072)


def test_a_group_summary_names_selected_columns_only() -> None:
    manifest = _manifest(_table_query(group_summary={"columns": ["status"]}))
    summary = manifest.assistant_queries[0].group_summary
    assert summary is not None
    assert summary.columns == ("status",)
    assert summary.count is True
    assert _manifest(_table_query()).assistant_queries[0].group_summary is None
    with pytest.raises(ManifestError, match="unselected"):
        _manifest(_table_query(group_summary={"columns": ["reporter"]}))
    with pytest.raises(ManifestError):
        _manifest(_table_query(group_summary={"columns": ["title", "status", "title"]}))
    with pytest.raises(ManifestError):
        _manifest(_table_query(group_summary={"columns": ["status"], "extra": True}))


def test_lint_blocks_a_summary_column_above_internal() -> None:
    doc = _doc([_table_query(columns=["title", "reporter"], group_summary={"columns": ["title"]})])
    preset = load_preset().model_copy(update={"assistant_max_class": DataClass.PERSONAL})
    clean = _lint(manifest_from_mapping(doc), preset)
    assert CheckCode.MANIFEST_ASSISTANT_SUMMARY_CLASS not in clean
    leaking = _doc(
        [_table_query(columns=["title", "reporter"], group_summary={"columns": ["reporter"]})]
    )
    codes = _lint(manifest_from_mapping(leaking), preset)
    assert codes[CheckCode.MANIFEST_ASSISTANT_SUMMARY_CLASS] is Severity.BLOCK
    view = _lint(_manifest(_view_query(group_summary={"columns": ["article"]})))
    assert CheckCode.MANIFEST_ASSISTANT_SUMMARY_CLASS not in view  # internal view


def test_summary_column_class_takes_the_table_floor() -> None:
    doc = _doc([_table_query()])
    doc["spec"]["store"]["tables"][0]["class"] = "confidential"
    manifest = manifest_from_mapping(doc)
    query = manifest.assistant_queries[0]
    assert manifest.summary_column_class(query, "status") is DataClass.CONFIDENTIAL
    assert manifest.summary_column_class(query, "missing") is None
    view = _manifest(_view_query())
    assert view.summary_column_class(view.assistant_queries[0], "article") is None
