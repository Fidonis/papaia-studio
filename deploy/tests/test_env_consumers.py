"""Every ``PAPAIA_STUDIO_*`` variable a deployment sets is read by its component.

The components were written independently, and each owns its configuration
names (the control plane uses its own ``PAPAIA_STUDIO_CP_`` prefix, the gateway
derives names from its settings model, the other services read literal
names). A variable that no code reads is silently ignored at runtime, so a
renamed or misspelt setting would leave a service on its default (for
example an unverified token issuer). This test derives the names each
component actually reads from its source code and compares them with the
Compose files and the Helm templates.

Only a small set of shared variables may be handed to every component
uniformly (``SHARED``); everything else must have a consumer.
"""

from __future__ import annotations

import ast
import re
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, DEPLOY_DIR, HELM_DIR, iter_services, load_yaml

REPO = DEPLOY_DIR.parent
LITERAL = re.compile(r"PAPAIA_STUDIO_[A-Z0-9_]*[A-Z0-9]")
HELM_ENV_NAME = re.compile(r"name:\s*(PAPAIA_STUDIO_[A-Z0-9_]+)")

# Handed to every component by the deployments for uniformity; a component
# that has no use for one of them ignores it.
SHARED = frozenset(
    {
        "PAPAIA_STUDIO_LOG_LEVEL",
        "PAPAIA_STUDIO_LOG_FORMAT",
        "PAPAIA_STUDIO_PUBLIC_URL",
        "PAPAIA_STUDIO_USERCONTENT_URL",
        "PAPAIA_STUDIO_TENANT_DEFAULT",
        "PAPAIA_STUDIO_SYSLOG_TARGET",
        "PAPAIA_STUDIO_OTEL_EXPORTER_OTLP_ENDPOINT",
        # ADR-0068: the console (static files) has no setting the profile refuses.
        "PAPAIA_STUDIO_SECURITY_PROFILE",
    }
)

# Component -> directory whose sources define what it reads.
SOURCES = {
    "control-plane": REPO / "services/control-plane/src/papaia_studio_control_plane",
    "gateway": REPO / "services/gateway/src/papaia_studio_gateway",
    "app-host": REPO / "services/app-host/src/papaia_studio_app_host",
    "demo-connector": REPO / "services/demo-connector/src/papaia_studio_demo_connector",
    "builder-mcp": REPO / "packages/builder-mcp/src/papaia_studio_builder_mcp",
    "console": REPO / "apps/console",
}

# Settings models whose environment names are derived from field names.
SETTINGS_MODELS = {
    "control-plane": (SOURCES["control-plane"] / "settings.py", "PAPAIA_STUDIO_CP_"),
    "gateway": (SOURCES["gateway"] / "config.py", "PAPAIA_STUDIO_"),
}

# The gateway resolves credentials from the policy bundle only through this
# prefix (``env:PAPAIA_STUDIO_SECRET_<NAME>``), so any name below it is consumed.
DYNAMIC_PREFIXES = {"gateway": ("PAPAIA_STUDIO_SECRET_",)}


def _settings_fields(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Settings":
            return {
                stmt.target.id
                for stmt in node.body
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
            }
    raise AssertionError(f"no Settings class in {path}")


@cache
def consumed(component: str) -> frozenset[str]:
    """Environment names a component reads (literals plus settings fields)."""
    root = SOURCES[component]
    files = [
        p
        for p in root.rglob("*")
        if p.is_file()
        and p.suffix in {".py", ".sh", ".template", ".conf", ""}
        and "node_modules" not in p.parts
    ]
    names = {name for p in files for name in LITERAL.findall(p.read_text(encoding="utf-8"))}
    if component in SETTINGS_MODELS:
        path, prefix = SETTINGS_MODELS[component]
        for field in _settings_fields(path):
            names.add(f"{prefix}{field.upper()}")
            names.add(f"{prefix}{field.upper()}_FILE")
    return frozenset(names)


def _unconsumed(component: str, variables: set[str]) -> list[str]:
    reads = consumed(component)
    prefixes = DYNAMIC_PREFIXES.get(component, ())
    return sorted(
        v
        for v in variables
        if v.startswith("PAPAIA_STUDIO_")
        and v not in SHARED
        and v not in reads
        and not v.startswith(prefixes)
    )


def _compose_cases() -> list[tuple[str, str, str]]:
    cases: list[tuple[str, str, str]] = []
    for label, path, strip in (
        ("standalone", COMPOSE_DIR / "docker-compose.yml", ""),
        ("papaia-addon", ADDON_DIR / "docker-compose.yml", "papaia-studio-"),
    ):
        compose: dict[str, Any] = load_yaml(path)
        for name, _service in iter_services(compose):
            component = name.removeprefix(strip)
            component = "control-plane" if component == "migrate" else component
            if component in SOURCES:
                cases.append((label, name, component))
    return cases


COMPOSE_CASES = _compose_cases()


@pytest.mark.parametrize(
    ("label", "service", "component"),
    COMPOSE_CASES,
    ids=[f"{label}:{service}" for label, service, _ in COMPOSE_CASES],
)
def test_compose_variables_have_a_consumer(label: str, service: str, component: str) -> None:
    path = COMPOSE_DIR if label == "standalone" else ADDON_DIR
    compose: dict[str, Any] = load_yaml(path / "docker-compose.yml")
    environment = dict(iter_services(compose))[service].get("environment", {})
    missing = _unconsumed(component, set(environment))
    assert not missing, f"{service} sets variables nobody reads: {missing}"


def _helm_helper(name: str) -> str:
    text = (HELM_DIR / "templates" / "_helpers.tpl").read_text(encoding="utf-8")
    start = text.index(f'{{{{- define "{name}" -}}}}')
    return text[start : text.index("{{- end }}", start)]


HELM_TEMPLATES = {
    "control-plane.yaml": "control-plane",
    "migration-job.yaml": "control-plane",
    "gateway.yaml": "gateway",
    "app-host.yaml": "app-host",
    "demo-connector.yaml": "demo-connector",
    "builder-mcp.yaml": "builder-mcp",
    "console.yaml": "console",
}


@pytest.mark.parametrize(("template", "component"), sorted(HELM_TEMPLATES.items()))
def test_helm_variables_have_a_consumer(template: str, component: str) -> None:
    text = (HELM_DIR / "templates" / template).read_text(encoding="utf-8")
    for helper in ("papaia-studio.commonEnv", "papaia-studio.controlPlaneEnv"):
        if f'include "{helper}"' in text:
            text += _helm_helper(helper)
    missing = _unconsumed(component, set(HELM_ENV_NAME.findall(text)))
    assert not missing, f"{template} sets variables nobody reads: {missing}"


def test_consumer_scan_finds_known_names() -> None:
    """Guard against a scan that silently finds nothing."""
    assert "PAPAIA_STUDIO_CP_DATABASE_URL" in consumed("control-plane")
    assert "PAPAIA_STUDIO_OIDC_ISSUER" in consumed("gateway")
    assert "PAPAIA_STUDIO_SHELL_ORIGIN" in consumed("app-host")
    assert "PAPAIA_STUDIO_GATEWAY_ISSUER" in consumed("demo-connector")
    assert "PAPAIA_STUDIO_USERCONTENT_URL" in consumed("console")


@pytest.mark.parametrize("folder", [COMPOSE_DIR, ADDON_DIR], ids=["compose", "add-on"])
def test_the_gateway_knows_the_builder_server(folder: Path) -> None:
    """Both sides get one secret: without it at the gateway no person reaches the builder server."""
    services = dict(iter_services(load_yaml(folder / "docker-compose.yml")))
    prefix = "papaia-studio-" if folder == ADDON_DIR else ""
    server = services[prefix + "builder-mcp"]["environment"]["PAPAIA_STUDIO_BUILDER_CLIENT_SECRET"]
    gateway = services[prefix + "gateway"]["environment"]
    assert "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET" in server
    assert gateway["PAPAIA_STUDIO_BUILDER_MCP_CLIENT_SECRET"] == server


def test_the_chart_gives_the_gateway_the_builder_secret() -> None:
    template = (HELM_DIR / "templates" / "gateway.yaml").read_text(encoding="utf-8")
    line = next(
        entry
        for entry in template.splitlines()
        if "PAPAIA_STUDIO_BUILDER_MCP_CLIENT_SECRET" in entry
    )
    assert '"key" "builder-client-secret"' in line
