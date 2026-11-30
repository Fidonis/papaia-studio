"""Connections in the papaia stack come only from the platform catalog (S-03, V-10 step 7).

Earlier releases shipped hand-written connector documents (``connectors.yaml``,
seed documents per connector, opt-in ``*-connector.yaml`` files) and relay
containers. In the papaia stack the core renders ``platform/services.json``
from every add-on's declaration; Studio offers each entry as a connection and
needs no file per server. These tests keep the add-on package free of
hand-maintained connections and server addresses (STU-01-A5, PLT-05) and pin
the read-only catalog mount. The standalone stack under ``deploy/compose``
keeps its own connector documents.
"""

from __future__ import annotations

from typing import Any

from deploy_helpers import ADDON_DIR, iter_services, load_yaml, load_yaml_documents

INTEGRATION_DIR = ADDON_DIR / "integration"
CATALOG_MOUNT = "${PAPAIA_CONFIG_DIR}/platform:/run/papaia/platform:ro"
CATALOG_FILE = "/run/papaia/platform/services.json"
GROUPS_FILE = "/run/papaia/platform/groups.json"
# MCP servers of the platform; an address of theirs in the add-on is hand-maintained.
PLATFORM_SERVERS = ("paperless-mcp", "qdrant-mcp", "wiki-mcp", "knowledge-map-mcp", "mcp-mssql")


def _services() -> dict[str, dict[str, Any]]:
    return dict(iter_services(load_yaml(ADDON_DIR / "docker-compose.yml")))


def test_addon_ships_no_hand_written_connections() -> None:
    """STU-01-A5: no connector document, no seed per connector, no opt-in connector file."""
    assert not (INTEGRATION_DIR / "papaia-studio" / "connectors.yaml").exists()
    # The catalog seed keeps the model aliases only (STU-13), never a connector.
    seed = INTEGRATION_DIR / "papaia-studio" / "seed"
    assert not [p for p in seed.rglob("*") if "connectors" in p.parts]
    assert not [p for p in seed.rglob("*") if "data-sources" in p.parts]
    assert not (INTEGRATION_DIR / "papaia-studio-optional").exists()
    connectors = [
        path.relative_to(ADDON_DIR)
        for path in sorted(ADDON_DIR.rglob("*.yaml"))
        for doc in load_yaml_documents(path)
        if doc.get("kind") == "Connector"
    ]
    assert connectors == []


def _values(text: str) -> str:
    """Configured values only: comments and operator prompt hints document, they set nothing."""
    return "\n".join(
        line
        for line in text.splitlines()
        if not line.lstrip().startswith("#") and not line.lstrip().startswith("hint:")
    )


def test_addon_names_no_platform_server_address() -> None:
    """No relay and no hand-kept address of another add-on's server in the delivery path."""
    for path in sorted(ADDON_DIR.rglob("*")):
        if not path.is_file() or path.suffix not in {".yaml", ".yml", ".json", ".example"}:
            continue
        text = _values(path.read_text(encoding="utf-8"))
        assert "papaia-studio-link-" not in text, path.name
        for server in PLATFORM_SERVERS:
            assert f"http://{server}" not in text, (path.name, server)
            assert f"https://{server}" not in text, (path.name, server)


def test_platform_catalog_is_the_only_source_and_read_only() -> None:
    """S-03: only the control plane reads the core's catalog, mounted read-only."""
    services = _services()
    control_plane = services["papaia-studio-control-plane"]
    env = control_plane["environment"]
    assert env["PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE"] == CATALOG_FILE
    # The group directory (RE-14, sharing by group) comes from the same read-only mount.
    assert env["PAPAIA_STUDIO_CP_PLATFORM_GROUPS_FILE"] == GROUPS_FILE
    mounts = [str(v) for v in control_plane["volumes"]]
    assert CATALOG_MOUNT in mounts, mounts
    assert not (INTEGRATION_DIR / "papaia-studio-platform").exists()
    for name, other in services.items():
        volumes = [str(v) for v in other.get("volumes") or []]
        # The one-shot action doctor reads the public addresses of the platform
        # surfaces (studio_app_domain), never an offer. The gateway reads the
        # switcher, module names and brand of the console frame (ADR-0084).
        if name not in {
            "papaia-studio-control-plane",
            "papaia-studio-doctor",
            "papaia-studio-gateway",
        }:
            assert not [v for v in volumes if "/run/papaia/platform" in v], name
    gateway = services["papaia-studio-gateway"]
    assert gateway["environment"]["PAPAIA_STUDIO_PLATFORM_CATALOG"] == CATALOG_FILE
    assert CATALOG_MOUNT in [str(v) for v in gateway["volumes"]]
    env_example = (ADDON_DIR / ".env.example").read_text(encoding="utf-8")
    assert "PAPAIA_STUDIO_PLATFORM_DIR" not in env_example


def test_one_allowlist_feeds_gateway_and_control_plane() -> None:
    """Gateway enforcement and control-plane validation never disagree."""
    services = _services()
    gateway = services["papaia-studio-gateway"]["environment"]
    control_plane = services["papaia-studio-control-plane"]["environment"]
    expected = "${PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST:-}"
    assert gateway["PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST"] == expected
    assert control_plane["PAPAIA_STUDIO_CP_TOKEN_ENDPOINT_ALLOWLIST"] == expected


def test_platform_halt_folder_reaches_the_gateway_only_and_read_only() -> None:
    """S-06 no. 3 (ISB-P08): the core's state folder, never the file, read-only, not created."""
    services = _services()
    gateway = services["papaia-studio-gateway"]
    assert gateway["environment"]["PAPAIA_STUDIO_HALT_DIR"] == "/run/papaia-halt"
    mounts = [v for v in gateway["volumes"] if isinstance(v, dict)]
    assert {
        "type": "bind",
        "source": "${PAPAIA_CONFIG_DIR}/state",
        "target": "/run/papaia-halt",
        "read_only": True,
        "bind": {"create_host_path": False},
    } in mounts
    for name, other in services.items():
        if name == "papaia-studio-gateway":
            continue
        assert "/run/papaia-halt" not in str(other.get("volumes") or []), name
