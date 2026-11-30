"""The builder MCP server reaches the gateway on the app network, not over a route off the host.

The gateway stays the authorization server at the Studio URL (issuer, resource,
``Host``); only the connection goes to the gateway's internal origin (STU-13).
"""

from __future__ import annotations

import pytest
import respx

from papaia_studio_builder_mcp.server import outbound_client
from papaia_studio_builder_mcp.settings import BuilderSettings, SettingsError

PUBLIC = "https://studio.example.com"
INTERNAL = "http://papaia-studio-gateway:8080"
ENV = {
    "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC,
    "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET": "s",
}


def test_the_gateway_origin_is_optional_and_validated() -> None:
    assert BuilderSettings.from_env(ENV).gateway_origin is None
    settings = BuilderSettings.from_env(ENV | {"PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN": INTERNAL})
    assert settings.gateway_origin == INTERNAL
    for bad in (f"{INTERNAL}/gw", "papaia-studio-gateway:8080", "ftp://gateway"):
        with pytest.raises(SettingsError, match="PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN"):
            BuilderSettings.from_env(ENV | {"PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN": bad})


async def test_calls_to_the_studio_url_go_to_the_gateway_on_the_app_network() -> None:
    settings = BuilderSettings.from_env(ENV | {"PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN": INTERNAL})
    with respx.mock(assert_all_called=True) as router:
        metadata = router.get(f"{INTERNAL}/.well-known/oauth-authorization-server").respond(
            200, json={"issuer": PUBLIC}
        )
        api = router.get(f"{INTERNAL}/api/v1/apps").respond(200, json=[])
        async with outbound_client(settings) as http:
            await http.get(f"{PUBLIC}/.well-known/oauth-authorization-server")
            await http.get(f"{PUBLIC}/api/v1/apps")
    assert metadata.calls.last.request.headers["host"] == "studio.example.com"
    assert api.calls.last.request.headers["host"] == "studio.example.com"


async def test_without_a_gateway_origin_the_studio_url_is_called() -> None:
    settings = BuilderSettings.from_env(ENV)
    with respx.mock(assert_all_called=True) as router:
        public = router.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(200)
        async with outbound_client(settings) as http:
            await http.get(f"{PUBLIC}/.well-known/oauth-authorization-server")
    assert public.called
