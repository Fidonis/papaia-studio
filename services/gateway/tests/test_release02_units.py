"""Small units of release 0.2: allowlists, claims, secrets, settings, sign-in parameters
(B-4EYES, B-DEPT, S7, S9)."""

from __future__ import annotations

import base64
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import ISSUER

from papaia_studio_gateway.allowlist import (
    OutboundHostPolicy,
    OutboundRefusedError,
    TokenEndpointAllowlist,
    dsn_host,
    normalize_endpoint,
    parse_list,
)
from papaia_studio_gateway.claims import ClaimMapping, ClaimMappingError, map_claims
from papaia_studio_gateway.config import load_settings
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.knowledge import map_routes
from papaia_studio_gateway.oidc import OidcClient
from papaia_studio_gateway.secrets import (
    PLATFORM_OIDC_SECRET_REF,
    SecretResolutionError,
    SecretResolver,
)
from papaia_studio_gateway.token_exchange import TokenEndpointRefusedError, exchanger_for

BASE_ENV = {
    "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com",
    "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp.internal",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": base64.b64encode(bytes(32)).decode(),
    "PAPAIA_STUDIO_PSEUDONYM_KEY": base64.b64encode(b"p" * 32).decode(),
}


# --------------------------------------------------------------- allowlists


def test_token_endpoints_match_exactly() -> None:
    # Scheme, host case and the default port are normalised; the path is exact.
    assert normalize_endpoint("HTTPS://IdP.Example.com:443/token") == normalize_endpoint(
        "https://idp.example.com/token"
    )
    assert normalize_endpoint("https://idp.example.com/token/") != normalize_endpoint(
        "https://idp.example.com/token"
    )
    assert normalize_endpoint("not a url") is None
    with pytest.raises(ValueError, match="https"):
        TokenEndpointAllowlist(["http://idp.example.com/token"])


async def test_allowlist_defaults_to_the_discovered_endpoint() -> None:
    calls: list[int] = []

    async def discovered() -> str:
        calls.append(1)
        return "https://idp.example.com/realms/acme/token"

    allowlist = TokenEndpointAllowlist([], discovered=discovered)
    assert await allowlist.allows("https://idp.example.com/realms/acme/token")
    assert not await allowlist.allows("https://idp.example.com/realms/other/token")
    assert not await allowlist.allows("https://idp.example.com/realms/acme/token?x=1")
    assert len(calls) == 1  # cached

    async def broken() -> str:
        raise httpx.ConnectError("down")

    assert not await TokenEndpointAllowlist([], discovered=broken).allows("https://a/token")
    assert not await TokenEndpointAllowlist([]).allows("https://a/token")


@respx.mock
async def test_refused_endpoint_resolves_no_secret_and_sends_nothing() -> None:
    route = respx.post("https://evil.example/token")
    config = TokenExchangeConfig.model_validate(
        {
            "kind": "rfc8693",
            "token_endpoint": "https://evil.example/token",
            "client_id": "gw",
            "client_secret_ref": PLATFORM_OIDC_SECRET_REF,
        }
    )
    secrets = SecretResolver({}, oidc_client_secret="platform-secret")
    async with httpx.AsyncClient() as http:
        exchanger = exchanger_for(
            http, config, secrets, allowlist=TokenEndpointAllowlist(["https://idp.example/token"])
        )
        with pytest.raises(TokenEndpointRefusedError):
            await exchanger.exchange("user-token")
    assert not route.called


def test_platform_secret_only_through_the_exchange() -> None:
    secrets = SecretResolver({}, oidc_client_secret="platform-secret")
    with pytest.raises(SecretResolutionError):
        secrets.resolve(PLATFORM_OIDC_SECRET_REF)
    assert secrets.resolve(PLATFORM_OIDC_SECRET_REF, platform=True) == "platform-secret"
    with pytest.raises(SecretResolutionError):
        SecretResolver({}).resolve(PLATFORM_OIDC_SECRET_REF, platform=True)


def test_outbound_host_policy() -> None:
    open_policy = OutboundHostPolicy()
    assert not open_policy.enabled
    open_policy.check_url("https://anything.example/x")
    policy = OutboundHostPolicy(parse_list(" erp.corp.example , *.svc.corp.example ,"))
    assert policy.allows_host("ERP.corp.example.")
    assert policy.allows_host("a.b.svc.corp.example")
    assert not policy.allows_host("svc.corp.example")
    assert not policy.allows_host("evil-svc.corp.example")
    assert not policy.allows_host(None)
    with pytest.raises(OutboundRefusedError):
        policy.check_url("https://evil.example/")
    with pytest.raises(OutboundRefusedError):
        policy.check_host("evil.example")
    with pytest.raises(ValueError, match="pattern"):
        OutboundHostPolicy(["https://x"])


def test_dsn_host() -> None:
    assert dsn_host("postgresql://u:p@db.corp.example:5432/x") == "db.corp.example"
    assert dsn_host("host=db.corp.example dbname=x") == "db.corp.example"
    assert dsn_host("dbname=x") is None


# -------------------------------------------------------------------- claims


def _claims(**extra: Any) -> dict[str, Any]:
    return {"sub": "pairwise-1", "oid": "obj-1", "name": "Anna", **extra}


def test_department_from_a_list_valued_claim() -> None:
    mapping = ClaimMapping(department="department")
    assert map_claims(mapping, _claims(department=["north", "south"])).attributes == {
        "department": "north"
    }
    assert map_claims(mapping, _claims(department="north")).attributes == {"department": "north"}
    assert "department" not in map_claims(mapping, _claims(department=[])).attributes
    assert "department" not in map_claims(mapping, _claims(department=[" x"])).attributes


def test_subject_claim_is_configurable() -> None:
    assert map_claims(ClaimMapping(), _claims()).sub == "pairwise-1"
    assert map_claims(ClaimMapping(subject="oid"), _claims()).sub == "obj-1"
    with pytest.raises(ClaimMappingError):
        map_claims(ClaimMapping(subject="oid"), {"sub": "x", "name": "A"})


def test_username_and_email_claims() -> None:
    identity = map_claims(
        ClaimMapping(),
        _claims(preferred_username="anna", email="anna@acme.example", email_verified=True),
    )
    assert identity.username == "anna" and identity.email == "anna@acme.example"
    # RT-11: an address the IdP has not verified is never kept.
    unverified = map_claims(ClaimMapping(), _claims(email="anna@acme.example"))
    assert unverified.email is None


# ------------------------------------------------------------------ settings


def test_release_02_settings() -> None:
    settings = load_settings(
        BASE_ENV
        | {
            "PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST": "https://idp.example/token",
            "PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS": "*.corp.example",
            "PAPAIA_STUDIO_CONTEXT_ASSERTION_TTL": "30",
            "PAPAIA_STUDIO_GRANT_REFRESH_SECONDS": "300",
            "PAPAIA_STUDIO_KIOSK_ACR_VALUES": "badge",
            "PAPAIA_STUDIO_EGRESS_MAIL_ENABLED": "true",
            "PAPAIA_STUDIO_SMTP_HOST": "relay.corp.example",
            "PAPAIA_STUDIO_SMTP_FROM": "noreply@acme.example",
            "PAPAIA_STUDIO_CLAIM_SUBJECT": "oid",
        }
    )
    assert settings.context_assertion_ttl == 30
    assert settings.grant_refresh_seconds == 300
    assert settings.smtp_port == 587 and settings.smtp_starttls
    assert settings.claim_subject == "oid"


@pytest.mark.parametrize(
    "extra",
    [
        {"PAPAIA_STUDIO_CONTEXT_ASSERTION_TTL": "120"},
        {"PAPAIA_STUDIO_GRANT_REFRESH_SECONDS": "10"},
        {"PAPAIA_STUDIO_SMTP_STARTTLS": "false"},
        {"PAPAIA_STUDIO_EGRESS_MAIL_ENABLED": "true"},
        {"PAPAIA_STUDIO_SMTP_FROM": "not an address"},
    ],
)
def test_release_02_settings_are_validated(extra: dict[str, str]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - pydantic and loader errors both qualify
        load_settings(BASE_ENV | extra)


def test_implicit_tls_allows_starttls_off() -> None:
    settings = load_settings(
        BASE_ENV
        | {
            "PAPAIA_STUDIO_SMTP_STARTTLS": "false",
            "PAPAIA_STUDIO_SMTP_TLS": "implicit",
            "PAPAIA_STUDIO_SMTP_PORT": "465",
        }
    )
    assert settings.smtp_tls == "implicit"


# ----------------------------------------------------------- sign-in params


@respx.mock
async def test_authorization_request_with_acr_values() -> None:
    respx.get(f"{ISSUER}/.well-known/openid-configuration").mock(
        return_value=httpx.Response(
            200,
            json={
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/auth",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/certs",
                "end_session_endpoint": f"{ISSUER}/logout",
            },
        )
    )
    logout = respx.get(url__startswith=f"{ISSUER}/logout").mock(return_value=httpx.Response(302))
    async with httpx.AsyncClient() as http:
        oidc = OidcClient(
            http,
            issuer=ISSUER,
            client_id="papaia-studio",
            client_secret=None,
            redirect_uri="https://tools.example.com/gw/v1/auth/callback",
            scopes=("openid",),
        )
        request = await oidc.authorization_request(step_up=True, acr_values="badge")
        assert "acr_values=badge" in request.url and "prompt=login" in request.url
        plain = await oidc.authorization_request()
        assert "acr_values" not in plain.url
        assert await oidc.end_session("id-token")
    assert "id_token_hint=id-token" in str(logout.calls[0].request.url)


# ------------------------------------------------------------ knowledge map


def test_map_routes_reads_tolerantly() -> None:
    from gateway_testkit import bundle_doc  # noqa: PLC0415

    from papaia_studio_gateway.controlplane import PolicyBundle  # noqa: PLC0415

    doc = bundle_doc()
    doc["connectors"][0]["knowledge_source"] = "dms"
    bundle = PolicyBundle.model_validate(doc)
    for answer in (
        [{"id": "dms", "name": "DMS"}],
        {"results": [{"source_id": "dms"}]},
        {"sources": [{"source_id": "dms", "system": "DMS"}, "junk", {"source_id": 3}]},
    ):
        (hint,) = map_routes(answer, bundle, frozenset())
        assert hint.kind == "studio_connector" and hint.connector == "docs"
    assert map_routes({"other": []}, bundle, frozenset()) == []
    assert map_routes("nonsense", bundle, frozenset()) == []
