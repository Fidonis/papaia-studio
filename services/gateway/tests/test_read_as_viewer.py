"""Apps read connections with the identity and rights of the acting person (STU-02, STU-04).

A shared app acts as the person viewing it, never as its author (ISB-B24):
every read reaches the source with that person's exchanged token, one
audience, at most 300 s, and nothing the gateway keeps for one person is
ever served to another. Anna builds and shares the app; Ben opens it.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import jwt
import pytest
import respx
from gateway_testkit import (
    MCP_URL,
    FakeControlPlane,
    Harness,
    McpFixture,
    author_doc,
    build_harness,
    default_identity,
    release_doc,
    running_mcp,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of, person_token
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from test_release02_rpc import _add_connector, _secrets

from papaia_studio_gateway.allowlist import TokenEndpointAllowlist
from papaia_studio_gateway.claims import Identity
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.token_exchange import (
    MAX_CACHE_SECONDS,
    MAX_TOKEN_LIFETIME,
    TokenExchangeCache,
    exchanger_for,
)

TOKEN_ENDPOINT = "https://idp.example.com/token"
AUDIENCE = "mcp-paperless"
ORIGIN = "platform:paperless/paperless.documents@0.2.0"
ANNA_CANARY = "canary-anna-7f3a91"
BEN_CANARY = "canary-ben-c42e07"

#: The source's own rights: who may read which document (``None``: everyone).
DOCUMENTS: dict[str, tuple[str | None, str]] = {
    "D1": ("u-anna", f"Contract draft {ANNA_CANARY}"),
    "D2": ("u-ben", f"Travel request {BEN_CANARY}"),
    "D3": (None, "Team handbook"),
}


def _reader(ctx: Context) -> str | None:
    """``sub`` of the bearer token the source received (as the source decides on it)."""
    request = ctx.request_context.request
    header = request.headers.get("authorization", "") if request is not None else ""
    token = header.removeprefix("Bearer ")
    try:
        sub = jwt.decode(token, options={"verify_signature": False}).get("sub")
    except jwt.InvalidTokenError:
        return None
    return sub if isinstance(sub, str) else None


def _paperless_double() -> MCPServer:
    """A document source that applies its own rights to the token's person."""
    server = MCPServer("paperless")

    @server.tool(description="List documents", structured_output=True)
    def list_documents(ctx: Context) -> dict[str, Any]:
        reader = _reader(ctx)
        return {
            "results": [
                {"id": key, "title": title}
                for key, (owner, title) in DOCUMENTS.items()
                if reader is not None and owner in (None, reader)
            ]
        }

    @server.tool(description="Read one document", structured_output=True)
    def get_document(id: str, ctx: Context) -> dict[str, Any]:  # noqa: A002 - wire name
        owner, title = DOCUMENTS.get(id, ("", ""))
        reader = _reader(ctx)
        if reader is None or owner not in (None, reader):
            raise ToolError("forbidden_or_not_found")
        return {"id": id, "title": title}

    return server


def _connector(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "id": "paperless",
        "url": MCP_URL,
        "auth_mode": "token_exchange",
        "audience": AUDIENCE,
        "origin": ORIGIN,
        "token_exchange": {
            "kind": "rfc8693",
            "token_endpoint": TOKEN_ENDPOINT,
            "client_id": GATEWAY_CLIENT,
            "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
            "audience": AUDIENCE,
        },
    }
    doc.update(overrides)
    return doc


def _person(sub: str, name: str) -> Identity:
    return default_identity(
        sub=sub,
        display_name=name,
        groups=frozenset({"purchasing"}),
        roles=frozenset({"employee"}),
    )


ANNA = _person("u-anna", "Anna Example")
BEN = _person("u-ben", "Ben Example")


@pytest.fixture
async def paperless() -> AsyncIterator[McpFixture]:
    async with running_mcp(_paperless_double()) as fixture:
        yield fixture


async def _shared_app(paperless: McpFixture, **connector: Any) -> Harness:
    """Anna's app, shared with the whole organisation, reading Paperless."""
    control_plane = FakeControlPlane()
    control_plane.add_release(
        release_doc(author=author_doc(sub="u-anna", groups=["purchasing"]), owners=["u-anna"])
    )
    harness = build_harness(control_plane, mcp=paperless, token_endpoints=(TOKEN_ENDPOINT,))
    _add_connector(harness, _connector(**connector), ["list_documents", "get_document"])
    _secrets(harness)
    await harness.gateway.state.poll_once()
    return harness


async def _close(harness: Harness) -> None:
    await harness.client.aclose()
    for closer in harness.gateway.closers:
        await closer()


async def _read(harness: Harness, tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    response = await harness.rpc(
        "data.call", {"connector": "paperless", "tool": tool, "args": args or {}}
    )
    body: dict[str, Any] = response.json()
    return body


def _bearers(paperless: McpFixture) -> list[dict[str, Any]]:
    """Claims of every bearer token the source received (requests without one skipped)."""
    seen = [h.get("authorization", "") for h in paperless.seen_headers]
    return [claims_of(h.removeprefix("Bearer ")) for h in seen if h.startswith("Bearer ")]


def _turns(paperless: McpFixture) -> list[str]:
    """The persons the source served, in order (one MCP call is several HTTP requests)."""
    turns: list[str] = []
    for claims in _bearers(paperless):
        if not turns or turns[-1] != claims["sub"]:
            turns.append(claims["sub"])
    return turns


def _ids(body: dict[str, Any]) -> list[str]:
    assert body["ok"] is True, body
    return sorted(row["id"] for row in body["result"]["results"])


# ---------------------------------------------------------------- the viewer reads


async def test_ben_sees_only_bens_documents_in_annas_shared_app(paperless: McpFixture) -> None:
    """The shared app acts as Ben: Anna's document and canary never reach him (PLT-45-A3)."""
    harness = await _shared_app(paperless)
    issuer = IssuerDouble(lifetime=240)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
            await harness.login(BEN)
            ben_token = harness.idp_token
            listed = await _read(harness, "list_documents")
            single = await _read(harness, "get_document", {"id": "D1"})
    finally:
        await _close(harness)
    assert _ids(listed) == ["D2", "D3"]
    assert single["ok"] is False
    assert single["error"]["code"] == "downstream_denied"
    assert ANNA_CANARY not in json.dumps(listed) + json.dumps(single)
    # Every exchange carried Ben's own session token, never Anna's.
    assert all(form["subject_token"] == [ben_token] for form in issuer.forms)
    for claims in _bearers(paperless):
        assert claims["sub"] == "u-ben"
        assert claims["aud"] == AUDIENCE  # exactly one audience (STU-02-A3)
        assert claims["exp"] - claims["iat"] <= MAX_TOKEN_LIFETIME


async def test_author_and_viewer_each_read_with_their_own_rights(paperless: McpFixture) -> None:
    """Anna, then Ben, then Anna again: no answer or token crosses between them."""
    harness = await _shared_app(paperless)
    issuer = IssuerDouble(lifetime=240)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
            await harness.login(ANNA)
            anna_first = await _read(harness, "list_documents")
            await harness.login(BEN)
            ben = await _read(harness, "list_documents")
            await harness.login(ANNA)
            anna_again = await _read(harness, "list_documents")
    finally:
        await _close(harness)
    assert _ids(anna_first) == _ids(anna_again) == ["D1", "D3"]
    assert _ids(ben) == ["D2", "D3"]
    assert ANNA_CANARY not in json.dumps(ben)
    assert BEN_CANARY not in json.dumps(anna_first) + json.dumps(anna_again)
    # Each read asked the source (no stored answers) with the reader's token.
    assert _turns(paperless) == ["u-anna", "u-ben", "u-anna"]
    # Three sessions, three exchanges: a new session never reuses another's token.
    assert [claims_of(f["subject_token"][0])["sub"] for f in issuer.forms] == [
        "u-anna",
        "u-ben",
        "u-anna",
    ]


async def test_no_canary_in_logs_or_decisions(paperless: McpFixture) -> None:
    """Studio's records outside the app store hold no field value of a read (STU-04-A2)."""
    harness = await _shared_app(paperless)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(ANNA)
            assert _ids(await _read(harness, "list_documents")) == ["D1", "D3"]
            await harness.login(BEN)
            assert _ids(await _read(harness, "list_documents")) == ["D2", "D3"]
    finally:
        await _close(harness)
    records = json.dumps(harness.sink.records, default=str) + json.dumps(
        [vars(r) if hasattr(r, "__dict__") else repr(r) for r in harness.decisions()],
        default=str,
    )
    for canary in (ANNA_CANARY, BEN_CANARY):
        assert canary not in records


# ------------------------------------------------------------------ no side paths


async def test_a_session_token_of_another_person_is_never_sent(paperless: McpFixture) -> None:
    """A session that names Ben but holds Anna's token reads nothing (no side path)."""
    harness = await _shared_app(paperless)
    try:
        with respx.mock(assert_all_called=False) as router:
            route = router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(BEN, access_token=person_token("u-anna", sid="sid-anna"))
            response = await harness.rpc(
                "data.call", {"connector": "paperless", "tool": "list_documents", "args": {}}
            )
    finally:
        await _close(harness)
    assert response.status_code == 401
    error = response.json()["error"]
    assert error["code"] == "session_expired"
    assert "person_token_mismatch" in error["reason_codes"]
    assert route.call_count == 0
    assert not paperless.seen_headers
    (event,) = harness.sink.events("person_token_mismatch")
    assert "u-anna" not in json.dumps(event) and "u-ben" not in json.dumps(event)


async def test_an_unreadable_session_token_is_never_sent(paperless: McpFixture) -> None:
    harness = await _shared_app(paperless)
    try:
        with respx.mock(assert_all_called=False) as router:
            route = router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(BEN, access_token="opaque-session-token")  # noqa: S106 - test value
            body = await _read(harness, "list_documents")
    finally:
        await _close(harness)
    assert body["ok"] is False
    assert "person_token_mismatch" in body["error"]["reason_codes"]
    assert route.call_count == 0 and not paperless.seen_headers


@pytest.mark.parametrize(
    "overrides",
    [
        {"auth_mode": "gateway_sts", "token_exchange": None},
        {"auth_mode": "legacy_passthrough", "token_exchange": None},
    ],
    ids=["gateway_sts", "legacy_passthrough"],
)
async def test_a_platform_connection_reads_only_with_the_exchanged_token(
    paperless: McpFixture, overrides: dict[str, Any]
) -> None:
    """A connection from the platform catalog never gets a minted or passed-through token."""
    harness = await _shared_app(paperless, **overrides)
    try:
        await harness.login(BEN)
        body = await _read(harness, "list_documents")
    finally:
        await _close(harness)
    assert body["ok"] is False
    assert body["error"]["code"] == "unavailable"
    assert not paperless.seen_headers
    (event,) = harness.sink.events("platform_connection_auth_refused")
    assert event["connector"] == "paperless"


async def test_issued_token_living_longer_than_300_seconds_is_not_sent(
    paperless: McpFixture,
) -> None:
    """A realm that issues long-lived tokens does not get them to the source (STU-02-A3)."""
    harness = await _shared_app(paperless)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=3600))
            await harness.login(BEN)
            body = await _read(harness, "list_documents")
    finally:
        await _close(harness)
    assert body["ok"] is False
    assert body["error"]["code"] == "unavailable"
    assert not paperless.seen_headers


# ------------------------------------------------------------------ cache isolation


async def test_logout_drops_the_persons_cached_tokens(paperless: McpFixture) -> None:
    """After Anna signs out, nothing of hers is left for the next person in that browser."""
    harness = await _shared_app(paperless)
    try:
        with respx.mock() as router:
            route = router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            session = await harness.login(ANNA)
            assert _ids(await _read(harness, "list_documents")) == ["D1", "D3"]
            cache = harness.gateway.rpc._exchange_cache  # noqa: SLF001 - observed, not changed
            assert cache.size() == 1
            await harness.gateway.end_session(session.id_hash)
            assert cache.size() == 0
            await harness.login(BEN)
            assert _ids(await _read(harness, "list_documents")) == ["D2", "D3"]
    finally:
        await _close(harness)
    assert route.call_count == 2


def test_cache_reuse_is_bounded_to_sixty_seconds() -> None:
    """The gateway keeps an exchanged token for at most 60 s (spec S-04 no. 5)."""
    assert MAX_CACHE_SECONDS <= 60  # noqa: PLR2004 - the specified bound


async def test_the_cache_never_serves_one_persons_token_to_another() -> None:
    """Cache entries are bound to session *and* person: same session key, other person, miss."""
    now = [1_900_000_000.0]
    cache = TokenExchangeCache(clock=lambda: now[0])
    config = TokenExchangeConfig.model_validate(_connector()["token_exchange"])
    secrets = SecretResolver({"PAPAIA_STUDIO_SECRET_GW": "s"})
    issuer = IssuerDouble(lifetime=240, clock=lambda: now[0])
    subject = person_token("u-anna", now=now[0])
    async with respx.mock() as router, httpx.AsyncClient() as http:
        route = router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
        exchanger = exchanger_for(
            http,
            config,
            secrets,
            allowlist=TokenEndpointAllowlist([TOKEN_ENDPOINT]),
            clients=cache.clients,
        )
        first = await cache.get(b"s", "paperless", subject, exchanger, person="u-anna")
        again = await cache.get(b"s", "paperless", subject, exchanger, person="u-anna")
        assert again == first and route.call_count == 1
        # Within the same session key but for another person nothing is reused.
        other = await cache.get(b"s", "paperless", subject, exchanger, person="u-ben")
        assert route.call_count == 2
        assert other and cache.size() == 2
        # And reuse ends after 60 s even when the token lives longer.
        now[0] += MAX_CACHE_SECONDS + 1
        await cache.get(b"s", "paperless", subject, exchanger, person="u-ben")
        assert route.call_count == 3
