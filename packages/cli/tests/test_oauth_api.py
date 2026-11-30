"""Device-code login, token refresh and revocation (HTTP mocked with respx)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from papaia_studio_cli import oauth
from papaia_studio_cli.credentials import StoredToken
from papaia_studio_cli.errors import CliError

METADATA = {
    "issuer": "https://tools.example.com",
    "token_endpoint": "https://tools.example.com/gw/oauth/token",
    "device_authorization_endpoint": "https://tools.example.com/gw/oauth/device",
}


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


def _meta() -> oauth.ServerMetadata:
    return oauth.ServerMetadata(**METADATA)


class Clock:
    """Deterministic monotonic clock advanced by the fake sleep."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


# -- discovery --------------------------------------------------
@respx.mock
async def test_discover(http: httpx.AsyncClient, server: str) -> None:
    respx.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
    meta = await oauth.discover(http, server)
    assert meta.token_endpoint == METADATA["token_endpoint"]


@respx.mock
async def test_discover_rejects_foreign_endpoints(http: httpx.AsyncClient, server: str) -> None:
    respx.get(f"{server}/.well-known/oauth-authorization-server").respond(
        json=METADATA | {"token_endpoint": "https://evil.example.net/token"}
    )
    with pytest.raises(CliError, match="different address"):
        await oauth.discover(http, server)


@respx.mock
@pytest.mark.parametrize("response", [httpx.Response(404), httpx.Response(200, text="<html>")])
async def test_discover_without_device_login(
    http: httpx.AsyncClient, server: str, response: httpx.Response
) -> None:
    respx.get(f"{server}/.well-known/oauth-authorization-server").mock(return_value=response)
    with pytest.raises(CliError, match="does not offer"):
        await oauth.discover(http, server)


@respx.mock
async def test_discover_unreachable(http: httpx.AsyncClient, server: str) -> None:
    respx.get(f"{server}/.well-known/oauth-authorization-server").mock(
        side_effect=httpx.ConnectError("refused")
    )
    with pytest.raises(CliError, match="Cannot reach"):
        await oauth.discover(http, server)


# -- device flow --------------------------------------------------
@respx.mock
async def test_device_flow_with_pending_and_slow_down(
    http: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAPAIA_STUDIO_CLIENT_ID", "custom-cli")
    device = respx.post(METADATA["device_authorization_endpoint"]).respond(
        json={
            "device_code": "dev-1",
            "user_code": "ABCD-EFGH",
            "verification_uri": "https://tools.example.com/device",
            "verification_uri_complete": "https://tools.example.com/device?code=ABCD-EFGH",
            "expires_in": 600,
            "interval": 2,
        }
    )
    token = respx.post(METADATA["token_endpoint"]).mock(
        side_effect=[
            httpx.Response(400, json={"error": "authorization_pending"}),
            httpx.ConnectError("blip"),
            httpx.Response(400, json={"error": "slow_down"}),
            httpx.Response(
                200,
                json={
                    "access_token": "opaque",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "refresh_token": "ref",
                },
            ),
        ]
    )
    authz = await oauth.start_device_authorization(http, _meta(), scope="author")
    assert authz.user_code == "ABCD-EFGH"
    assert b"client_id=custom-cli" in device.calls[0].request.content
    assert b"scope=author" in device.calls[0].request.content
    clock = Clock()
    result = await oauth.poll_for_token(
        http, _meta(), authz, sleep=clock.sleep, clock=clock, wall_clock=lambda: 100.0
    )
    assert result == StoredToken("opaque", 3700.0, "ref")
    assert clock.sleeps == [2, 2, 2, 7]
    body = token.calls[0].request.content.decode()
    assert "grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Adevice_code" in body


@respx.mock
@pytest.mark.parametrize(
    ("error", "text"),
    [
        ("access_denied", "declined"),
        ("expired_token", "expired"),
        ("invalid_client", "refused the login"),
    ],
)
async def test_device_flow_terminal_errors(http: httpx.AsyncClient, error: str, text: str) -> None:
    respx.post(METADATA["token_endpoint"]).respond(400, json={"error": error})
    authz = oauth.DeviceAuthorization("d", "u", "https://x", None, 600, 1)
    clock = Clock()
    with pytest.raises(CliError, match=text) as info:
        await oauth.poll_for_token(http, _meta(), authz, sleep=clock.sleep, clock=clock)
    assert info.value.exit_code == 1


@respx.mock
async def test_device_flow_stops_at_expiry(http: httpx.AsyncClient) -> None:
    route = respx.post(METADATA["token_endpoint"]).respond(
        400, json={"error": "authorization_pending"}
    )
    authz = oauth.DeviceAuthorization("d", "u", "https://x", None, 10, 4)
    clock = Clock()
    with pytest.raises(CliError, match="expired"):
        await oauth.poll_for_token(http, _meta(), authz, sleep=clock.sleep, clock=clock)
    assert route.call_count == 2


@respx.mock
async def test_device_flow_rejects_non_bearer(http: httpx.AsyncClient) -> None:
    respx.post(METADATA["token_endpoint"]).respond(json={"access_token": "x", "token_type": "mac"})
    authz = oauth.DeviceAuthorization("d", "u", "https://x", None, 60, 1)
    clock = Clock()
    with pytest.raises(CliError, match="unusable"):
        await oauth.poll_for_token(http, _meta(), authz, sleep=clock.sleep, clock=clock)


@respx.mock
@pytest.mark.parametrize(
    "response", [httpx.Response(403, json={"error": "unauthorized_client"}), httpx.Response(200)]
)
async def test_device_authorization_refused(
    http: httpx.AsyncClient, response: httpx.Response
) -> None:
    respx.post(METADATA["device_authorization_endpoint"]).mock(return_value=response)
    with pytest.raises(CliError, match="refused to start"):
        await oauth.start_device_authorization(http, _meta())


@respx.mock
async def test_device_authorization_unreachable(http: httpx.AsyncClient) -> None:
    respx.post(METADATA["device_authorization_endpoint"]).mock(side_effect=httpx.ConnectError("x"))
    with pytest.raises(CliError, match="Cannot reach"):
        await oauth.start_device_authorization(http, _meta())


@respx.mock
async def test_refresh(http: httpx.AsyncClient) -> None:
    route = respx.post(METADATA["token_endpoint"]).respond(
        json={"access_token": "new", "token_type": "bearer", "expires_in": 60}
    )
    renewed = await oauth.refresh(
        http, _meta(), StoredToken("old", 1.0, "ref"), wall_clock=lambda: 10.0
    )
    assert renewed == StoredToken("new", 70.0, "ref")
    assert b"grant_type=refresh_token" in route.calls[0].request.content


@respx.mock
async def test_refresh_failures(http: httpx.AsyncClient) -> None:
    assert await oauth.refresh(http, _meta(), StoredToken("old")) is None
    respx.post(METADATA["token_endpoint"]).mock(
        side_effect=[httpx.Response(400, json={"error": "invalid_grant"}), httpx.ConnectError("x")]
    )
    assert await oauth.refresh(http, _meta(), StoredToken("old", 1.0, "ref")) is None
    assert await oauth.refresh(http, _meta(), StoredToken("old", 1.0, "ref")) is None


# -- API client --------------------------------------------------
API = "https://tools.example.com/api/v1"


# -- revocation --------------------------------------------------
@respx.mock
async def test_discover_reads_revocation_and_checks_its_origin(
    http: httpx.AsyncClient, server: str
) -> None:
    url = f"{server}/.well-known/oauth-authorization-server"
    respx.get(url).respond(json={**METADATA, "revocation_endpoint": f"{server}/gw/oauth/revoke"})
    meta = await oauth.discover(http, server)
    assert meta.revocation_endpoint == f"{server}/gw/oauth/revoke"
    respx.get(url).respond(json={**METADATA, "revocation_endpoint": "https://evil.example/revoke"})
    with pytest.raises(CliError, match="different address"):
        await oauth.discover(http, server)


@respx.mock
async def test_discover_requires_device_grant_when_grants_are_listed(
    http: httpx.AsyncClient, server: str
) -> None:
    respx.get(f"{server}/.well-known/oauth-authorization-server").respond(
        json={**METADATA, "grant_types_supported": ["authorization_code"]}
    )
    with pytest.raises(CliError) as info:
        await oauth.discover(http, server)
    assert info.value.code == "device_login_unavailable"


@respx.mock
async def test_revoke_sends_both_tokens(http: httpx.AsyncClient) -> None:
    meta = oauth.ServerMetadata(**METADATA, revocation_endpoint="https://tools.example.com/r")
    route = respx.post("https://tools.example.com/r").respond(200)
    assert await oauth.revoke(http, meta, StoredToken("acc", None, "ref")) is True
    hints = [call.request.content.decode() for call in route.calls]
    assert "token_type_hint=refresh_token" in hints[0]
    assert "token_type_hint=access_token" in hints[1]
    assert all("client_id=papaia-studio-cli" in h for h in hints)


@respx.mock
async def test_revoke_failures(http: httpx.AsyncClient) -> None:
    assert await oauth.revoke(http, _meta(), StoredToken("acc")) is False
    meta = oauth.ServerMetadata(**METADATA, revocation_endpoint="https://tools.example.com/r")
    respx.post("https://tools.example.com/r").respond(400)
    assert await oauth.revoke(http, meta, StoredToken("acc")) is False
    respx.post("https://tools.example.com/r").mock(side_effect=httpx.ConnectError("down"))
    assert await oauth.revoke(http, meta, StoredToken("acc")) is False
