"""Block apps: validation and manifest derivation against the shared cases (ADR-0058)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.screens import (
    apply_manifest_spec,
    derive_manifest_spec,
    is_valid,
    referenced_views,
    screens_json_schema,
    validate_screens,
)

FIXTURES = Path(__file__).parent / "fixtures" / "screens"
CASES = sorted(FIXTURES.glob("*.json"))


def _case(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _manifest() -> dict[str, Any]:
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "blocks", "name": "Blocks", "team": "ops"},
        "spec": {
            "permissions": [
                {"kind": "llm", "models": ["default"]},
                {"kind": "view", "view": "old-view"},
            ]
        },
    }


def test_there_are_valid_and_invalid_cases() -> None:
    kinds = {"derived" in _case(p) for p in CASES}
    assert kinds == {True, False}
    assert len(CASES) >= 10


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_shared_case(path: Path) -> None:
    case = _case(path)
    issues = validate_screens(case["screens"])
    reported = {(i.code, i.path) for i in issues}
    for expected in case.get("issues", []):
        assert (expected["code"], expected["path"]) in reported, (expected, issues)
        if "severity" in expected:
            match = next(
                i for i in issues if (i.code, i.path) == (expected["code"], expected["path"])
            )
            assert match.severity == expected["severity"]
    if "derived" not in case:
        assert not is_valid(issues)
        return
    assert is_valid(issues), issues
    derived = derive_manifest_spec(case["screens"])
    assert derived == case["derived"]
    # Deterministic and JSON-serialisable.
    assert json.dumps(derived) == json.dumps(derive_manifest_spec(case["screens"]))
    # The derived spec makes a valid manifest.
    manifest_from_mapping(apply_manifest_spec(_manifest(), derived))


def test_schema_is_the_package_copy() -> None:
    schema = screens_json_schema()
    assert schema["$id"].endswith("screens.v1.json")
    assert "Block" in schema["$defs"]


def test_schema_error_names_the_failing_block_branch() -> None:
    issues = validate_screens(
        {
            "version": 1,
            "screens": [{"id": "a", "title": "A", "blocks": [{"id": "k", "type": "kpi"}]}],
        }
    )
    assert issues and all(i.code == "schema" for i in issues)
    assert any("'source' is a required property" in i.message for i in issues)


def test_not_an_object_is_a_schema_issue() -> None:
    issues = validate_screens(["nope"])
    assert issues[0].code == "schema" and issues[0].path == ""


def test_apply_keeps_other_permissions_and_metadata() -> None:
    case = _case(FIXTURES / "02-capture-with-photo.json")
    merged = apply_manifest_spec(_manifest(), derive_manifest_spec(case["screens"]))
    kinds = [p["kind"] for p in merged["spec"]["permissions"]]
    assert kinds == ["llm", "store", "media"]  # the stale view permission is gone
    assert merged["metadata"]["slug"] == "blocks"
    assert merged["spec"]["store"]["tables"][0]["class"] == "personal"


def test_apply_drops_store_and_offline_without_tables() -> None:
    manifest = _manifest()
    manifest["spec"]["store"] = {
        "tables": [{"name": "x", "columns": [{"name": "a", "type": "text"}]}]
    }
    manifest["spec"]["offline"] = {"tables": ["x"]}
    case = _case(FIXTURES / "01-kpi-dashboard.json")
    merged = apply_manifest_spec(manifest, derive_manifest_spec(case["screens"]))
    assert "store" not in merged["spec"] and "offline" not in merged["spec"]


def test_referenced_views_lists_only_views_blocks_read() -> None:
    case = _case(FIXTURES / "04-two-views-and-unused-source.json")
    assert referenced_views(case["screens"]) == {
        "stock-levels": ["stock"],
        "deliveries-week": ["deliveries"],
    }


def test_apply_replaces_read_tool_permissions_and_keeps_writes() -> None:
    """Read tools follow from tool sources; a stale read tool disappears, writes stay."""
    manifest = _manifest()
    manifest["spec"]["permissions"] += [
        {"kind": "tool", "connector": "old", "tools": ["gone"]},
        {"kind": "tool", "connector": "crm", "tools": ["create_note"], "access": "write"},
    ]
    case = _case(FIXTURES / "08-tool-sources.json")
    merged = apply_manifest_spec(manifest, derive_manifest_spec(case["screens"]))
    tools = [p for p in merged["spec"]["permissions"] if p["kind"] == "tool"]
    assert tools == [
        {"kind": "tool", "connector": "crm", "tools": ["create_note"], "access": "write"},
        {"kind": "tool", "connector": "dms", "tools": ["ask_documents", "search_documents"]},
        {"kind": "tool", "connector": "wiki", "tools": ["get_page"]},
    ]
    manifest_from_mapping(merged)
