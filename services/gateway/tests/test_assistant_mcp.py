"""``/gw/v1/assistant/mcp``: apps as assistant capabilities (ADR-0072)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from assistant_keys import AUDIENCE, CONTEXT_ISSUER, ISSUER, AssistKeys
from gateway_testkit import (
    APP_ID,
    RELEASE_ID,
    SLUG,
    TENANT,
    FakeControlPlane,
    Harness,
    all_scopes,
    build_harness,
    manifest_dict,
    release_doc,
)

from papaia_studio_gateway.assistant_auth import AssistantAuth, JwksSource, MemoryJtiStore
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.routes_assistant import AssistantSettings, AssistantSurface, tool_name

HR_API = "https://hr.example.com/api"
MCP = "/gw/v1/assistant/mcp"
TONER = tool_name(SLUG, "toner")
STAFF = tool_name(SLUG, "staff")


def assistant_manifest() -> dict[str, Any]:
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append({"kind": "view", "view": "toner-stock"})
    manifest["spec"]["assistant"] = {
        "queries": [
            {
                "name": "toner",
                "title": {"de": "Tonerbestand", "en": "Toner stock"},
                "examples": {"de": ["Wie viel Toner ist noch da?"], "en": ["How much toner?"]},
                "source": {"view": "toner-stock"},
                "params": {"site": {"from_input": "site"}},
                "inputs": [
                    {
                        "name": "site",
                        "title": {"de": "Standort", "en": "Site"},
                        "values": ["north", "south"],
                    }
                ],
                "columns": ["item", "level"],
                "max_rows": 2,
            },
            {
                "name": "staff",
                "title": {"de": "Personal", "en": "Staff"},
                "examples": {"de": ["Wer arbeitet hier?"]},
                "source": {"view": "staff-list"},
                "columns": ["name"],
            },
        ]
    }
    return manifest


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


@pytest.fixture
def control_plane() -> FakeControlPlane:
    cp = FakeControlPlane()
    manifest = assistant_manifest()
    cp.add_release(release_doc(manifest=manifest, approved_scopes=all_scopes(manifest)))
    cp.bundle["views"].append(
        {
            "name": "toner-stock",
            "data_class": "public",
            "source": "hr-api",
            "query": "/toner",
            "params": {"site": {"type": "string"}},
        }
    )
    cp.assistant_apps = [
        {
            "app_id": APP_ID,
            "slug": SLUG,
            "name": "Purchase requests",
            "team": "purchasing",
            "purpose": "Internal purchase approvals and toner",
            "release_id": RELEASE_ID,
            "queries": ["toner", "staff"],
        }
    ]
    return cp


@pytest.fixture
async def harness(control_plane: FakeControlPlane, keys: AssistKeys) -> AsyncIterator[Harness]:
    h = build_harness(control_plane)
    h.gateway.assistant = AssistantSurface(
        AssistantAuth(
            issuer=ISSUER,
            audience=AUDIENCE,
            parties=frozenset({"assist-gate"}),
            token_keys=JwksSource(None, document=keys.idp_jwks()),
            context_issuer=CONTEXT_ISSUER,
            context_keys=JwksSource(None, document=keys.ctx_jwks()),
            claims=ClaimMapping(department="department"),
            jti_store=MemoryJtiStore(),
        ),
        AssistantSettings(rate_per_minute=30, drafts_per_hour=2),
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def headers(keys: AssistKeys, *, room: str | None = "direct", **token: Any) -> dict[str, str]:
    bearer = keys.token(**token)
    return {
        "Authorization": f"Bearer {bearer}",
        "X-Papaia-Assist-Context": keys.context(
            bearer, str(token.get("sub", "u-alice")), ty_room=room
        ),
    }


async def rpc(
    h: Harness, keys: AssistKeys, method: str, params: dict[str, Any] | None = None, **kw: Any
) -> httpx.Response:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    return await h.client.post(MCP, json=body, headers=headers(keys, **kw))


async def call(h: Harness, keys: AssistKeys, name: str, args: Any, **kw: Any) -> dict[str, Any]:
    response = await rpc(h, keys, "tools/call", {"name": name, "arguments": args}, **kw)
    assert response.status_code == 200, response.text
    return dict(response.json())


# ----------------------------------------------------------------------- protocol


async def test_initialize_and_notifications(harness: Harness, keys: AssistKeys) -> None:
    init = await rpc(harness, keys, "initialize", {"protocolVersion": "2025-06-18"})
    assert init.status_code == 200
    result = init.json()["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    note = await harness.client.post(
        MCP,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=headers(keys),
    )
    assert note.status_code == 202
    assert (await harness.client.get(MCP, headers=headers(keys))).status_code == 405
    unknown = await rpc(harness, keys, "resources/list")
    assert unknown.json()["error"]["code"] == -32601


async def test_the_channel_is_off_without_configuration(control_plane: FakeControlPlane) -> None:
    h = build_harness(control_plane)
    response = await h.client.post(MCP, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert response.status_code == 404
    await h.client.aclose()


# --------------------------------------------------------------------- tools/list


async def test_tools_list_offers_find_and_typed_read_tools(
    harness: Harness, keys: AssistKeys
) -> None:
    response = await rpc(harness, keys, "tools/list")
    tools = {t["name"]: t for t in response.json()["result"]["tools"]}
    # The staff query is employee data: above the default assistant ceiling (internal).
    assert set(tools) == {"find_apps", TONER}
    toner = tools[TONER]
    assert toner["annotations"]["readOnlyHint"] is True
    assert toner["inputSchema"]["properties"]["site"]["enum"] == ["north", "south"]
    assert toner["inputSchema"]["additionalProperties"] is False
    assert toner["_meta"]["papaia/data_class"] == "public"
    assert toner["_meta"]["papaia/contract_digest"].startswith("sha256:")


async def test_unapproved_and_unreviewed_queries_are_not_offered(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["approved_scopes"] = [s for s in release["approved_scopes"] if s != "assistant:toner"]
    response = await rpc(harness, keys, "tools/list")
    assert [t["name"] for t in response.json()["result"]["tools"]] == ["find_apps"]
    called = await call(harness, keys, TONER, {"site": "north"})
    assert called["error"]["code"] == -32602
    release["approved_scopes"] = all_scopes(assistant_manifest())
    release["reviewed"] = False
    harness.gateway.state._releases.clear()  # noqa: SLF001 - forget the cached release
    response = await rpc(harness, keys, "tools/list")
    assert [t["name"] for t in response.json()["result"]["tools"]] == ["find_apps"]


async def test_apps_beyond_the_persons_reach_are_not_offered(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["manifest"]["spec"]["visibility"] = {"reach": "team", "groups": ["purchasing"]}
    response = await rpc(harness, keys, "tools/list", sub="u-outsider", groups=["sales"])
    assert [t["name"] for t in response.json()["result"]["tools"]] == ["find_apps"]
    found = await call(
        harness, keys, "find_apps", {"purpose": "toner stock"}, sub="u-outsider", groups=["sales"]
    )
    assert found["result"]["structuredContent"]["items"] == []


async def test_group_rooms_only_see_public_queries(harness: Harness, keys: AssistKeys) -> None:
    response = await rpc(harness, keys, "tools/list", room="group")
    assert {t["name"] for t in response.json()["result"]["tools"]} == {"find_apps", TONER}


# ------------------------------------------------------------------------ find_apps


async def test_find_apps_answers_in_the_suite_format(harness: Harness, keys: AssistKeys) -> None:
    found = await call(harness, keys, "find_apps", {"purpose": "Wie viel Toner ist da?"})
    content = found["result"]["structuredContent"]
    assert content["format"] == "papaia.find/1"
    item = content["items"][0]
    assert item["name"] == "Purchase requests"
    # The id keeps working when the app gets another address (ADR-0044).
    assert item["link"] == f"{harness.gateway.config.public_url}/run/{item['id']}"
    assert item["id"] == harness.control_plane.assistant_apps[0]["app_id"]
    assert item["target"] == "app_run"
    assert item["features"] == []
    assert 0 < item["score"] <= 1
    refused = await call(harness, keys, "find_apps", {"purpose": "x"})
    assert refused["result"]["isError"] is True


# ------------------------------------------------------------------------ tools/call


@respx.mock
async def test_a_query_answers_with_columns_rows_and_class(
    harness: Harness, keys: AssistKeys
) -> None:
    route = respx.get(f"{HR_API}/toner").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"item": "black", "level": 3, "secret": "x"},
                {"item": "cyan", "level": 1, "secret": "y"},
                {"item": "magenta", "level": 0, "secret": "z"},
            ],
        )
    )
    answer = await call(harness, keys, TONER, {"site": "north"})
    result = answer["result"]
    assert result["isError"] is False
    assert result["_meta"]["papaia/data_class"] == "public"
    assert result["structuredContent"] == {
        "columns": ["item", "level"],
        "rows": [{"item": "black", "level": 3}, {"item": "cyan", "level": 1}],
        "truncated": True,
        "data_class": "public",
    }
    assert route.calls.last.request.url.params["site"] == "north"
    decision = harness.decisions()[-1]
    assert decision.channel == "assistant"
    assert decision.method == "assistant.query"
    assert decision.scope == "assistant:toner"
    assert decision.decision == "allow"
    event = harness.sink.events("assistant_call")[-1]
    assert event["assistant"] == "assist:team-helper"
    assert event["outcome"] == "allow"
    assert "u-alice" not in str(event)


@respx.mock
async def test_inputs_are_checked_against_the_declaration(
    harness: Harness, keys: AssistKeys
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=[]))
    cases: list[Any] = [{"site": "west"}, {"site": "north", "extra": 1}, {}, {"site": 3}, []]
    for args in cases:
        answer = await call(harness, keys, TONER, args)
        assert answer["result"]["structuredContent"] == {"error": "invalid_input"}, args


async def test_a_killed_app_or_query_answers_nothing(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    control_plane.kill("scope", "assistant:toner")
    await harness.gateway.state.poll_once()
    response = await rpc(harness, keys, "tools/list")
    assert [t["name"] for t in response.json()["result"]["tools"]] == ["find_apps"]
    control_plane.switches.clear()
    control_plane.kill("app", APP_ID)
    await harness.gateway.state.poll_once()
    answer = await call(harness, keys, TONER, {"site": "north"})
    assert "result" not in answer or answer["result"]["isError"] is True


@respx.mock
async def test_answers_above_the_room_are_refused(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(
        return_value=httpx.Response(200, json=[{"item": "black", "level": 3}])
    )
    # The view turns out to hold internal data (catalog change after release).
    view = next(v for v in control_plane.bundle["views"] if v["name"] == "toner-stock")
    view["data_class"] = "internal"
    harness.reload_bundle()
    group = await call(harness, keys, TONER, {"site": "north"}, room="group")
    assert group["error"]["code"] == -32602  # no longer offered in a group room
    direct = await call(harness, keys, TONER, {"site": "north"})
    assert direct["result"]["structuredContent"]["data_class"] == "internal"


@respx.mock
async def test_the_room_ceiling_is_checked_on_the_actual_answer(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(
        return_value=httpx.Response(200, json=[{"item": "black", "level": 3}])
    )
    # Declared public, but one column is internal: the real answer is internal.
    view = next(v for v in control_plane.bundle["views"] if v["name"] == "toner-stock")
    view["column_classes"] = {"level": "internal"}
    harness.reload_bundle()
    group = await call(harness, keys, TONER, {"site": "north"}, room="group")
    assert group["result"]["structuredContent"] == {"error": "room_class"}
    assert harness.decisions()[-1].decision == "deny"
    assert "assistant_room_class" in harness.decisions()[-1].reason_codes
    direct = await call(harness, keys, TONER, {"site": "north"})
    assert direct["result"]["structuredContent"]["rows"] == [{"item": "black", "level": 3}]


@respx.mock
async def test_data_beyond_the_persons_rights_is_refused(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=[]))
    view = next(v for v in control_plane.bundle["views"] if v["name"] == "toner-stock")
    view["required_groups"] = ["facility"]
    harness.reload_bundle()
    answer = await call(harness, keys, TONER, {"site": "north"})
    assert answer["result"]["structuredContent"] == {"error": "forbidden"}
    assert harness.decisions()[-1].decision == "deny"
    assert harness.decisions()[-1].channel == "assistant"


# ------------------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    ("token", "status"),
    [
        ({"aud": "papaia-studio-api"}, 401),
        ({"azp": "studio-console"}, 403),
        ({"client_id": "assist-gate"}, 403),
    ],
)
async def test_wrong_tokens_are_refused_and_reported(
    harness: Harness, keys: AssistKeys, token: dict[str, Any], status: int
) -> None:
    response = await rpc(harness, keys, "tools/list", **token)
    assert response.status_code == status
    assert harness.sink.events("assistant_auth_refused")


async def test_a_missing_context_is_refused(harness: Harness, keys: AssistKeys) -> None:
    response = await harness.client.post(
        MCP,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": f"Bearer {keys.token()}"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "context_missing"


async def test_calls_are_rate_limited_per_person(harness: Harness, keys: AssistKeys) -> None:
    assert harness.gateway.assistant is not None
    harness.gateway.assistant = AssistantSurface(
        harness.gateway.assistant.auth, AssistantSettings(rate_per_minute=2)
    )
    statuses = [(await rpc(harness, keys, "ping")).status_code for _ in range(3)]
    assert statuses == [200, 200, 429]


async def test_four_foreign_calls_are_refused_and_counted(
    harness: Harness, keys: AssistKeys
) -> None:
    """STU-23-A4: other audience, other calling client, no context, a reused context."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    reused = headers(keys)
    assert (await harness.client.post(MCP, json=body, headers=reused)).status_code == 200
    attempts = [
        headers(keys, aud="papaia-studio-api"),
        headers(keys, azp="studio-console"),
        {"Authorization": reused["Authorization"]},
        reused,
    ]
    before = len(harness.sink.events("assistant_auth_refused"))
    statuses = [
        (await harness.client.post(MCP, json=body, headers=h)).status_code for h in attempts
    ]
    assert statuses == [401, 403, 401, 401]
    codes = [e["code"] for e in harness.sink.events("assistant_auth_refused")[before:]]
    assert codes == ["token_audience", "token_party", "context_missing", "context_replay"]


@pytest.mark.parametrize(
    ("locale", "message", "hint"),
    [
        (
            "de",
            "Diese Aktion ist nur in der App möglich.",
            "Öffnen Sie die App ‚Purchase requests‘.",
        ),
        ("en", "This action is only possible in the app.", "Open the app 'Purchase requests'."),
    ],
)
async def test_a_write_function_is_refused_with_a_link_to_the_app(
    harness: Harness, keys: AssistKeys, locale: str, message: str, hint: str
) -> None:
    """STU-23-A6: writing through the assistant channel is not decided (ADR-0072 phase 3)."""
    answer = await call(harness, keys, f"{SLUG}-approve", {"id": "7"}, locale=locale)
    result = answer["result"]
    assert result["isError"] is True
    assert result["structuredContent"] == {
        "error": "STUDIO-ASSIST-001",
        "message": message,
        "hint": hint,
        "target": "studio:app_run",
        "link": f"{harness.gateway.config.public_url}/a/{SLUG}",
    }
    event = harness.sink.events("assistant_write_refused")[-1]
    assert event["app"] == APP_ID
    assert "approve" not in str(event)


async def test_a_declared_read_query_is_not_called_a_write(
    harness: Harness, keys: AssistKeys
) -> None:
    # The staff query is declared but above the ceiling: unknown, not "only in the app".
    answer = await call(harness, keys, STAFF, {})
    assert answer["error"]["code"] == -32602
    unknown = await call(harness, keys, "other-app-approve", {})
    assert unknown["error"]["code"] == -32602
