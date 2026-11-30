"""Group rooms by the smallest common denominator (ADR-0072, S-20).

Assist names the members of a group room in a signed participant list
(``X-Papaia-Room-Participants``: bound to one question, at most 60 seconds,
used once). Studio computes the rights itself, for every participant: an app
that one participant may not open is neither offered nor answered (refusal);
an answer that every participant may open but not every one may see in full
is abstracted to the query's ``group_summary``. Rooms without a list get
public content only. No answer and no log entry says which member lacks the
right.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import jwt
import pytest
import respx
from assistant_keys import AUDIENCE, CONTEXT_ISSUER, ISSUER, AssistKeys
from cryptography.hazmat.primitives.asymmetric import ec
from gateway_testkit import (
    APP_ID,
    RELEASE_ID,
    SLUG,
    FakeControlPlane,
    Harness,
    all_scopes,
    build_harness,
    manifest_dict,
    release_doc,
)

from papaia_studio_gateway.assistant_auth import (
    PARTICIPANTS_HEADER,
    AssistantAuth,
    JwksSource,
    MemoryJtiStore,
)
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.routes_assistant import AssistantSettings, AssistantSurface, tool_name

HR_API = "https://hr.example.com/api"
MCP = "/gw/v1/assistant/mcp"
TONER = tool_name(SLUG, "toner")
ROWS = [
    {"item": "black", "level": 3, "note": "x"},
    {"item": "black", "level": 2, "note": "y"},
    {"item": "cyan", "level": 1, "note": "z"},
]
GROUP_KEYS = {"room", "abstracted", "columns", "rows", "count", "truncated", "link", "data_class"}


def _manifest(*, claim_bound: bool = False, summary: dict[str, Any] | None = None) -> Any:
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append({"kind": "view", "view": "toner-stock"})
    query: dict[str, Any] = {
        "name": "toner",
        "title": {"de": "Tonerbestand", "en": "Toner stock"},
        "examples": {"de": ["Wie viel Toner ist noch da?"]},
        "source": {"view": "toner-stock"},
        "params": {"site": {"from_input": "site"}},
        "inputs": [{"name": "site", "title": {"de": "Standort"}, "values": ["north", "south"]}],
        "columns": ["item", "level"],
        "max_rows": 5,
        "group_summary": summary if summary is not None else {"columns": ["item"]},
    }
    if claim_bound:
        query["params"] = {"site": {"from_claim": "department"}}
        query["inputs"] = []
    manifest["spec"]["assistant"] = {"queries": [query]}
    return manifest


def _member(sub: str, **extra: Any) -> dict[str, Any]:
    member: dict[str, Any] = {
        "person_id": "p-" + sub.removeprefix("u-"),
        "sub": sub,
        "groups": ["purchasing"],
        "roles": [],
        "attributes": {"department": "north"},
        "may_open": True,
    }
    member.update(extra)
    return member


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


def _install(cp: FakeControlPlane, manifest: Any) -> None:
    cp.add_release(release_doc(manifest=manifest, approved_scopes=all_scopes(manifest)))


@pytest.fixture
def control_plane() -> FakeControlPlane:
    cp = FakeControlPlane()
    _install(cp, _manifest())
    cp.bundle["views"].append(
        {
            "name": "toner-stock",
            "data_class": "internal",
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
            "release_id": RELEASE_ID,
            "queries": ["toner"],
        }
    ]
    cp.assistant_members = [_member("u-bob"), _member("u-carol")]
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
            claims=ClaimMapping(department="department", person_id="person_id"),
            jti_store=MemoryJtiStore(),
        ),
        AssistantSettings(rate_per_minute=60, group_rate_per_minute=30),
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _headers(
    keys: AssistKeys, *others: str, listed: bool = True, room: str = "group", **signed: Any
) -> dict[str, str]:
    """A group-room call of Alice; ``others`` are the further participants."""
    bearer = keys.token(person_id="p-alice")
    headers = {
        "Authorization": f"Bearer {bearer}",
        "X-Papaia-Assist-Context": keys.context(bearer, ty_room=room),
    }
    if listed:
        subs = signed.pop("subs", ["u-alice", *others])
        headers[PARTICIPANTS_HEADER] = keys.participants(*subs, **signed)
    return headers


async def _send(
    h: Harness, headers: dict[str, str], method: str, params: dict[str, Any] | None = None
) -> httpx.Response:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return await h.client.post(MCP, json=body, headers=headers)


async def _ask(h: Harness, headers: dict[str, str], args: Any = None) -> httpx.Response:
    params = {"name": TONER, "arguments": {"site": "north"} if args is None else args}
    return await _send(h, headers, "tools/call", params)


async def _content(h: Harness, headers: dict[str, str], args: Any = None) -> dict[str, Any]:
    response = await _ask(h, headers, args)
    assert response.status_code == 200, response.text
    data = response.json()
    assert "result" in data, data
    return dict(data["result"])


async def _listed(h: Harness, headers: dict[str, str]) -> set[str]:
    response = await _send(h, headers, "tools/list")
    assert response.status_code == 200, response.text
    return {t["name"] for t in response.json()["result"]["tools"]}


def _reload_release(h: Harness, cp: FakeControlPlane, manifest: Any) -> None:
    _install(cp, manifest)
    h.gateway.state._releases.clear()  # noqa: SLF001 - forget the cached release


def _require_purchasing(h: Harness, cp: FakeControlPlane) -> None:
    view = next(v for v in cp.bundle["views"] if v["name"] == "toner-stock")
    view["required_groups"] = ["purchasing"]
    h.reload_bundle()


# ----------------------------------------------------------------- the outcomes


@respx.mock
async def test_every_member_may_see_it_so_the_room_gets_the_full_answer(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    result = await _content(harness, _headers(keys, "u-bob"))
    content = result["structuredContent"]
    assert set(content) == GROUP_KEYS
    assert content["abstracted"] is False
    assert content["rows"] == [{"item": r["item"], "level": r["level"]} for r in ROWS]
    assert content["count"] == 3
    assert content["data_class"] == "internal"
    assert content["link"].endswith(f"/a/{SLUG}")
    assert result["_meta"]["papaia/data_class"] == "internal"
    # The lookup names the other participants by subject, never the caller.
    assert {"app_id": APP_ID, "subs": ["u-bob"]} in control_plane.member_lookups
    decision = harness.decisions()[-1]
    assert decision.details["room_members"] == 2
    assert decision.details["room_abstracted"] == 0
    event = harness.sink.events("assistant_call")[-1]
    assert event["members"] == 2
    assert event["room_outcome"] == "full"


@respx.mock
async def test_a_participant_without_the_right_causes_refusal(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    hr = respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    control_plane.assistant_members[1]["may_open"] = False
    result = await _content(harness, _headers(keys, "u-bob", "u-carol"))
    assert result["isError"] is True
    assert result["structuredContent"] == {"error": "forbidden"}
    assert hr.call_count == 0  # nothing is read for a room that may not see the app
    text = str(result)
    for secret in ("black", "p-carol", "u-carol", "p-bob", "u-bob"):
        assert secret not in text, secret
    event = harness.sink.events("assistant_call")[-1]
    assert event["outcome"] == "room_rights"
    assert event["room_outcome"] == "room_rights"
    assert "carol" not in str(event)
    assert "bob" not in str(event)


async def test_the_app_list_is_the_intersection_of_the_participants(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    assert TONER in await _listed(harness, _headers(keys, "u-bob", "u-carol"))
    control_plane.assistant_members[0]["may_open"] = False
    assert await _listed(harness, _headers(keys, "u-bob", "u-carol")) == {"find_apps"}
    # Alice alone still sees her app.
    assert TONER in await _listed(harness, _headers(keys))


@respx.mock
async def test_who_lacks_the_right_does_not_change_the_answer(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    control_plane.assistant_members[0]["may_open"] = False
    without_bob = await _content(harness, _headers(keys, "u-bob", "u-carol"))
    control_plane.assistant_members[0]["may_open"] = True
    control_plane.assistant_members[1]["may_open"] = False
    without_carol = await _content(harness, _headers(keys, "u-bob", "u-carol"))
    assert without_bob == without_carol


@respx.mock
async def test_unknown_participants_count_as_without_the_right(
    harness: Harness, keys: AssistKeys
) -> None:
    hr = respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    result = await _content(harness, _headers(keys, "u-bob", "u-guest"))
    assert result["structuredContent"] == {"error": "forbidden"}
    assert hr.call_count == 0


@respx.mock
async def test_reader_groups_and_clearance_are_checked_per_member(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    _require_purchasing(harness, control_plane)
    full = await _content(harness, _headers(keys, "u-bob"))
    assert full["structuredContent"]["abstracted"] is False
    control_plane.assistant_members[0]["groups"] = ["sales"]
    abstracted = await _content(harness, _headers(keys, "u-bob"))
    content = abstracted["structuredContent"]
    assert content["abstracted"] is True
    # Only the harmless column, distinct values, and the declared count.
    assert content["columns"] == ["item"]
    assert content["rows"] == [{"item": "black"}, {"item": "cyan"}]
    assert content["count"] == 3
    assert "level" not in str(abstracted)
    assert harness.sink.events("assistant_call")[-1]["room_outcome"] == "abstracted"
    assert harness.decisions()[-1].details["room_abstracted"] == 1


@respx.mock
async def test_claim_bound_rows_need_the_same_claim_for_every_member(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    _reload_release(harness, control_plane, _manifest(claim_bound=True))
    same = await _content(harness, _headers(keys, "u-bob"), {})
    assert same["structuredContent"]["abstracted"] is False
    control_plane.assistant_members[0]["attributes"] = {"department": "south"}
    other = await _content(harness, _headers(keys, "u-bob"), {})
    assert other["structuredContent"]["abstracted"] is True
    control_plane.assistant_members[0]["attributes"] = {}
    unknown = await _content(harness, _headers(keys, "u-bob"), {})
    assert unknown["structuredContent"]["abstracted"] is True


@respx.mock
async def test_without_a_summary_the_room_gets_only_the_link(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    manifest = _manifest()
    del manifest["spec"]["assistant"]["queries"][0]["group_summary"]
    _reload_release(harness, control_plane, manifest)
    _require_purchasing(harness, control_plane)
    control_plane.assistant_members[0]["groups"] = ["sales"]
    content = (await _content(harness, _headers(keys, "u-bob")))["structuredContent"]
    assert content["abstracted"] is True
    assert (content["columns"], content["rows"], content["count"]) == ([], [], None)
    assert content["link"].endswith(f"/a/{SLUG}")


@respx.mock
async def test_a_summary_column_above_internal_is_dropped_at_runtime(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    view = next(v for v in control_plane.bundle["views"] if v["name"] == "toner-stock")
    view["column_classes"] = {"item": "confidential"}
    _require_purchasing(harness, control_plane)
    control_plane.assistant_members[0]["groups"] = ["sales"]
    content = (await _content(harness, _headers(keys, "u-bob")))["structuredContent"]
    # The catalog now rates the column above internal: the summary leaves it out.
    assert content["abstracted"] is True
    assert (content["columns"], content["rows"]) == ([], [])
    assert content["count"] == 3
    assert content["data_class"] == "public"


@respx.mock
async def test_a_room_with_only_the_caller_needs_no_lookup(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    content = (await _content(harness, _headers(keys)))["structuredContent"]
    assert content["abstracted"] is False
    assert control_plane.member_lookups == []


# ------------------------------------------------------------------ unlisted rooms


@respx.mock
async def test_a_group_room_without_a_list_gets_public_content_only(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    unlisted = await _ask(harness, _headers(keys, listed=False))
    assert unlisted.json()["error"]["code"] == -32602  # internal query not offered
    view = next(v for v in control_plane.bundle["views"] if v["name"] == "toner-stock")
    view["data_class"] = "public"
    harness.reload_bundle()
    public = await _content(harness, _headers(keys, listed=False))
    assert "room" not in public["structuredContent"]  # the public-only path as before
    assert control_plane.member_lookups == []


# --------------------------------------------------------- the signed participant list


@pytest.mark.parametrize(
    ("signed", "status", "code"),
    [
        ({"subs": ["u-bob", "u-carol"]}, 403, "participants_caller"),
        ({"subs": ["u-alice", "u-alice"]}, 401, "participants_invalid"),
        ({"subs": ["u-alice", *(f"u-{i}" for i in range(100))]}, 401, "participants_invalid"),
        ({"subs": []}, 401, "participants_invalid"),
        ({"subs": ["u-alice", "bad sub"]}, 401, "participants_invalid"),
        ({"aud": "papaia-studio-api"}, 401, "participants_audience"),
        ({"iss": "https://evil.example.com"}, 401, "participants_issuer"),
        ({"qid": None}, 401, "participants_invalid"),
        ({"qid": "x" * 200}, 401, "participants_invalid"),
        ({"room_id": None}, 401, "participants_invalid"),
        ({"jti": None}, 401, "participants_invalid"),
        ({"extra": "claim"}, 401, "participants_invalid"),
        ({"iat": 1_000, "exp": 1_050}, 401, "participants_expired"),
        ({"exp": 2_000_000_000, "iat": 2_000_000_000 - 120}, 401, "participants_lifetime"),
        ({"header": {"kid": "ctx-1", "typ": "JWT"}}, 401, "participants_invalid"),
        (
            {"header": {"kid": "ctx-1", "typ": "papaia-room-participants+jwt", "jku": "x"}},
            401,
            "participants_invalid",
        ),
    ],
)
async def test_lists_outside_the_contract_are_refused(
    harness: Harness, keys: AssistKeys, signed: dict[str, Any], status: int, code: str
) -> None:
    response = await _ask(harness, _headers(keys, **signed))
    assert response.status_code == status, response.text
    assert response.json()["code"] == code
    assert harness.sink.events("assistant_auth_refused")[-1]["code"] == code


async def test_a_forged_list_is_refused(harness: Harness, keys: AssistKeys) -> None:
    other = ec.generate_private_key(ec.SECP256R1())
    response = await _ask(harness, _headers(keys, "u-bob", key=other))
    assert response.status_code == 401
    assert response.json()["code"] == "participants_signature"


async def test_an_unsigned_list_is_refused(harness: Harness, keys: AssistKeys) -> None:
    headers = _headers(keys, listed=False)
    claims = jwt.decode(keys.participants("u-alice", "u-bob"), options={"verify_signature": False})
    headers[PARTICIPANTS_HEADER] = jwt.encode(
        claims, "", algorithm="none", headers={"typ": "papaia-room-participants+jwt"}
    )
    response = await _ask(harness, headers)
    assert response.status_code == 401
    assert response.json()["code"] == "participants_invalid"


@respx.mock
async def test_a_list_is_used_once(harness: Harness, keys: AssistKeys) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    listed = keys.participants("u-alice", "u-bob")
    first = _headers(keys, listed=False)
    first[PARTICIPANTS_HEADER] = listed
    assert (await _content(harness, first))["structuredContent"]["abstracted"] is False
    again = _headers(keys, listed=False)  # a fresh context, the same list
    again[PARTICIPANTS_HEADER] = listed
    response = await _ask(harness, again)
    assert response.status_code == 401
    assert response.json()["code"] == "participants_replay"


@respx.mock
async def test_a_refused_list_does_not_burn_the_context(harness: Harness, keys: AssistKeys) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    headers = _headers(keys, "u-bob", aud="papaia-studio-api")
    assert (await _ask(harness, headers)).json()["code"] == "participants_audience"
    headers[PARTICIPANTS_HEADER] = keys.participants("u-alice", "u-bob")
    response = await _ask(harness, headers)
    assert response.status_code == 200, response.text


async def test_a_list_in_a_direct_conversation_is_refused(
    harness: Harness, keys: AssistKeys
) -> None:
    response = await _ask(harness, _headers(keys, "u-bob", room="direct"))
    assert response.status_code == 401
    assert response.json()["code"] == "participants_invalid"


async def test_members_in_the_context_are_no_longer_accepted(
    harness: Harness, keys: AssistKeys
) -> None:
    bearer = keys.token(person_id="p-alice")
    context = keys.context(
        bearer, ty_room="group", ty_participants={"count": 2, "person_ids": ["p-alice", "p-bob"]}
    )
    response = await _ask(
        harness, {"Authorization": f"Bearer {bearer}", "X-Papaia-Assist-Context": context}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "context_invalid"


@respx.mock
async def test_the_question_of_the_list_is_logged_with_the_call(
    harness: Harness, keys: AssistKeys
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    await _content(harness, _headers(keys, "u-bob", qid="q-4711"))
    event = harness.sink.events("assistant_call")[-1]
    assert event["question"] == "q-4711"
    assert "room-7" not in str(event)


# ------------------------------------------------------------------------- limits


@respx.mock
async def test_group_answers_are_rate_limited_per_person(
    harness: Harness, keys: AssistKeys
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))
    assert harness.gateway.assistant is not None
    harness.gateway.assistant = AssistantSurface(
        harness.gateway.assistant.auth, AssistantSettings(group_rate_per_minute=1)
    )
    first = await _content(harness, _headers(keys, "u-bob"))
    assert first["structuredContent"]["abstracted"] is False
    second = await _content(harness, _headers(keys, "u-bob"))
    assert second["structuredContent"] == {"error": "rate_limited"}
    assert harness.sink.events("assistant_call")[-1]["room_outcome"] == "rate_limited"


@respx.mock
async def test_an_unreachable_directory_refuses_instead_of_guessing(
    harness: Harness, keys: AssistKeys, monkeypatch: Any
) -> None:
    respx.get(f"{HR_API}/toner").mock(return_value=httpx.Response(200, json=ROWS))

    async def down(**_: Any) -> Any:
        from papaia_studio_gateway.controlplane import ControlPlaneError  # noqa: PLC0415

        raise ControlPlaneError("down")

    monkeypatch.setattr(harness.gateway.control_plane, "assistant_members", down)
    listed = await _send(harness, _headers(keys, "u-bob"), "tools/list")
    assert listed.json()["error"]["code"] == -32603
    result = await _ask(harness, _headers(keys, "u-bob"))
    assert result.json()["error"]["code"] == -32603


def test_a_query_without_summary_keeps_its_contract_digest() -> None:
    import hashlib  # noqa: PLC0415
    import json  # noqa: PLC0415

    from papaia_studio_core.manifest import manifest_from_mapping  # noqa: PLC0415
    from papaia_studio_gateway.routes_assistant import contract_digest  # noqa: PLC0415

    manifest = _manifest()
    del manifest["spec"]["assistant"]["queries"][0]["group_summary"]
    query = manifest_from_mapping(manifest).assistant_queries[0]
    before = query.model_dump(mode="json")
    before.pop("group_summary")
    material = json.dumps(before, sort_keys=True, separators=(",", ":"))
    assert contract_digest(query) == "sha256:" + hashlib.sha256(material.encode()).hexdigest()
    with_summary = manifest_from_mapping(_manifest()).assistant_queries[0]
    assert contract_digest(with_summary) != contract_digest(query)
