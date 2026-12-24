"""Config-as-code examples are consistent with the governance core.

Every YAML file shipped under ``deploy/`` that the control plane applies is
checked against ``papaia_studio_core``: data classes and access modes must be
known values (a typo would silently become the highest class), auth modes and
LLM locations must exist, presets must load with their floors, and the hard
rules of the specification hold (``legacy_passthrough`` below ``personal``,
employee views aggregate with k >= 5, external builder clients capped at
``internal``, special categories never leave local processing).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, CONFIG_EXAMPLES_DIR, load_yaml_documents

from papaia_studio_core.catalog import AuthMode, LlmLocation, passthrough_target_refused
from papaia_studio_core.channels import RESERVED_BUILDER_CLIENTS
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import Access
from papaia_studio_core.presets import BUILTIN_PRESETS, SPEC_K_MIN, load_preset

CONFIG_DIRS = [
    CONFIG_EXAMPLES_DIR,
    COMPOSE_DIR / "config",
    ADDON_DIR / "integration" / "papaia-studio",
]
KNOWN_KINDS = {"Connector", "View", "LlmBackend", "RoleMapping", "PresetSelection", "BuilderClient"}
KNOWN_ROLES = {
    "platform_admin",
    "connector_admin",
    "reviewer",
    "data_owner",
    "dpo",
    "works_council",
    "iso",
    "killswitch",
    "iso_breakglass",
    "privacy_coordinator",
    "helpdesk",
    "auditor",
}
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def _documents() -> list[tuple[Path, dict[str, Any]]]:
    return [
        (path, doc)
        for directory in CONFIG_DIRS
        for path in sorted(directory.glob("*.yaml"))
        for doc in load_yaml_documents(path)
    ]


DOCUMENTS = _documents()
IDS = [
    f"{p.parent.name}/{p.name}:{d.get('metadata', {}).get('name', d['kind'])}" for p, d in DOCUMENTS
]


def _of_kind(kind: str) -> list[tuple[Path, dict[str, Any]]]:
    return [(p, d) for p, d in DOCUMENTS if d["kind"] == kind]


def _strict_class(value: str) -> DataClass:
    """Unlike parse_data_class, a typo is an error here, not the highest class."""
    assert value in {c.value for c in DataClass}, f"unknown data class {value!r}"
    return DataClass(value)


def test_documents_found() -> None:
    kinds = {d["kind"] for _, d in DOCUMENTS}
    assert kinds >= {"Connector", "View", "LlmBackend", "RoleMapping", "PresetSelection"}


@pytest.mark.parametrize(("path", "doc"), DOCUMENTS, ids=IDS)
def test_envelope(path: Path, doc: dict[str, Any]) -> None:
    assert doc["apiVersion"] == "papaia-studio/v1", path
    assert doc["kind"] in KNOWN_KINDS, path
    if doc["kind"] not in {"RoleMapping", "PresetSelection"}:
        assert NAME.match(doc["metadata"]["name"]), path


@pytest.mark.parametrize(("path", "doc"), _of_kind("Connector"), ids=lambda v: str(v)[-40:])
def test_connector(path: Path, doc: dict[str, Any]) -> None:
    spec = doc["spec"]
    mode = AuthMode(spec["auth_mode"])
    classes = [_strict_class(t["class"]) for t in spec["tools"]]
    classes += [_strict_class(c["class"]) for c in spec.get("collections", [])]
    for tool in spec["tools"]:
        Access(tool["access"])
    assert len({t["name"] for t in spec["tools"]}) == len(spec["tools"]), "duplicate tool"
    if mode is AuthMode.LEGACY_PASSTHROUGH:
        assert all(c < DataClass.PERSONAL for c in classes), (
            "legacy_passthrough below personal only"
        )
        # The workflow module accepts only tokens for its own audience (ADR-0066).
        assert not passthrough_target_refused(str(spec["url"])), (
            "no legacy_passthrough to the workflow module's MCP paths"
        )
    if mode in {AuthMode.GATEWAY_STS, AuthMode.TOKEN_EXCHANGE}:
        assert spec["audience"], "token audience required"
    if mode is AuthMode.SERVICE_VIEW:
        assert spec["tools"] == [] and spec["credential_ref"]
    assert "password" not in str(spec).lower(), "credentials belong in the secret store"


def test_connector_check_refuses_passthrough_to_the_workflow_module() -> None:
    doc = {
        "spec": {
            "url": "https://flow.corp.example/mcp/use",
            "auth_mode": "legacy_passthrough",
            "audience": None,
            "tools": [{"name": "list_runs", "class": "internal", "access": "read"}],
        }
    }
    with pytest.raises(AssertionError, match="workflow module"):
        test_connector(Path("flow.yaml"), doc)
    doc["spec"]["auth_mode"] = "token_exchange"
    doc["spec"]["audience"] = "flow"
    test_connector(Path("flow.yaml"), doc)


@pytest.mark.parametrize(("path", "doc"), _of_kind("View"), ids=lambda v: str(v)[-40:])
def test_view(path: Path, doc: dict[str, Any]) -> None:
    spec = doc["spec"]
    data_class = _strict_class(spec["class"])
    connectors = {
        d["metadata"]["name"] for p, d in _of_kind("Connector") if p.parent == path.parent
    }
    assert spec["connector"] in connectors, "view must reference a connector of the same catalog"
    assert spec["purpose"]
    if data_class is DataClass.EMPLOYEE:
        assert spec.get("aggregating") is True, "employee data only through aggregating views"
        assert int(spec["min_group_size"]) >= SPEC_K_MIN
    for param in spec.get("params", {}):
        assert f":{param}" in spec["query"], f"unused parameter {param}"


@pytest.mark.parametrize(("path", "doc"), _of_kind("LlmBackend"), ids=lambda v: str(v)[-40:])
def test_llm_backend(path: Path, doc: dict[str, Any]) -> None:
    spec = doc["spec"]
    location = LlmLocation(spec["location"])
    max_class = _strict_class(spec["max_class"])
    assert spec["models"], "at least one model alias"
    assert spec["training_use"] == "none"
    if location is not LlmLocation.LOCAL:
        # No preset may route special categories or professional secrets off premises.
        assert max_class <= DataClass.CONFIDENTIAL
    for name in BUILTIN_PRESETS:
        routing = load_preset(name).llm_routing
        allowed = routing.get(max_class, ())
        if location is LlmLocation.LOCAL:
            assert LlmLocation.LOCAL in allowed, f"{name}: local must serve {max_class}"


@pytest.mark.parametrize(("path", "doc"), _of_kind("PresetSelection"), ids=lambda v: str(v)[-40:])
def test_preset_selection(path: Path, doc: dict[str, Any]) -> None:
    preset = doc["spec"]["preset"]
    assert preset in BUILTIN_PRESETS
    assert load_preset(preset).name == preset


@pytest.mark.parametrize(("path", "doc"), _of_kind("RoleMapping"), ids=lambda v: str(v)[-40:])
def test_role_mapping(path: Path, doc: dict[str, Any]) -> None:
    roles = doc["spec"]["roles"]
    assert set(roles) <= KNOWN_ROLES
    assert {"platform_admin", "killswitch", "reviewer", "dpo"} <= set(roles)
    for source in roles.values():
        assert set(source) <= {"groups", "roles"} and any(source.values())
    pattern = re.compile(doc["spec"]["qualification"]["group_pattern"])
    assert "level" in pattern.groupindex
    match = pattern.fullmatch("papaia-studio-q3")
    assert match is not None and match.group("level") == "3"


@pytest.mark.parametrize(("path", "doc"), _of_kind("BuilderClient"), ids=lambda v: str(v)[-40:])
def test_builder_client_ceiling(path: Path, doc: dict[str, Any]) -> None:
    """ADR-0008, ADR-0099: at most class `internal`, and only fields the control plane takes."""
    spec = doc["spec"]
    assert set(spec) == {"name", "class_ceiling", "enabled"}
    assert isinstance(spec["name"], str) and isinstance(spec["enabled"], bool)
    assert _strict_class(spec["class_ceiling"]) <= DataClass.INTERNAL
    assert doc["metadata"]["name"] not in RESERVED_BUILDER_CLIENTS
