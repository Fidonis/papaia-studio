"""Transport rule for identity provider endpoints (https, loopback exception)."""

from __future__ import annotations

import httpx
import pytest
import respx

from papaia_studio_gateway.oidc import OidcClient, OidcError


def _discovery(issuer: str, base: str) -> dict[str, object]:
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{base}/auth",
        "token_endpoint": f"{base}/token",
        "jwks_uri": f"{base}/certs",
        "id_token_signing_alg_values_supported": ["RS256"],
    }


async def _metadata(issuer: str, base: str) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{issuer}/.well-known/openid-configuration").respond(
            200, json=_discovery(issuer, base)
        )
        async with httpx.AsyncClient() as http:
            client = OidcClient(
                http,
                issuer=issuer,
                client_id="papaia-studio-gateway",
                client_secret="s",  # noqa: S106 - test value
                redirect_uri="https://tools.example.com/gw/v1/auth/callback",
                scopes=("openid",),
            )
            await client.metadata()


@pytest.mark.parametrize(
    "issuer",
    [
        "https://idp.example.com/realms/t",
        "http://localhost:8180/realms/t",
        "http://127.0.0.1:8180/realms/t",
        # RFC 6761: *.localhost never names a public host (dev Compose stack).
        "http://auth.localhost:8180/realms/t",
    ],
)
async def test_https_and_loopback_names_are_accepted(issuer: str) -> None:
    await _metadata(issuer, issuer + "/protocol/openid-connect")


@pytest.mark.parametrize(
    "issuer",
    [
        "http://idp.example.com/realms/t",
        # A public name that merely contains "localhost" is not loopback.
        "http://localhost.example.com/realms/t",
        "http://evil-localhost/realms/t",
    ],
)
async def test_plain_http_to_other_hosts_is_refused(issuer: str) -> None:
    with pytest.raises(OidcError, match="https"):
        await _metadata(issuer, issuer + "/protocol/openid-connect")
