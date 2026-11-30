"""The identity provider over the platform network, never over a route off the host (STU-13).

The issuer stays the browser-facing URL (issuer check, redirect, ``Host``);
only the connection goes to the provider's internal origin.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from papaia_studio_gateway.backchannel import outbound_client
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.hardening import security_findings
from papaia_studio_gateway.oidc import OidcClient

KEY = "A" * 43 + "="
ISSUER = "https://id.example.com/realms/papaia"
INTERNAL = "https://keycloak:8443/realms/papaia"
BASE = {
    "PAPAIA_STUDIO_PUBLIC_URL": "https://studio.example.com",
    "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio-gateway",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY,
    "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY,
    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp:8080",
}


def _discovery() -> dict[str, object]:
    endpoints = f"{ISSUER}/protocol/openid-connect"
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{endpoints}/auth",
        "token_endpoint": f"{endpoints}/token",
        "jwks_uri": f"{endpoints}/certs",
        "id_token_signing_alg_values_supported": ["RS256"],
    }


def test_the_backchannel_origin_is_validated() -> None:
    settings = load_settings(
        BASE | {"PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN": "https://keycloak:8443"}
    )
    assert settings.oidc_backchannel_origin == "https://keycloak:8443"
    assert load_settings(BASE).oidc_backchannel_origin is None
    for bad in ("https://keycloak:8443/realms/papaia", "keycloak:8443", "https://u:p@keycloak"):
        with pytest.raises(ConfigError):
            load_settings(BASE | {"PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN": bad})


def test_a_plain_http_backchannel_is_a_kritis_finding() -> None:
    settings = load_settings(
        BASE | {"PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN": "http://keycloak:8080"}
    )
    names = {f.setting for f in security_findings(settings)}
    assert "PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN" in names
    secure = load_settings(
        BASE | {"PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN": "https://keycloak:8443"}
    )
    assert "PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN" not in {
        f.setting for f in security_findings(secure)
    }


async def test_discovery_token_and_keys_go_to_the_internal_origin() -> None:
    settings = load_settings(
        BASE | {"PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN": "https://keycloak:8443"}
    )
    with respx.mock(assert_all_called=True) as router:
        discovery = router.get(f"{INTERNAL}/.well-known/openid-configuration").respond(
            200, json=_discovery()
        )
        token = router.post(f"{INTERNAL}/protocol/openid-connect/token").respond(
            200, json={"access_token": "a", "token_type": "Bearer", "expires_in": 60}
        )
        async with outbound_client(settings) as http:
            client = OidcClient(
                http,
                issuer=ISSUER,
                client_id="papaia-studio-gateway",
                client_secret="s",  # noqa: S106 - test value
                redirect_uri="https://studio.example.com/gw/v1/auth/callback",
                scopes=("openid",),
            )
            meta = await client.metadata()
            await client.refresh("r")
    # The public URLs stay what the protocol sees: issuer, browser endpoints, Host.
    assert meta.issuer == ISSUER
    assert meta.authorization_endpoint.startswith(ISSUER)
    assert meta.token_endpoint.startswith(ISSUER)
    assert discovery.calls.last.request.headers["host"] == "id.example.com"
    assert token.calls.last.request.headers["host"] == "id.example.com"


async def test_other_hosts_are_not_redirected() -> None:
    settings = load_settings(
        BASE | {"PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN": "https://keycloak:8443"}
    )
    with respx.mock(assert_all_called=True) as router:
        other = router.get("https://mcp.example.com/health").respond(200)
        async with outbound_client(settings) as http:
            response = await http.get("https://mcp.example.com/health")
    assert response.status_code == 200
    assert other.calls.last.request.url.host == "mcp.example.com"


async def test_without_a_backchannel_the_issuer_is_called_directly() -> None:
    with respx.mock(assert_all_called=True) as router:
        public = router.get(f"{ISSUER}/.well-known/openid-configuration").respond(
            200, json=_discovery()
        )
        async with outbound_client(load_settings(BASE)) as http:
            response = await http.get(f"{ISSUER}/.well-known/openid-configuration")
    assert response.status_code == 200
    assert public.called


def test_the_client_keeps_its_timeout_and_never_follows_redirects() -> None:
    settings = load_settings(
        BASE | {"PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN": "https://keycloak:8443"}
    )
    http = outbound_client(settings)
    assert http.follow_redirects is False
    assert http.timeout == httpx.Timeout(settings.connector_timeout)
