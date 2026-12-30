"""Manifest models, strict loading and the committed JSON Schema."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from papaia_studio_core import gen_schema
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import (
    MAX_MANIFEST_BYTES,
    Access,
    LlmPermission,
    Manifest,
    ManifestError,
    Reach,
    ToolPermission,
    load_manifest,
    manifest_from_mapping,
    manifest_json_schema,
    render_manifest_json_schema,
)

SPEC_EXAMPLE = """\
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests
  name: Purchase requests
  description: Collect and approve purchase requests
  team: purchasing
  purpose: Internal purchase approvals
  retention_days: 365
  criticality: low
  report_relevant: false
  labels: [procurement]
spec:
  runtime: static
  entry: index.html
  sdk: "^1.0"
  visibility: { reach: team, groups: [purchasing] }
  permissions:
    - kind: tool
      connector: paperless
      tools: [search_documents, get_document]
      access: read
      constraints:
        tag: { in: [purchasing] }
    - kind: view
      view: open-orders
      params: { region: { from_claim: department } }
    - kind: llm
      models: [default]
      with_data: true
    - kind: store
      tables: [requests]
    - kind: export
      formats: [xlsx, csv, pdf]
    - kind: egress
      channel: workflow
      targets: [n8n:purchase-approval]
  store:
    tables:
      - name: requests
        columns:
          - { name: title, type: text }
          - { name: amount, type: decimal }
          - { name: requester, type: principal, personal: true }
        class: personal
  llm:
    system_prompts: [prompts/summary.md]
  tests:
    expectations: [tests/expectations.csv]
"""


def _issues(text: str) -> list[tuple[tuple[str | int, ...], int | None, str]]:
    with pytest.raises(ManifestError) as info:
        load_manifest(text)
    return [(i.loc, i.line, i.message) for i in info.value.issues]


def test_spec_example_loads() -> None:
    manifest = load_manifest(SPEC_EXAMPLE)
    assert manifest.metadata.slug == "purchase-requests"
    assert manifest.spec.visibility.reach is Reach.TEAM
    tool = manifest.permissions_of(ToolPermission)[0]
    assert tool.access is Access.READ
    assert tool.constraints["tag"].in_ == ("purchasing",)
    assert manifest.permissions_of(LlmPermission)[0].with_data
    assert manifest.store_class is DataClass.PERSONAL
    assert manifest.holds_personal_data
    table = manifest.spec.store.tables[0]
    assert table.columns[2].effective_class is DataClass.PERSONAL


def test_models_are_immutable() -> None:
    manifest = load_manifest(SPEC_EXAMPLE)
    with pytest.raises(ValueError, match="frozen"):
        manifest.metadata.name = "x"


def test_typo_in_key_is_rejected_with_line() -> None:
    text = SPEC_EXAMPLE.replace("      constraints:\n", "      constraint:\n")
    issues = _issues(text)
    assert issues[0][0] == ("spec", "permissions", 0, "constraint")
    assert issues[0][1] == 23
    assert "Extra inputs" in issues[0][2]


def test_duplicate_keys_are_rejected() -> None:
    text = SPEC_EXAMPLE.replace(
        "      access: read\n", "      access: read\n      access: delete\n"
    )
    issues = _issues(text)
    assert "duplicate key 'access'" in issues[0][2]
    assert issues[0][1] == 23


def test_aliases_are_rejected() -> None:
    issues = _issues("a: &x [1, 2]\nb: *x\n")
    assert "aliases" in issues[0][2]


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("- a\n- b\n", "mapping"),
        ("", "mapping"),
        ("a: [\n", "YAML error"),
        ("a: 1\n---\nb: 2\n", "YAML error"),
        ("? [a, b]\n: 1\n", "YAML error"),
    ],
)
def test_structural_errors(text: str, fragment: str) -> None:
    assert fragment in _issues(text)[0][2]


def test_size_limit() -> None:
    assert "size" in _issues("a: '" + "x" * MAX_MANIFEST_BYTES + "'\n")[0][2]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("slug: purchase-requests", "slug: Purchase_Requests"),
        ("report_relevant: false", 'report_relevant: "no"'),
        ("retention_days: 365", 'retention_days: "365"'),
        ("retention_days: 365", "retention_days: 0"),
        ("access: read", "access: admin"),
        ("tools: [search_documents, get_document]", "tools: [search_documents, search_documents]"),
        ("tools: [search_documents, get_document]", "tools: []"),
        ("tools: [search_documents, get_document]", "tools: ['a/b']"),
        ("tag: { in: [purchasing] }", "tag: {}"),
        ("tag: { in: [purchasing] }", "tag: { in: [a], eq: a }"),
        ("tag: { in: [purchasing] }", "tag: { in: [1.5] }"),
        ("params: { region: { from_claim: department } }", "params: { region: {} }"),
        (
            "params: { region: { from_claim: department } }",
            "params: { region: { from_claim: a, value: b } }",
        ),
        ("tables: [requests]", "tables: [unknown]"),
        ("system_prompts: [prompts/summary.md]", "system_prompts: [../etc/passwd]"),
        ("system_prompts: [prompts/summary.md]", "system_prompts: [/abs.md]"),
        ("entry: index.html", "entry: a//b.html"),
        ("runtime: static", "runtime: server"),
        ("apiVersion: papaia-studio/v1", "apiVersion: papaia-studio/v2"),
        ("channel: workflow", "channel: fax"),
        ("formats: [xlsx, csv, pdf]", "formats: [csv, csv]"),
        ("- { name: amount, type: decimal }", "- { name: title, type: decimal }"),
        ("class: personal", "class: secret"),
        (
            "visibility: { reach: team, groups: [purchasing] }",
            "visibility: { reach: team, users: [a] }",
        ),
        (
            "visibility: { reach: team, groups: [purchasing] }",
            "visibility: { reach: team, groups: [a, a] }",
        ),
        ('sdk: "^1.0"', "sdk: latest"),
    ],
)
def test_invalid_values_are_rejected(old: str, new: str) -> None:
    assert old in SPEC_EXAMPLE
    with pytest.raises(ManifestError):
        load_manifest(SPEC_EXAMPLE.replace(old, new))


def test_duplicate_store_tables_rejected() -> None:
    data: dict[str, Any] = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "abc", "name": "A", "team": "t"},
        "spec": {
            "store": {
                "tables": [
                    {"name": "t", "columns": [{"name": "a", "type": "text"}]},
                    {"name": "t", "columns": [{"name": "a", "type": "text"}]},
                ]
            }
        },
    }
    with pytest.raises(ManifestError):
        manifest_from_mapping(data)
    with pytest.raises(ManifestError):
        manifest_from_mapping([])


def test_defaults() -> None:
    manifest = manifest_from_mapping(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": "abc", "name": "A", "team": "t"},
            "spec": {},
        }
    )
    assert manifest.spec.visibility.reach is Reach.PRIVATE
    assert manifest.spec.entry == "index.html"
    assert manifest.store_class is DataClass.PUBLIC
    assert not manifest.holds_personal_data


def test_column_class_raises_table_class() -> None:
    manifest = load_manifest(
        SPEC_EXAMPLE.replace(
            "- { name: amount, type: decimal }",
            "- { name: amount, type: decimal, class: confidential }",
        )
    )
    assert manifest.store_class is DataClass.CONFIDENTIAL


def test_discriminator_tag_is_removed_from_location() -> None:
    issues = _issues(SPEC_EXAMPLE.replace("view: open-orders", "view: 'open orders'"))
    assert issues[0][0] == ("spec", "permissions", 1, "view")
    assert issues[0][1] == 26


def test_committed_schema_matches_models() -> None:
    assert gen_schema.SCHEMA_PATH.read_text(encoding="utf-8") == render_manifest_json_schema()
    assert gen_schema.main([]) == 0


def test_schema_shape() -> None:
    schema = manifest_json_schema()
    assert schema["$schema"].endswith("2020-12/schema")
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"apiVersion", "kind", "metadata", "spec"}
    assert "class" in schema["$defs"]["StoreTable"]["properties"]
    assert "in" in schema["$defs"]["ArgumentConstraint"]["properties"]


def test_gen_schema_write_and_detect_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "schema" / "manifest.v1.json"
    monkeypatch.setattr(gen_schema, "SCHEMA_PATH", target)
    assert gen_schema.main([]) == 1  # missing file is drift
    assert gen_schema.main(["--write"]) == 0
    assert (
        json.loads(target.read_text(encoding="utf-8"))["$id"]
        == "urn:papaia-studio:schema:manifest:v1"
    )
    assert gen_schema.main([]) == 0
    target.write_text("{}", encoding="utf-8")
    assert gen_schema.main([]) == 1


def test_manifest_type_is_exported() -> None:
    assert Manifest.model_config["extra"] == "forbid"


def _store(table: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "visits", "name": "Visits", "team": "t"},
        "spec": {
            "permissions": [{"kind": "store", "tables": ["visits"]}],
            "store": {"tables": [table]},
        },
    }


def test_a_declaration_that_data_is_not_personal_is_kept_and_lowers_nothing() -> None:
    """N1, ADR-0061: the author's reason travels with the manifest; the class stays as declared."""
    manifest = manifest_from_mapping(
        _store(
            {
                "name": "visits",
                "class": "internal",
                "not_personal": "Only rooms",
                "columns": [
                    {"name": "name", "type": "text", "not_personal": "Name of the room"},
                    {"name": "floor", "type": "integer"},
                ],
            }
        )
    )
    table = manifest.spec.store.tables[0]
    assert table.effective_class is DataClass.INTERNAL
    assert table.not_personal_declarations == ((None, "Only rooms"), ("name", "Name of the room"))


@pytest.mark.parametrize(
    "table",
    [
        # A personal column cannot be declared not personal at the same time.
        {
            "name": "visits",
            "columns": [{"name": "name", "type": "text", "personal": True, "not_personal": "x"}],
        },
        {
            "name": "visits",
            "columns": [{"name": "name", "type": "text", "class": "personal", "not_personal": "x"}],
        },
        # Nor a table that holds personal data.
        {
            "name": "visits",
            "not_personal": "x",
            "columns": [{"name": "name", "type": "text", "personal": True}],
        },
        {
            "name": "visits",
            "class": "personal",
            "not_personal": "x",
            "columns": [{"name": "name", "type": "text"}],
        },
        # A reason is said in words.
        {"name": "visits", "columns": [{"name": "name", "type": "text", "not_personal": ""}]},
    ],
)
def test_a_declaration_never_contradicts_personal_data(table: dict[str, Any]) -> None:
    with pytest.raises(ManifestError):
        manifest_from_mapping(_store(table))
