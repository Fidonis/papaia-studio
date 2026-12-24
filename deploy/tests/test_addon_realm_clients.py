"""Studio's Keycloak clients follow the core realm's client table (security 1.2, PLT-11, PLT-58).

The add-on ships one client, ``papaia-studio-gateway`` (sign-in of the shell,
token exchange, never an audience). It carries no fixed audience mapper, no
role scope beyond its own, no ``aud-*`` default scope and no
``offline_access``: which audiences the gateway may exchange for comes from the
confirmed pairings of the core's realm sync, and Studio holds no delegation.
``papaia-studio-builder-mcp`` is not shipped: it is Studio's register client and
the audience of the ``exposes`` entry ``studio.builder``, which the core's realm
sync creates and keeps itself (core 1.10.0, ``tools/lib/realm_sync.py``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, DEPLOY_DIR, load_yaml
from papaia_kit.names import exchange_scope

from papaia_studio_gateway.console_frame import SIGNED_OUT_PATH

KEYCLOAK_DIR = ADDON_DIR / "integration" / "infra" / "keycloak"
GATEWAY = KEYCLOAK_DIR / "papaia-studio-gateway.json"
BUILDER_CLIENT = "papaia-studio-builder-mcp"
ROLES = KEYCLOAK_DIR / "papaia-studio-realm-roles.json"
SCOPE_KEYS = ("defaultClientScopes", "optionalClientScopes")
CATALOG_EXAMPLE = DEPLOY_DIR.parent / "docs" / "contracts" / "examples"
CATALOG_EXAMPLE = CATALOG_EXAMPLE / "platform-services.example.json"


def _client(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


@pytest.mark.parametrize("path", [GATEWAY], ids=lambda p: p.stem)
def test_client_has_no_fixed_audience_and_no_delegation(path: Path) -> None:
    client = _client(path)
    assert client["clientId"] == path.stem
    assert client["fullScopeAllowed"] is False
    assert client["publicClient"] is False
    assert client["implicitFlowEnabled"] is False
    assert client["directAccessGrantsEnabled"] is False
    assert client["serviceAccountsEnabled"] is False
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"
    mappers = {m["protocolMapper"] for m in client.get("protocolMappers", [])}
    assert "oidc-audience-mapper" not in mappers
    assert "oidc-claims-param-token-mapper" not in mappers
    # Both lists explicit: left out, Keycloak assigns the realm's defaults,
    # whose optional scopes include offline_access.
    assert all(key in client for key in SCOPE_KEYS)
    scopes = [scope for key in SCOPE_KEYS for scope in client[key]]
    assert "offline_access" not in scopes
    # aud-* scopes come only from confirmed pairings, assigned by the realm sync.
    assert not [scope for scope in scopes if scope.startswith("aud-")]
    assert client["attributes"].get("backchannel.logout.revoke.offline.tokens") in (None, "false")


def test_gateway_exchanges_tokens() -> None:
    attributes = _client(GATEWAY)["attributes"]
    assert attributes["standard.token.exchange.enabled"] == "true"


def test_the_builder_client_is_left_to_the_core() -> None:
    """The core creates the client of a declared audience; a shipped copy would be a
    second description of it (and the core never imported it: no client secret)."""
    assert not (KEYCLOAK_DIR / f"{BUILDER_CLIENT}.json").exists()
    manifest = load_yaml(ADDON_DIR / "papaia-app.yaml")
    (builder,) = [e for e in manifest["exposes"] if e["kind"] == "mcp"]
    assert builder["audience"] == BUILDER_CLIENT
    keycloak = manifest["integration"]["keycloak"]
    assert not any(BUILDER_CLIENT in path for path in keycloak["clients"])
    assert not any(BUILDER_CLIENT in path for path in keycloak["client_secrets"])


def test_gateway_ends_sessions_on_back_channel_logout() -> None:
    """PLT-29: signing out anywhere ends the Studio session (ADR-0036)."""
    client = _client(GATEWAY)
    assert client["attributes"]["backchannel.logout.url"] == "/gw/v1/auth/backchannel-logout"
    assert client["attributes"]["backchannel.logout.session.required"] == "true"
    assert client["frontchannelLogout"] is False


def test_manifest_ships_the_gateway_client_only() -> None:
    manifest = load_yaml(ADDON_DIR / "papaia-app.yaml")
    clients = manifest["integration"]["keycloak"]["clients"]
    assert clients == ["integration/infra/keycloak/papaia-studio-gateway.json"]


def test_exchange_audiences_are_register_names() -> None:
    """Every audience a catalog connection is exchanged for is a valid register audience."""
    catalog = json.loads(CATALOG_EXAMPLE.read_text(encoding="utf-8"))
    audiences = {e["audience"] for e in catalog["services"] if e["kind"] == "mcp"}
    assert audiences
    for audience in audiences:
        assert exchange_scope(audience) == f"aud-{audience}"


def test_gateway_signs_in_with_its_registered_callback() -> None:
    client = _client(GATEWAY)
    assert client["standardFlowEnabled"] is True
    assert client["redirectUris"] == ["/gw/v1/auth/callback"]


def test_every_studio_role_is_in_the_gateway_token_scope() -> None:
    """With ``fullScopeAllowed: false`` the ``roles`` mapper emits only roles in the
    client's token scope; the gateway reads its governance roles from that claim."""
    reference = _client(ROLES)
    names = [role["name"] for role in reference["roles"]]
    assert len(names) == len(set(names))
    mappings = reference["scopeMappings"]
    assert mappings == [{"client": "papaia-studio-gateway", "roles": names}]
    # The builder client gets no governance role.
    assert all(entry["client"] != BUILDER_CLIENT for entry in mappings)


def test_gateway_reads_roles_from_its_scoped_role_mapper() -> None:
    """Only the realm-role mapper limited by the token scope writes ``roles``."""
    mappers = [
        m for m in _client(GATEWAY)["protocolMappers"] if m["config"].get("claim.name") == "roles"
    ]
    assert [m["protocolMapper"] for m in mappers] == ["oidc-usermodel-realm-role-mapper"]


# Keycloak stores a client description in a column of 255 characters; a longer
# one fails the realm sync of the core when it creates the client.
KEYCLOAK_DESCRIPTION_MAX = 255


@pytest.mark.parametrize("path", sorted(KEYCLOAK_DIR.glob("*.json")), ids=lambda p: p.name)
def test_every_shipped_description_fits_keycloak(path: Path) -> None:
    def descriptions(node: Any) -> list[str]:
        if isinstance(node, dict):
            found = [v for k, v in node.items() if k == "description" and isinstance(v, str)]
            return found + [d for v in node.values() for d in descriptions(v)]
        if isinstance(node, list):
            return [d for v in node for d in descriptions(v)]
        return []

    for text in descriptions(json.loads(path.read_text(encoding="utf-8"))):
        assert len(text) <= KEYCLOAK_DESCRIPTION_MAX, text


def test_gateway_reads_groups_by_full_path() -> None:
    """Two groups may bear one name; ``platform/groups.json`` lists them by path."""
    (mapper,) = [m for m in _client(GATEWAY)["protocolMappers"] if m["name"] == "groups"]
    assert mapper["config"]["full.path"] == "true"


def test_signing_out_comes_back_to_the_page_the_gateway_names() -> None:
    """The realm sync admits exactly the declared paths; any other ends in Keycloak's error page."""
    manifest = load_yaml(ADDON_DIR / "papaia-app.yaml")
    (entry,) = manifest["client_addresses"]
    attributes = _client(GATEWAY)["attributes"]
    assert entry["client"] == "papaia-studio-gateway"
    assert entry["host_key"] in {host["host_key"] for host in manifest["integration"]["nginx"]}
    assert entry["post_logout"] == [SIGNED_OUT_PATH]
    assert entry["redirects"] == _client(GATEWAY)["redirectUris"]
    assert entry["backchannel_logout"] == attributes["backchannel.logout.url"]
