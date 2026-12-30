"""Studio and the other modules: entries, roles, networks and the task source (ADR-0091).

What the add-on declares is what the other modules find in the platform
catalog: one entry with the audience ``papaia-studio``, the four roles of the
suite's register and the widgets of the start page. The gateway alone meets
other modules, on internal networks only.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, iter_services, load_yaml
from papaia_kit.names import lookup

from papaia_studio_core.channels import APP_LIST_PATH, APP_LIST_QUERY, CALLER_RULES
from papaia_studio_core.roles import PLATFORM_ROLE_NAMES
from papaia_studio_gateway.claims import BASE_ROLES
from papaia_studio_gateway.routes_runs import ASSIGN_PATH

GATEWAY = "papaia-studio-gateway"
MODULES = "papaia-studio-modules"
FLOW_MODULES = "${PAPAIA_PROJECT:-papaia}-papaia-flow-modules"
README = ADDON_DIR / "README.md"
#: The one setting about a neighbour; empty by default, so the catalog decides.
FLOW_SWITCH = "PAPAIA_STUDIO_FLOW_TASKS_ENABLED"


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(ADDON_DIR / "papaia-app.yaml")
    return data


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(ADDON_DIR / "docker-compose.yml")
    return data


def _entry(manifest: dict[str, Any], entry_id: str) -> dict[str, Any]:
    (entry,) = [e for e in manifest["exposes"] if e["id"] == entry_id]
    found: dict[str, Any] = entry
    return found


# --- networks -----------------------------------------------------------------


def test_the_modules_network_is_internal_and_holds_the_gateway_alone(
    compose: dict[str, Any],
) -> None:
    network = compose["networks"][MODULES]
    assert network == {"internal": True, "name": "${PAPAIA_PROJECT:-papaia}-papaia-studio-modules"}
    members = [n for n, s in iter_services(compose) if MODULES in (s.get("networks") or [])]
    assert members == [GATEWAY]
    networks = compose["services"][GATEWAY]["networks"]
    assert "papaia-studio-net" in networks
    # Data's network has a route off the host (STU-13).
    assert "papaia-data" not in json.dumps(compose["networks"])


def test_forwarding_headers_are_not_believed_from_other_modules(compose: dict[str, Any]) -> None:
    env = compose["services"][GATEWAY]["environment"]
    assert env["PAPAIA_STUDIO_FORWARDED_ALLOW_IPS"] == "${PAPAIA_STUDIO_NET_SUBNET:-10.252.17.0/24}"


def test_the_gateway_docks_onto_flow_only_while_flow_is_there(manifest: dict[str, Any]) -> None:
    assert manifest["networks"]["join_addons"] == [
        {"addon": "papaia-flow", "services": [GATEWAY], "network": FLOW_MODULES, "optional": True}
    ]


# --- settings -----------------------------------------------------------------


def test_the_task_source_is_on_and_no_neighbour_is_configured_by_hand(
    compose: dict[str, Any],
) -> None:
    env = compose["services"][GATEWAY]["environment"]
    assert env["PAPAIA_STUDIO_TASK_SOURCE_ENABLED"] == "true"
    assert env["PAPAIA_STUDIO_MODE"] == "suite"
    # An explicit value, a false one included, would win over the catalog.
    for name in set(env) - {FLOW_SWITCH}:
        assert not re.match(r"PAPAIA_STUDIO_(FLOW|DATA)_", name), name
    assert "PAPAIA_STUDIO_EGRESS_ENABLED" not in env


# --- manifest -----------------------------------------------------------------


def test_one_entry_carries_studios_audience(manifest: dict[str, Any]) -> None:
    """Flow takes the first entry with the audience, so there is exactly one."""
    entries = [e for e in manifest["exposes"] if e.get("audience") == "papaia-studio"]
    assert [e["id"] for e in entries] == ["studio.api"]
    entry = entries[0]
    assert entry["address"] == {"service": GATEWAY, "port": 8080}
    assert entry["identity"] == ["person"]


def test_the_entry_declares_the_routes_of_the_caller_table_and_no_other(
    manifest: dict[str, Any],
) -> None:
    declared = _entry(manifest, "studio.api")["operations"]
    assert {o["name"] for o in declared} == {
        "list_tasks",
        "list_tasks_summary",
        "list_apps",
        "assign_entry",
    }
    # The one write is the gateway's own route for steps of runs (ADR-0113).
    (assign,) = [o for o in declared if o["name"] == "assign_entry"]
    assert (assign["method"], assign["effect"], assign["path"]) == ("POST", "write", ASSIGN_PATH)
    assert assign["rights_check"] == "server"
    assert set(assign["input_schema"]["required"]) >= {"app", "table", "entry"}
    operations = [o for o in declared if o is not assign]
    for operation in operations:
        assert (operation["method"], operation["effect"], operation["retry"]) == (
            "GET",
            "read",
            "safe",
        )
        assert operation["rights_check"] == "server"
    paths = {o["path"].removeprefix("/api/v1/") for o in operations}
    table = {
        pattern.pattern.replace("\\", "") for rules in CALLER_RULES.values() for _, pattern in rules
    }
    assert paths == table
    (apps,) = [o for o in operations if o["name"] == "list_apps"]
    assert apps["path"] == f"/api/v1/{APP_LIST_PATH}"
    limit = apps["input_schema"]["properties"]["limit"]["const"]
    assert f"limit={limit}" == APP_LIST_QUERY


def test_the_declared_roles_are_studios_register_roles(manifest: dict[str, Any]) -> None:
    roles = [r["name"] for r in _entry(manifest, "papaia-studio")["roles"]]
    assert roles == ["studio-member", "studio-author", "studio-reviewer", "studio-admin"]
    for role in roles:
        registered = lookup(role, "role")
        assert registered is not None and registered.owner == "papaia-studio"
    assert not [e["id"] for e in manifest["exposes"] if "roles" in e and e["id"] != "papaia-studio"]
    # A person who only administers Studio still finds it in the switcher.
    (surface,) = _entry(manifest, "papaia-studio")["ui"]
    assert surface["visible_for_roles"] == roles


def test_the_widgets_read_operations_of_their_entry(manifest: dict[str, Any]) -> None:
    builder = _entry(manifest, "studio.builder")
    effects = {o["name"]: o["effect"] for o in builder["operations"]}
    (surface,) = _entry(manifest, "papaia-studio")["ui"]
    assert surface["targets"]["overview"] == {"pattern": "/"}
    assert [w["id"] for w in builder["widgets"]] == ["my-apps", "recent-apps", "my-tasks"]
    for widget in builder["widgets"]:
        # No Studio role contains another: a reviewer or administrator needs them named.
        assert widget["visible_for_roles"] == surface["visible_for_roles"]
        assert effects[widget["operation"]] == "read"
        link = widget["link_target"]
        assert link["module"] == surface["id"]
        assert {link["target"], link.get("item_target", "app_run")} <= set(surface["targets"])


# --- what the operator reads ----------------------------------------------------


def test_the_readme_names_every_pairing_and_role() -> None:
    text = README.read_text(encoding="utf-8")
    for client, audience in (
        ("papaia-me", "papaia-studio"),
        ("flow-console", "papaia-studio"),
        ("papaia-work", "papaia-studio"),
        ("papaia-me", "papaia-studio-me"),
        ("papaia-work", "papaia-studio-builder-mcp"),
        ("papaia-studio-gateway", "flow"),
        ("flow-engine", "papaia-studio"),
    ):
        assert re.search(rf"\| `{client}` \| `{audience}` \|", text), (client, audience)
    for role, given in BASE_ROLES.items():
        (row,) = [line for line in text.splitlines() if line.startswith(f"| `{role}`")]
        named = set(re.findall(r"`([a-z_]+)`", row)) & PLATFORM_ROLE_NAMES
        assert named == given, role


def test_the_operator_can_keep_flow_unused() -> None:
    """The switch the README names reaches the gateway, and empty leaves it to the catalog."""
    gateway = load_yaml(ADDON_DIR / "docker-compose.yml")["services"]["papaia-studio-gateway"]
    assert gateway["environment"][FLOW_SWITCH] == f"${{{FLOW_SWITCH}:-}}"
    assert f"\n{FLOW_SWITCH}=\n" in (ADDON_DIR / ".env.example").read_text(encoding="utf-8")


def test_the_builder_server_knows_the_platform_issuer() -> None:
    """Without it the workplace refuses the server: it asks who issues its tokens (ADR-0094)."""
    builder = load_yaml(ADDON_DIR / "docker-compose.yml")["services"]["papaia-studio-builder-mcp"]
    assert builder["environment"]["PAPAIA_STUDIO_BUILDER_PLATFORM_ISSUER"] == "${OIDC_ISSUER}"
