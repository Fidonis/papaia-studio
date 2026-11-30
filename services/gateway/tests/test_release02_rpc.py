"""Connector calls of release 0.2: context assertion, allowlists, document classes,
downstream denials and knowledge hints (S1, B-4EYES, S4, M2, KM-5)."""

from __future__ import annotations

import time
from typing import Any

import httpx
import jwt
import pytest
import respx
from gateway_testkit import (
    MCP_URL,
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    TENANT,
    Harness,
    all_scopes,
    build_harness,
    manifest_dict,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of

from papaia_studio_context_verifier import ContextError, ContextVerifier
from papaia_studio_core.classes import DataClass
from papaia_studio_core.scopes import parse_scope
from papaia_studio_gateway.sts import CONTEXT_HEADER
from papaia_studio_gateway.web import CSRF_HEADER

TOKEN_ENDPOINT = "https://idp.example.com/token"


def _exchange(**overrides: Any) -> dict[str, Any]:
    doc = {
        "kind": "rfc8693",
        "token_endpoint": TOKEN_ENDPOINT,
        "client_id": GATEWAY_CLIENT,
        "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
        "audience": "mcp-docs",
    }
    doc.update(overrides)
    return doc


def _add_connector(harness: Harness, connector: dict[str, Any], tools: list[str]) -> None:
    connector.setdefault("url", MCP_URL)
    connector.setdefault("tools", [{"name": t, "data_class": "internal"} for t in tools])
    harness.control_plane.bundle["connectors"].append(connector)
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "tool", "connector": connector["id"], "tools": tools}
    )
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["manifest"] = manifest
    release["approved_scopes"] = all_scopes(manifest)
    assert harness.mcp is not None
    for tool in tools:
        release["tool_pins"][f"{connector['id']}/{tool}"] = harness.mcp.pins[tool]
    harness.control_plane.policy_version += 1
    harness.control_plane.version += 1


def _secrets(harness: Harness) -> None:
    harness.gateway.rpc._secrets = type(harness.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )


def _exchanged_jwt(sub: str = "u-alice", aud: Any = "mcp-docs") -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": sub, "aud": aud, "iat": now, "exp": now + 60}, "k" * 32, algorithm="HS256"
    )


async def _call(harness: Harness, connector: str, tool: str) -> dict[str, Any]:
    await harness.gateway.state.poll_once()
    response = await harness.rpc(
        "data.call", {"connector": connector, "tool": tool, "args": {"query": "q"}}
    )
    body: dict[str, Any] = response.json()
    return body


# ------------------------------------------------------------- S1 assertion


async def test_context_assertion_verifies_with_the_shared_verifier(harness: Harness) -> None:
    _add_connector(
        harness,
        {"id": "xchg", "auth_mode": "token_exchange", "token_exchange": _exchange()},
        ["search_documents"],
    )
    _secrets(harness)
    await harness.login()
    with respx.mock(assert_all_called=True) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        body = await _call(harness, "xchg", "search_documents")
    assert body["ok"] is True, body
    assert harness.mcp is not None
    headers = harness.mcp.seen_headers[-1]
    bearer = headers["authorization"].removeprefix("Bearer ")
    assertion = headers[CONTEXT_HEADER.lower()]
    verifier = ContextVerifier(issuer=PUBLIC_URL, audience="mcp-docs", jwks=harness.keys.jwks())
    context = verifier.verify(
        assertion, bearer_token=bearer, bearer_sub="u-alice", tool="search_documents"
    )
    assert context.app_id == "app-1" and context.release_id == RELEASE_ID
    assert context.scope == "tool:xchg/search_documents:read"
    # One-time: the same header is a replay at the server.
    with pytest.raises(ContextError, match="replay"):
        verifier.verify(assertion, bearer_token=bearer, bearer_sub="u-alice")
    # Bound to the bearer: another person's token does not fit.
    with pytest.raises(ContextError):
        ContextVerifier(issuer=PUBLIC_URL, audience="mcp-docs", jwks=harness.keys.jwks()).verify(
            assertion, bearer_token=_exchanged_jwt("u-bob"), bearer_sub="u-bob"
        )


async def test_context_assertion_is_fresh_per_call_and_absent_for_gateway_sts(
    harness: Harness,
) -> None:
    _add_connector(
        harness,
        {"id": "xchg", "auth_mode": "token_exchange", "token_exchange": _exchange()},
        ["search_documents"],
    )
    _secrets(harness)
    await harness.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        for _ in range(2):
            assert (await _call(harness, "xchg", "search_documents"))["ok"] is True
    assert harness.mcp is not None
    tokens = [
        h[CONTEXT_HEADER.lower()] for h in harness.mcp.seen_headers if CONTEXT_HEADER.lower() in h
    ]
    jtis = {jwt.decode(t, options={"verify_signature": False})["jti"] for t in tokens}
    # One MCP call spans several HTTP requests with the same header; one jti per call.
    assert len(jtis) == 2
    harness.mcp.seen_headers.clear()
    assert (await _call(harness, "docs", "search_documents"))["ok"] is True
    assert all(CONTEXT_HEADER.lower() not in h for h in harness.mcp.seen_headers)


async def test_context_assertion_can_be_switched_off(harness: Harness) -> None:
    _add_connector(
        harness,
        {
            "id": "xchg",
            "auth_mode": "token_exchange",
            "token_exchange": _exchange(),
            "context_assertion": "off",
        },
        ["search_documents"],
    )
    _secrets(harness)
    await harness.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        assert (await _call(harness, "xchg", "search_documents"))["ok"] is True
    assert harness.mcp is not None
    assert CONTEXT_HEADER.lower() not in harness.mcp.seen_headers[-1]


async def test_no_context_assertion_for_an_audience_of_a_gateway_sts_connector(
    harness: Harness,
) -> None:
    """RT-05: the assertion takes ``aud`` from the unverified bearer token.

    If that audience is one a gateway-STS connector accepts (``mcp-docs``
    here, given to the STS connector ``docs``), the assertion would be a
    complete 60-second STS token for it. The call is refused and nothing
    reaches the connector.
    """
    harness.control_plane.bundle["connectors"][0]["audience"] = "mcp-docs"
    _add_connector(
        harness,
        {"id": "xchg", "auth_mode": "token_exchange", "token_exchange": _exchange()},
        ["search_documents"],
    )
    _secrets(harness)
    await harness.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        body = await _call(harness, "xchg", "search_documents")
    assert body["ok"] is False, body
    assert body["error"]["code"] == "unavailable"
    assert harness.sink.events("context_assertion_audience_refused")
    assert harness.mcp is not None
    assert all(CONTEXT_HEADER.lower() not in h for h in harness.mcp.seen_headers)


def test_context_assertion_lifetime_and_audience_rules(harness: Harness) -> None:
    token = harness.tokens.mint_context_assertion(
        subject="u-alice",
        audience="docs-api",
        tenant=TENANT,
        app_id="app-1",
        release_id=RELEASE_ID,
        scope=parse_scope("tool:docs/search_documents:read"),
        bearer_token="b",
    )
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] <= 60
    assert jwt.get_unverified_header(token)["typ"] == "papaia-studio-context+jwt"
    with pytest.raises(ValueError, match="platform audience"):
        harness.tokens.mint_context_assertion(
            subject="u-alice",
            audience="control-plane",
            tenant=TENANT,
            app_id="app-1",
            release_id=RELEASE_ID,
            scope=parse_scope("tool:docs/search_documents:read"),
            bearer_token="b",
        )


# ------------------------------------------------------ B-4EYES allowlists


async def test_token_endpoint_off_the_allowlist_is_never_contacted(harness: Harness) -> None:
    _add_connector(
        harness,
        {
            "id": "xchg",
            "auth_mode": "token_exchange",
            "token_exchange": _exchange(token_endpoint="https://attacker.example.net/token"),
        },
        ["search_documents"],
    )
    _secrets(harness)
    await harness.login()
    with respx.mock(assert_all_called=False) as router:
        route = router.post("https://attacker.example.net/token")
        body = await _call(harness, "xchg", "search_documents")
    assert body["ok"] is False and body["error"]["code"] == "unavailable"
    assert not route.called
    (event,) = harness.sink.events("token_endpoint_refused")
    assert event["endpoint"] == "https://attacker.example.net"


async def test_outbound_host_policy_blocks_connectors(control_plane: Any, mcp_fixture: Any) -> None:
    harness = build_harness(control_plane, mcp=mcp_fixture, outbound_hosts=("*.corp.example",))
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"] = {f"docs/{n}": pin for n, pin in mcp_fixture.pins.items()}
    try:
        await harness.gateway.state.poll_once()
        await harness.login()
        body = await _call(harness, "docs", "search_documents")
        assert body["ok"] is False and body["error"]["code"] == "unavailable"
        assert harness.sink.events("outbound_host_refused")
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


# ------------------------------------------------------------ S4 doc classes


def _classified(when_unreadable: str = "highest_rule_class") -> dict[str, Any]:
    return {
        "id": "dms",
        "tools": [{"name": "search_tagged", "data_class": "internal"}],
        "document_classification": {
            "tools": ["search_tagged"],
            "items": {"search_tagged": "results"},
            "attribute": "tag_names",
            "match_on": "name",
            "rules": [{"match": "salary", "class": "special"}],
            "when_unreadable": when_unreadable,
        },
    }


async def test_documents_above_clearance_are_withheld_and_label_rises(harness: Harness) -> None:
    _add_connector(harness, _classified(), ["search_tagged"])
    await harness.login()
    body = await _call(harness, "dms", "search_tagged")
    assert body["ok"] is True, body
    titles = [item["title"] for item in body["result"]["results"]]
    assert "Salary review" not in titles
    assert "Rota" in titles
    # The untagged item is unreadable: it is treated as the highest rule class.
    assert "Untagged" not in titles
    assert (await harness.label()).data_class is DataClass.SPECIAL
    (record,) = [r for r in harness.decisions() if r.method == "data.call"]
    assert "doc_class_unreadable" in record.reason_codes


async def test_unreadable_documents_can_refuse_the_call(harness: Harness) -> None:
    _add_connector(harness, _classified("refuse"), ["search_tagged"])
    await harness.login()
    body = await _call(harness, "dms", "search_tagged")
    assert body["ok"] is False
    assert "doc_class_unreadable" in body["error"]["reason_codes"]


# --------------------------------------------------------- M2 source denial


async def test_source_denial_is_reported_as_downstream_denied(harness: Harness) -> None:
    _add_connector(harness, {"id": "erp"}, ["locked_lookup"])
    await harness.login()
    body = await _call(harness, "erp", "locked_lookup")
    assert body["ok"] is False
    assert body["error"]["code"] == "downstream_denied"
    (record,) = [r for r in harness.decisions() if r.method == "data.call"]
    # The platform allowed the call; the source said no for this person.
    assert record.decision == "allow"
    assert "downstream_denied" in record.reason_codes
    assert record.details.get("downstream_denied") == 1


# --------------------------------------------------------- KM-5 hints


def _map_connector(**overrides: Any) -> dict[str, Any]:
    doc = {
        "id": "kmap",
        "url": "https://map.corp.example/mcp",
        "audience": "mcp-knowledge-map",
        "auth_mode": "token_exchange",
        "token_exchange": _exchange(audience="mcp-knowledge-map"),
        "tools": [{"name": "route", "data_class": "internal"}],
    }
    doc.update(overrides)
    return doc


async def _hints(harness: Harness, purpose: str = "Urlaubsanträge prüfen") -> httpx.Response:
    return await harness.client.post(
        "/gw/v1/builder/knowledge-hints",
        json={"purpose": purpose},
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )


async def test_hints_map_sources_to_connectors(control_plane: Any) -> None:
    harness = build_harness(control_plane, knowledge_url="https://map.corp.example")
    bundle = control_plane.bundle
    bundle["connectors"][0]["knowledge_source"] = "paperless"
    bundle["connectors"][1]["knowledge_source"] = "personio"  # hr: needs group "hr"
    bundle["connectors"].append(_map_connector())
    harness.gateway.rpc._secrets = type(harness.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    try:
        await harness.gateway.state.poll_once()
        await harness.login(
            identity=__import__("gateway_testkit").default_identity(groups=frozenset({"x"}))
        )
        with respx.mock(assert_all_called=True) as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
            route = router.post("https://map.corp.example/api/v1/route").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "routes": [
                            {"source_id": "paperless", "system": "Paperless"},
                            {"source_id": "personio", "system": "Personio"},
                            {"source_id": "dynamics", "system": "Dynamics 365"},
                            {"junk": True},
                        ]
                    },
                )
            )
            response = await _hints(harness)
        assert response.status_code == 200
        bearer = route.calls[-1].request.headers["authorization"].removeprefix("Bearer ")
        assert claims_of(bearer)["aud"] == "mcp-knowledge-map"
        hints = response.json()
        assert hints["available"] is True
        kinds = {h["source_id"]: (h["kind"], h["connector"]) for h in hints["hints"]}
        assert kinds == {
            "paperless": ("studio_connector", "docs"),
            "personio": ("not_connected", None),
            "dynamics": ("reference", None),
        }
        paperless = hints["hints"][0]
        assert "tool:docs/search_documents:read" in paperless["suggested_scopes"]
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


@pytest.mark.parametrize("status", [500, 404])
async def test_hints_degrade_quietly(control_plane: Any, status: int) -> None:
    harness = build_harness(control_plane, knowledge_url="https://map.corp.example")
    control_plane.bundle["connectors"].append(_map_connector())
    harness.gateway.rpc._secrets = type(harness.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    try:
        await harness.gateway.state.poll_once()
        await harness.login()
        with respx.mock(assert_all_called=False) as router:
            router.post(TOKEN_ENDPOINT).mock(
                return_value=httpx.Response(200, json={"access_token": "m", "expires_in": 60})
            )
            router.post("https://map.corp.example/api/v1/route").mock(
                return_value=httpx.Response(status)
            )
            response = await _hints(harness)
        assert response.json() == {"available": False, "hints": []}
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


async def test_hints_without_map_or_session(harness: Harness) -> None:
    assert (await _hints(harness)).status_code == 401
    await harness.login()
    assert (await _hints(harness)).json() == {"available": False, "hints": []}
    short = await _hints(harness, purpose="x")
    assert short.status_code == 400
