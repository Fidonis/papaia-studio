"""The add-on's knowledge-map declaration is well formed and honest (KM-1).

The declaration is model-facing text that the papaia knowledge map renders
into its directory. It must use only documented fields, name tools that the
builder MCP server really offers and reveal no people. ``knowledge:`` belongs to
contract generation 6, which every core serving the declared generation 12 serves.
Since generation 7 its ``key_tools`` must be operations of the module's own
``exposes:`` (core 1.10.0, ``lib/exposes.check_key_tools``): the builder MCP
server is the entry ``studio.builder``, whose operations are exactly its tools
(ADR-0044, amendment 2026-11-30).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, DEPLOY_DIR, load_yaml, schema_errors

MANIFEST = ADDON_DIR / "papaia-app.yaml"
SCHEMA = Path(__file__).resolve().parent / "fixtures" / "knowledge-source.schema.json"
BUILDER_MCP = DEPLOY_DIR.parent / "packages" / "builder-mcp"
TOOL_SNAPSHOT = BUILDER_MCP / "tests" / "fixtures" / "tools-list.json"
LIBRECHAT = next(ADDON_DIR.glob("integration/*/librechat/librechat.yaml"))
COMPOSE = ADDON_DIR / "docker-compose.yml"
BUILDER_SERVER = BUILDER_MCP / "src" / "papaia_studio_builder_mcp" / "server.py"


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(MANIFEST)
    return data


@pytest.fixture(scope="module")
def source(manifest: dict[str, Any]) -> dict[str, Any]:
    (entry,) = manifest["knowledge"]["sources"]
    assert isinstance(entry, dict)
    return entry


def test_block_validates_against_documented_fields(source: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert schema_errors(source, schema) == []


def test_schema_check_rejects_unknown_fields() -> None:
    """Guard: the local validator really refuses what the schema forbids."""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert schema_errors({"id": "x.y", "owner_email": "a@b"}, schema)


def test_source_identity(source: dict[str, Any]) -> None:
    assert source["id"] == "papaia-studio.apps"
    assert source["system"] == "Internal apps (papaia Studio)"
    assert source["required_roles"] == []
    assert source["governance_proposal"] == {"classification": "internal", "personal_data": "none"}
    (path,) = source["access"]
    assert path["via"] == "mcp"
    assert path["freshness"] == "live"
    assert path["key_tools"] == ["find_apps"]
    topic_ids = {topic["id"] for topic in source["topics"]}
    assert "tools.internal-apps" in topic_ids
    synonyms = {s for topic in source["topics"] for s in topic.get("synonyms", [])}
    assert {"calculator", "Rechner"} <= synonyms, "English and German synonyms"


def test_access_target_is_the_librechat_server_key(source: dict[str, Any]) -> None:
    """The map refers to the chat client's server key, not to a display title."""
    servers = load_yaml(LIBRECHAT)["mcpServers"]
    assert source["access"][0]["target"] in servers


def test_generation_covers_the_knowledge_key(manifest: dict[str, Any]) -> None:
    """Generation 6 introduced `knowledge:`; generations are additive."""
    assert min(manifest["requires"]["addon_api"]) >= 6
    readme = (ADDON_DIR / "README.md").read_text(encoding="utf-8")
    assert "## Knowledge map" in readme
    assert "generation 6" in readme


def test_no_owner_names(source: dict[str, Any]) -> None:
    """personal_data: none must hold: no people, contacts or mail addresses."""
    assert "owner" not in source
    text = json.dumps(source)
    assert "@" not in text
    assert re.search(r"\b(owner|contact)\b", text, re.IGNORECASE) is None


def _builder_tool_names() -> set[str] | None:
    """Tool names of the builder MCP server, from the S8 snapshot when it exists."""
    if not TOOL_SNAPSHOT.exists():
        return None
    data = json.loads(TOOL_SNAPSHOT.read_text(encoding="utf-8"))
    tools = data["tools"] if isinstance(data, dict) else data
    return {tool["name"] for tool in tools}


def test_key_tools_exist_in_builder_snapshot(source: dict[str, Any]) -> None:
    names = _builder_tool_names()
    if names is None:
        pytest.skip(
            "builder MCP tool snapshot (packages/builder-mcp/tests/fixtures/tools-list.json) "
            "not present yet; it lands with S8/KM-2"
        )
    assert set(source["access"][0]["key_tools"]) <= names


@pytest.fixture(scope="module")
def builder(manifest: dict[str, Any]) -> dict[str, Any]:
    (entry,) = [e for e in manifest["exposes"] if e["kind"] == "mcp"]
    assert isinstance(entry, dict)
    return entry


def _snapshot_tools() -> dict[str, dict[str, Any]]:
    data = json.loads(TOOL_SNAPSHOT.read_text(encoding="utf-8"))
    tools = data["tools"] if isinstance(data, dict) else data
    return {tool["name"]: tool for tool in tools}


def test_key_tools_are_operations_of_the_modules_exposes(
    manifest: dict[str, Any], source: dict[str, Any]
) -> None:
    """The rule of core 1.10.0: a key tool no exposes entry declares refuses the add-on."""
    operations = {op["name"] for e in manifest["exposes"] for op in e.get("operations", [])}
    for path in source["access"]:
        assert set(path["key_tools"]) <= operations


def test_the_builder_entry_is_the_builder_server(builder: dict[str, Any]) -> None:
    assert builder["id"] == "studio.builder"
    # The registered resource server of the builder (realm client of the same name).
    assert builder["audience"] == "papaia-studio-builder-mcp"
    assert builder["identity"] == ["person"]
    assert builder["standard_operations"] == ["describe_access", "check_access"]
    service = load_yaml(COMPOSE)["services"][builder["address"]["service"]]
    assert service["environment"]["PAPAIA_STUDIO_BUILDER_PORT"] == str(builder["address"]["port"])
    server = BUILDER_SERVER.read_text(encoding="utf-8")
    assert f'MCP_PATH: Final = "{builder["address"]["path"]}"' in server
    # The builder hands out nothing above `internal` (ADR-0008) and checks every call.
    for operation in builder["operations"]:
        assert operation["data_class_max"] == "internal", operation["name"]
        assert operation["rights_check"] == "server", operation["name"]
        assert operation["via"] == "tools", operation["name"]


def test_the_builder_operations_are_exactly_its_tools(builder: dict[str, Any]) -> None:
    """tools/list and the declaration name the same set (kit conformance `tools-list`)."""
    tools = _snapshot_tools()
    operations = {op["name"]: op for op in builder["operations"]}
    assert set(operations) == set(tools)
    for name, operation in operations.items():
        declared, served = operation["input_schema"], tools[name]["inputSchema"]
        assert set(declared.get("properties", {})) == set(served.get("properties", {})), name
        assert set(declared.get("required", [])) == set(served.get("required", [])), name
        read_only = (tools[name]["annotations"] or {}).get("readOnlyHint") is True
        assert (operation["effect"] in {"read", "check"}) == read_only, name


def test_the_standard_operations_answer_without_content(builder: dict[str, Any]) -> None:
    operations = {op["name"]: op for op in builder["operations"]}
    describe, check = operations["describe_access"], operations["check_access"]
    assert (describe["effect"], check["effect"]) == ("read", "check")
    scope = describe["output_schema"]["properties"]["scopes"]["items"]
    assert set(scope["properties"]) == {"resource_type", "ids_or_pattern", "rights"}
    assert scope["properties"]["rights"]["items"]["enum"] == ["read", "write"]
    assert check["input_schema"]["properties"]["resources"]["maxItems"] == 100
    assert check["resource"] == {"type": "app", "id_field": "resources"}
    result = check["output_schema"]["properties"]["results"]["items"]
    assert set(result["properties"]) == {"type", "id", "allowed"}
