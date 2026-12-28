"""Client contracts: control-plane OpenAPI, gateway OAuth endpoints, channel allowlist.

ADR-0018 makes the services own their contracts; ADR-0022 records how the CLI
and the builder MCP server follow them. These tests read the committed
sources of the other components on every run, so a change on either side
fails here instead of in production:

* every route the clients call exists in ``services/control-plane/openapi.json``
  (the fake control plane additionally validates each request and response);
* the clients never call a route that publishes, promotes, rolls back or
  approves;
* the gateway serves the OAuth endpoints the CLI and builder discover, and
  its channel allowlist admits every route they need.

Gaps that another component still has to close are listed *exactly* in
``KNOWN_GAPS``: a gap that is closed fails the test too, so the list is
trimmed as soon as the integration lands.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from fake_control_plane import SERVED_ROUTES
from openapi_contract import REPO_ROOT, contract

from papaia_studio_core.channels import channel_allows

GATEWAY_SRC = REPO_ROOT / "services" / "gateway" / "src" / "papaia_studio_gateway"
CLI_SRC = REPO_ROOT / "packages" / "cli" / "src" / "papaia_studio_cli"
BUILDER_SRC = REPO_ROOT / "packages" / "builder-mcp" / "src" / "papaia_studio_builder_mcp"

#: Every control-plane route the CLI or the builder MCP server may call.
CLIENT_ROUTES = {
    "GET /api/v1/me",
    "GET /api/v1/apps",
    "POST /api/v1/apps",
    "GET /api/v1/apps/similar",
    "GET /api/v1/apps/{app_id}",
    "GET /api/v1/apps/{app_id}/drafts",
    "POST /api/v1/apps/{app_id}/drafts",
    "GET /api/v1/apps/{app_id}/drafts/{draft}/publish-preview",
    "GET /api/v1/apps/{app_id}/commits",
    "POST /api/v1/apps/{app_id}/commits",
    "GET /api/v1/apps/{app_id}/commits/{sha}/files",
    "GET /api/v1/apps/{app_id}/commits/{sha}/files/{path}",
    "GET /api/v1/apps/{app_id}/releases",
    "GET /api/v1/apps/{app_id}/releases/{release_id}",
    "GET /api/v1/connectors",
    "PUT /api/v1/connectors/{name}",
    "GET /api/v1/connectors/{name}/tools",
    "PUT /api/v1/connectors/{name}/tools",
    "GET /api/v1/views",
    "PUT /api/v1/views/{name}",
    "GET /api/v1/llm-models",
    "PUT /api/v1/llm-models/{alias}",
    "GET /api/v1/data-sources",
    "PUT /api/v1/data-sources/{name}",
    "GET /api/v1/presets",
    "POST /api/v1/policies",
    "GET /api/v1/config/{collection}",
    "PUT /api/v1/config/{collection}/{name}",
}
#: Routes that make something live or approve it: console only (spec principle 8).
FORBIDDEN = re.compile(r"(:promote|:rollback|:approve|:reject|/reviews)|^POST .*/releases$")

#: Routes the CLI needs that the gateway's ``cli`` channel allowlist does not admit yet.
KNOWN_CHANNEL_GAPS: set[tuple[str, str, str]] = set()
#: Gateway OAuth endpoints (RFC 8414 metadata) not yet routed by the gateway.
KNOWN_ROUTE_GAPS: set[str] = set()


def _string_constants(directory: Path) -> set[str]:
    found: set[str] = set()
    for source in directory.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text("utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(node.value)
            elif isinstance(node, ast.JoinedStr):
                found.add(
                    "".join(
                        v.value
                        if isinstance(v, ast.Constant) and isinstance(v.value, str)
                        else "{}"
                        for v in node.values
                    )
                )
    return found


# -- control plane --------------------------------------------------
def test_client_routes_exist_in_openapi() -> None:
    missing = CLIENT_ROUTES - contract().routes()
    assert missing == set(), f"routes gone from openapi.json: {sorted(missing)}"


def test_client_routes_never_publish() -> None:
    assert [r for r in CLIENT_ROUTES if FORBIDDEN.search(r)] == []
    # The publishing routes still exist; the clients simply never name them.
    publishing = {r for r in contract().routes() if FORBIDDEN.search(r)}
    assert "POST /api/v1/apps/{app_id}/releases" in publishing


@pytest.mark.parametrize("directory", [CLI_SRC, BUILDER_SRC], ids=["cli", "builder"])
def test_sources_name_no_publishing_route(directory: Path) -> None:
    offending = {
        s for s in _string_constants(directory) if re.search(r":(promote|rollback|approve)", s)
    }
    assert offending == set()


def test_fake_serves_exactly_the_client_routes() -> None:
    """The fake refuses every other route, so no test can quietly use one."""
    assert set(SERVED_ROUTES) == CLIENT_ROUTES


# -- gateway OAuth --------------------------------------------------
def _gateway_routes() -> set[str]:
    """Routes declared anywhere in the gateway package.

    Route groups live in their own ``routes_*.py`` modules that register on the
    application object, so every module is scanned, not only ``app.py``.
    """
    routes: set[str] = set()
    for module in GATEWAY_SRC.glob("*.py"):
        source = module.read_text("utf-8")
        routes |= set(
            re.findall(r'@(?:app|router)\.(?:get|post|put|delete|api_route)\(\s*"([^"]+)"', source)
        )
    return routes


def _oauth_metadata_paths() -> dict[str, str]:
    source = (GATEWAY_SRC / "oauth.py").read_text("utf-8")
    return dict(re.findall(r'"(\w+_endpoint)": f"\{base\}(/[^"]+)"', source))


def test_gateway_publishes_the_endpoints_the_clients_use() -> None:
    paths = _oauth_metadata_paths()
    for name in (
        "device_authorization_endpoint",
        "token_endpoint",
        "introspection_endpoint",
        "revocation_endpoint",
    ):
        assert name in paths, f"gateway metadata lacks {name}"
    source = (GATEWAY_SRC / "oauth.py").read_text("utf-8")
    for grant in ("device_code", "token-exchange", "refresh_token"):
        assert grant in source
    # The claims the builder MCP server requires are in the introspection body.
    for claim in ('"ty_channel"', '"ty_class_ceiling"', '"aud"', '"iss"', '"client_id"'):
        assert claim in source
    # Client identifiers agree on both sides.
    assert '"papaia-studio-cli"' in (CLI_SRC / "oauth.py").read_text("utf-8")
    assert "papaia-studio-builder-mcp" in source


def test_gateway_routes_the_oauth_endpoints() -> None:
    expected = {"/.well-known/oauth-authorization-server", *_oauth_metadata_paths().values()}
    missing = expected - _gateway_routes()
    assert missing == KNOWN_ROUTE_GAPS, (
        "update KNOWN_ROUTE_GAPS: the gateway now routes "
        f"{sorted(KNOWN_ROUTE_GAPS - missing)}; still missing {sorted(missing)}"
    )


# -- gateway channel allowlist --------------------------------------------------
# The rule table lives in ``papaia_studio_core.channels`` (ADR-0030), shared by the
# gateway and the control plane, so the CLI checks it directly.


def _concrete(route: str) -> tuple[str, str]:
    method, template = route.split(" ", 1)
    path = template.removeprefix("/api/v1/")
    path = re.sub(r"\{path\}", "lib/app.js", path)
    path = re.sub(r"\{sha\}", "a" * 40, path)
    path = re.sub(r"\{name\}|\{alias\}", "erp", path)
    path = re.sub(r"\{[^}]+\}", "6f1b8a2e-55c4-4c8f-9a37-111111111111", path)
    return method, path


#: Builder routes: the builder never writes configuration or reads data sources.
BUILDER_ROUTES = {
    r
    for r in CLIENT_ROUTES
    if r.startswith("GET ") or "/apps" in r
    if "data-sources" not in r and "policies" not in r and "/config/" not in r
}


def test_channel_allowlist_admits_client_routes() -> None:
    def allowed(channel: str, method: str, path: str) -> bool:
        return channel_allows(channel, method, path)

    refused = set()
    for channel, routes in (("cli", CLIENT_ROUTES), ("builder", BUILDER_ROUTES)):
        for route in routes:
            method, path = _concrete(route)
            if not allowed(channel, method, path):
                refused.add((channel, method, path))
    assert refused == KNOWN_CHANNEL_GAPS, (
        f"update KNOWN_CHANNEL_GAPS: refused now {sorted(refused)}"
    )
    # And the allowlist refuses what must stay console-only.
    for path in (
        "apps/x/releases",
        "apps/x/releases/y:promote",
        "apps/x/releases/y:rollback",
        "reviews/x:approve",
        "policies/x:approve",
    ):
        assert not allowed("cli", "POST", path)
