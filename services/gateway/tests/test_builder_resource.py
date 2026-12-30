# SPDX-License-Identifier: MIT
# Copyright Fidonis GmbH and contributors
"""Gateway and builder server agree on the address that is the token audience."""

from __future__ import annotations

from gateway_testkit import BUILDER_MCP_SECRET, ISSUER, PUBLIC_URL

from papaia_studio_gateway import bootstrap
from papaia_studio_gateway.config import Settings, load_settings

ENV = {
    "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC_URL,
    "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio-gateway",
    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp.internal",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": "A" * 43 + "=",
    "PAPAIA_STUDIO_PSEUDONYM_KEY": "B" * 43 + "=",
    "PAPAIA_STUDIO_BUILDER_MCP_CLIENT_SECRET": BUILDER_MCP_SECRET,
}
OWN_HOST = "https://builder.example.com/mcp"
BUILDER_CLIENTS = ("papaia-studio-builder", "papaia-studio-builder-mcp")


def _settings(**extra: str) -> Settings:
    return load_settings(ENV | extra)


def test_the_address_defaults_to_the_path_below_the_public_url() -> None:
    settings = _settings()
    assert bootstrap.builder_resource(settings) == PUBLIC_URL + "/builder/mcp"


def test_a_server_on_its_own_host_is_the_audience_of_both_clients() -> None:
    settings = _settings(PAPAIA_STUDIO_BUILDER_RESOURCE_URL=OWN_HOST + "/")
    assert bootstrap.builder_resource(settings) == OWN_HOST
    clients = bootstrap.oauth_clients(settings)
    for name in BUILDER_CLIENTS:
        assert clients[name].audience == OWN_HOST
        assert OWN_HOST in clients[name].resources
