"""Identity exchange through the kit: one audience per token, revocation within 300 s.

Studio exchanges a person's session token only through the platform kit
(``papaia_kit.exchange``) with the gateway's own client, one audience per
token, and never holds a delegation (PLT-11, PLT-17, PLT-29, PLT-58).
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import TENANT, Harness
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of, person_token
from test_release02_rpc import _add_connector, _secrets
from test_release02_units import BASE_ENV

from papaia_studio_gateway.allowlist import TokenEndpointAllowlist
from papaia_studio_gateway.config import load_settings
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.token_exchange import (
    MAX_CACHE_SECONDS,
    MAX_TOKEN_LIFETIME,
    IdentityRevokedError,
    KitClients,
    TokenExchangeCache,
    TokenExchangeError,
    _LoopTransport,
    exchanger_for,
)

TOKEN_ENDPOINT = "https://idp.example.com/realms/papaia/protocol/openid-connect/token"
SECRET = "dummy-client-secret"  # noqa: S105 - test value only


def _config(audience: str | None = "mcp-paperless", **extra: Any) -> TokenExchangeConfig:
    doc: dict[str, Any] = {
        "kind": "rfc8693",
        "token_endpoint": TOKEN_ENDPOINT,
        "client_id": GATEWAY_CLIENT,
        "client_secret_ref": "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET",
        **extra,
    }
    if audience is not None:
        doc["audience"] = audience
    return TokenExchangeConfig.model_validate(doc)


class _World:
    """Clock, issuer double and exchange cache shared by one test."""

    def __init__(self) -> None:
        self.now = 1_900_000_000.0
        self.issuer = IssuerDouble(clock=self.clock)
        self.cache = TokenExchangeCache(clock=self.clock)
        self.secrets = SecretResolver({}, oidc_client_secret=SECRET)
        self.allowlist = TokenEndpointAllowlist([TOKEN_ENDPOINT])

    def clock(self) -> float:
        return self.now

    def session_token(self, sub: str = "u-alice", **extra: Any) -> str:
        return person_token(sub, now=self.now, lifetime=3600, **extra)

    async def get(
        self, http: httpx.AsyncClient, subject_token: str, config: TokenExchangeConfig
    ) -> str:
        exchanger = exchanger_for(
            http, config, self.secrets, allowlist=self.allowlist, clients=self.cache.clients
        )
        return await self.cache.get(
            b"session", config.audience or "", subject_token, exchanger, person="u-alice"
        )


@pytest.fixture
def world() -> _World:
    return _World()


async def test_exchange_per_target_yields_one_audience(world: _World) -> None:
    """Each target gets its own request with one audience and its ``aud-*`` scope only."""
    subject = world.session_token()
    async with respx.mock(assert_all_called=True) as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        paperless = await world.get(http, subject, _config("mcp-paperless"))
        qdrant = await world.get(http, subject, _config("mcp-qdrant"))
    assert route.call_count == 2
    for form, audience in zip(world.issuer.forms, ("mcp-paperless", "mcp-qdrant"), strict=True):
        assert form["audience"] == [audience]
        assert form["scope"] == [f"aud-{audience}"]
        assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:token-exchange"]
        assert form["subject_token"] == [subject]
        assert "offline_access" not in " ".join(form["scope"])
    assert claims_of(paperless)["aud"] == "mcp-paperless"
    assert claims_of(qdrant)["aud"] == "mcp-qdrant"
    for token in (paperless, qdrant):
        claims = claims_of(token)
        assert claims["azp"] == GATEWAY_CLIENT and claims["sub"] == "u-alice"
        assert claims["exp"] - world.now <= MAX_TOKEN_LIFETIME


async def test_issued_token_with_a_second_audience_is_refused(world: _World) -> None:
    world.issuer.extra_audiences = ("mcp-qdrant",)
    async with respx.mock() as router, httpx.AsyncClient() as http:
        router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        with pytest.raises(TokenExchangeError, match="contract_mismatch"):
            await world.get(http, world.session_token(), _config("mcp-paperless"))


@pytest.mark.parametrize(
    "audience",
    [
        None,  # one audience per token: never "whatever the client is allowed"
        "wiki-mcp",  # removed name, replaced by mcp-wiki
        "papaia-studio-gateway",  # an exchange client is never an audience
        "docs-api",  # not a name of the register's rules
        "mcp-paperless mcp-qdrant",
    ],
)
async def test_invalid_audience_is_refused_without_a_request(
    world: _World, audience: str | None
) -> None:
    async with respx.mock(assert_all_called=False) as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        with pytest.raises(TokenExchangeError):
            await world.get(http, world.session_token(), _config(audience))
    assert route.call_count == 0


async def test_scope_of_its_own_is_refused_without_a_request(world: _World) -> None:
    """The kit derives ``scope=aud-<a>``; a configured scope could add a delegation."""
    async with respx.mock(assert_all_called=False) as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        with pytest.raises(TokenExchangeError, match="scope"):
            await world.get(
                http, world.session_token(), _config("mcp-paperless", scope="offline_access")
            )
    assert route.call_count == 0


async def test_token_of_another_client_is_not_exchanged(world: _World) -> None:
    """Studio exchanges only its own session tokens, never a received one (no chain)."""
    foreign = world.session_token(azp="assist-gate")
    async with respx.mock(assert_all_called=False) as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        with pytest.raises(TokenExchangeError, match="chain_not_declared"):
            await world.get(http, foreign, _config())
    assert route.call_count == 0


async def test_revoked_person_is_refused_after_at_most_300_seconds(world: _World) -> None:
    """A revoked account stops working once the cached token is gone (60 s, within 300 s)."""
    subject = world.session_token()
    async with respx.mock() as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        first = await world.get(http, subject, _config())
        world.issuer.revoked.add("u-alice")
        world.now += 30
        assert await world.get(http, subject, _config()) == first  # still cached
        world.now += MAX_CACHE_SECONDS - 30 + 1
        with pytest.raises(IdentityRevokedError):
            await world.get(http, subject, _config())
        assert route.call_count == 2
        # Refused again on every later call; nothing stays usable.
        with pytest.raises(IdentityRevokedError):
            await world.get(http, subject, _config())


async def test_issued_token_longer_than_300_seconds_is_refused(world: _World) -> None:
    """A realm issuing long-lived tokens gets nothing to the source (STU-02-A3)."""
    world.issuer.lifetime = MAX_TOKEN_LIFETIME + 1
    async with respx.mock() as router, httpx.AsyncClient() as http:
        router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        with pytest.raises(TokenExchangeError, match="longer than 300 s"):
            await world.get(http, world.session_token(), _config())


async def test_revocation_signal_drops_the_person_at_once(world: _World) -> None:
    subject = world.session_token()
    async with respx.mock() as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        await world.get(http, subject, _config())
        world.issuer.revoked.add("u-alice")
        world.cache.forget_session(b"session")
        world.cache.forget_subject("u-alice")
        with pytest.raises(IdentityRevokedError):
            await world.get(http, subject, _config())
    assert route.call_count == 2


async def test_kill_switch_clears_the_kit_cache_too(world: _World) -> None:
    subject = world.session_token()
    async with respx.mock() as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        await world.get(http, subject, _config())
        world.cache.clear()
        await world.get(http, subject, _config())
    assert route.call_count == 2


async def test_no_token_or_secret_in_logs(world: _World, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    subject = world.session_token()
    async with respx.mock() as router, httpx.AsyncClient() as http:
        router.post(TOKEN_ENDPOINT).mock(side_effect=world.issuer)
        token = await world.get(http, subject, _config())
        world.issuer.revoked.add("u-alice")
        world.cache.clear()
        with pytest.raises(IdentityRevokedError) as refused:
            await world.get(http, subject, _config())
    text = caplog.text + str(refused.value)
    for value in (subject, token, SECRET):
        assert value not in text


def test_sign_in_never_asks_for_a_foreign_audience() -> None:
    """Audiences come from exchanges only; the session token names none (security 1.2)."""
    with pytest.raises(ValueError, match="aud-"):
        load_settings(BASE_ENV | {"PAPAIA_STUDIO_OIDC_SCOPES": "openid profile aud-mcp-paperless"})


# ------------------------------------------------------------- gateway calls

HARNESS_ENDPOINT = "https://idp.example.com/token"


def _harness_connector() -> dict[str, Any]:
    return {
        "id": "paperless",
        "auth_mode": "token_exchange",
        "audience": "mcp-paperless",
        "token_exchange": {
            "kind": "rfc8693",
            "token_endpoint": HARNESS_ENDPOINT,
            "client_id": GATEWAY_CLIENT,
            "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
            "audience": "mcp-paperless",
        },
    }


async def test_revoked_identity_ends_the_call_as_identity_revoked(harness: Harness) -> None:
    """The issuer's refusal reaches the shell as a sign-in request, and no tool runs."""
    _add_connector(harness, _harness_connector(), ["search_documents"])
    _secrets(harness)
    await harness.login()
    issuer = IssuerDouble()
    issuer.revoked.add("u-alice")
    with respx.mock() as router:
        router.post(HARNESS_ENDPOINT).mock(side_effect=issuer)
        response = await harness.rpc(
            "data.call", {"connector": "paperless", "tool": "search_documents", "args": {}}
        )
    assert response.status_code == 401
    error = response.json()["error"]
    assert error["code"] == "session_expired"
    # The shell's catalogue has the session message; the reason code says why.
    assert error["message_key"] == "gateway.session_expired"
    assert "identity_revoked" in error["reason_codes"]
    (event,) = harness.sink.events("identity_revoked")
    assert harness.idp_token not in str(event)
    assert harness.mcp is not None and not harness.mcp.seen_headers


async def test_gateway_call_sends_only_the_exchanged_token(harness: Harness) -> None:
    _add_connector(harness, _harness_connector(), ["search_documents"])
    _secrets(harness)
    await harness.login()
    issuer = IssuerDouble()
    with respx.mock() as router:
        router.post(HARNESS_ENDPOINT).mock(side_effect=issuer)
        await harness.gateway.state.poll_once()
        response = await harness.rpc(
            "data.call",
            {"connector": "paperless", "tool": "search_documents", "args": {"query": "q"}},
        )
    assert response.json()["ok"] is True, response.text
    assert issuer.audiences() == [["mcp-paperless"]]
    assert harness.mcp is not None
    bearer = harness.mcp.seen_headers[-1]["authorization"].removeprefix("Bearer ")
    assert bearer != harness.idp_token
    claims = claims_of(bearer)
    assert claims["aud"] == "mcp-paperless" and claims["azp"] == GATEWAY_CLIENT


async def test_deprovisioning_forgets_the_person_in_every_cache(harness: Harness) -> None:
    """A deactivation from the revocation feed drops cached tokens at once (no 300 s wait)."""
    _add_connector(harness, _harness_connector(), ["search_documents"])
    _secrets(harness)
    subject = person_token("u-alice")
    issuer = IssuerDouble()
    with respx.mock() as router:
        route = router.post(HARNESS_ENDPOINT).mock(side_effect=issuer)
        await harness.gateway.state.poll_once()
        await harness.login(access_token=subject)
        args = {"connector": "paperless", "tool": "search_documents", "args": {"query": "q"}}
        assert (await harness.rpc("data.call", args)).json()["ok"] is True
        revocation = harness.gateway.revocation
        assert revocation is not None
        await revocation.end_subject(TENANT, "u-alice")
        issuer.revoked.add("u-alice")
        # Even a session holding the very same IdP token gets no cached token.
        await harness.login(access_token=subject)
        response = await harness.rpc("data.call", args)
    assert route.call_count == 2
    assert "identity_revoked" in response.json()["error"]["reason_codes"]


async def test_rotated_secret_replaces_the_old_kit_client() -> None:
    """A new secret prunes the client holding the old one (no stale secret in memory)."""
    clients = KitClients()
    async with httpx.AsyncClient() as http:
        old = clients.client(http, TOKEN_ENDPOINT, GATEWAY_CLIENT, SECRET)
        assert clients.client(http, TOKEN_ENDPOINT, GATEWAY_CLIENT, SECRET) is old
        new = clients.client(http, TOKEN_ENDPOINT, GATEWAY_CLIENT, "rotated-dummy-secret")
        assert new is not old
        assert clients.size() == 1
        other = clients.client(http, f"{TOKEN_ENDPOINT}/other", GATEWAY_CLIENT, SECRET)
        assert other is not new
        assert clients.size() == 2  # noqa: PLR2004


def test_kit_client_of_an_ended_loop_is_not_reused() -> None:
    """A client bound to an earlier event loop is replaced, never reused by id."""
    clients = KitClients()

    async def obtain() -> object:
        async with httpx.AsyncClient() as http:
            return clients.client(http, TOKEN_ENDPOINT, GATEWAY_CLIENT, SECRET)

    first = asyncio.run(obtain())
    second = asyncio.run(obtain())
    assert first is not second
    assert clients.size() == 1


def test_transport_maps_a_closed_loop_to_os_error() -> None:
    loop = asyncio.new_event_loop()
    http = httpx.AsyncClient()
    loop.close()
    transport = _LoopTransport(http, loop)
    with pytest.raises(OSError, match="event loop"):
        transport.post_form(TOKEN_ENDPOINT, {}, {}, 1.0)


def test_transport_cancels_the_request_on_timeout() -> None:
    started = threading.Event()
    cancelled = threading.Event()

    class _Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            started.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return httpx.Response(200)

    loop = asyncio.new_event_loop()
    runner = threading.Thread(target=loop.run_forever, daemon=True)
    runner.start()
    http = httpx.AsyncClient(transport=_Slow())
    transport = _LoopTransport(http, loop, grace=0.0)
    try:
        with pytest.raises(OSError, match="timed out"):
            # httpx's own timeout does not fire on this transport; the wait does.
            transport.post_form(TOKEN_ENDPOINT, {}, {}, 0.2)
        assert started.is_set()
        assert cancelled.wait(5)
    finally:
        asyncio.run_coroutine_threadsafe(http.aclose(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)
        runner.join(5)
        loop.close()
