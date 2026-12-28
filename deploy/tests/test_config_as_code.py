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

import asyncio
import re
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, CONFIG_EXAMPLES_DIR, load_yaml_documents
from pydantic import BaseModel

from papaia_studio_cli.admin import build_plan
from papaia_studio_cli.configdocs import ConfigKind, load_path
from papaia_studio_control_plane.api.schemas import (
    ConnectorIn,
    DataSourceIn,
    LlmModelIn,
    ToolPin,
    ViewIn,
)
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
KNOWN_KINDS = {"Connector", "DataSource", "View", "LlmBackend", "RoleMapping", "BuilderClient"}
#: Directories that ``papaia-studio admin apply -f <dir>`` takes as a whole.
APPLIED_DIRS = [CONFIG_EXAMPLES_DIR, COMPOSE_DIR / "config"]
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
    assert kinds >= {"Connector", "DataSource", "View", "LlmBackend", "RoleMapping"}


@pytest.mark.parametrize(("path", "doc"), DOCUMENTS, ids=IDS)
def test_envelope(path: Path, doc: dict[str, Any]) -> None:
    assert doc["apiVersion"] == "papaia-studio/v1", path
    assert doc["kind"] in KNOWN_KINDS, path
    if doc["kind"] != "RoleMapping":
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
    data_class = _strict_class(spec["data_class"])
    sources = {d["metadata"]["name"] for p, d in _of_kind("DataSource") if p.parent == path.parent}
    assert spec["source"] in sources, "view must reference a data source of the same catalog"
    assert spec["purpose"]
    if data_class is DataClass.EMPLOYEE:
        assert spec.get("aggregating") is True, "employee data only through aggregating views"
        assert int(spec["k_min"]) >= SPEC_K_MIN
        assert spec["k_column"] in spec["columns"]
    for param in spec.get("params", {}):
        assert f":{param}" in spec["query"], f"unused parameter {param}"


@pytest.mark.parametrize(("path", "doc"), _of_kind("LlmBackend"), ids=lambda v: str(v)[-40:])
def test_llm_backend(path: Path, doc: dict[str, Any]) -> None:
    spec = doc["spec"]
    location = LlmLocation(spec["location"])
    max_class = _strict_class(spec["max_class"])
    assert spec["models"], "at least one model alias"
    if location is not LlmLocation.LOCAL:
        # No preset may route special categories or professional secrets off premises.
        assert max_class <= DataClass.CONFIDENTIAL
    for name in BUILTIN_PRESETS:
        routing = load_preset(name).llm_routing
        allowed = routing.get(max_class, ())
        if location is LlmLocation.LOCAL:
            assert LlmLocation.LOCAL in allowed, f"{name}: local must serve {max_class}"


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


class _EmptyServer:
    """A control plane without any entry, as ``build_plan`` reads it."""

    async def list_collection(self, _collection: str) -> list[dict[str, Any]]:
        return []


@pytest.mark.parametrize("directory", APPLIED_DIRS, ids=lambda d: str(d)[-20:])
def test_the_example_directories_can_be_applied(directory: Path) -> None:
    """What the command sends passes the schema of the control plane, and nothing is dropped."""
    schemas: dict[ConfigKind, tuple[type[BaseModel], str]] = {
        ConfigKind.DATA_SOURCE: (DataSourceIn, "name"),
        ConfigKind.CONNECTOR: (ConnectorIn, "name"),
        ConfigKind.VIEW: (ViewIn, "name"),
        ConfigKind.LLM_MODEL: (LlmModelIn, "alias"),
    }
    documents = load_path(directory)
    plan = asyncio.run(build_plan(_EmptyServer(), documents))  # type: ignore[arg-type]
    assert plan
    for operation in plan:
        schema, key = schemas[operation.kind]
        sent = schema.model_validate(dict(operation.desired))
        assert getattr(sent, key) == operation.name
        for tool in operation.tools or ():
            ToolPin.model_validate(dict(tool))
    desired = {(o.kind, o.name): o for o in plan}
    for document in documents:
        if document.kind is ConfigKind.LLM_BACKEND:
            continue
        operation = desired[(document.kind, document.name)]
        dropped = set(document.body["spec"]) - set(operation.desired) - {"tools"}
        assert not dropped, (document.source, dropped)
