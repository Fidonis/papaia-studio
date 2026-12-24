"""Studio as a task source: the channel ``tasks`` (security 1.4, "Aufgabenquellen").

The personal area (``papaia-me``), the workplace (``papaia-work``), the workflow
module (``flow-console``) and Studio itself (``papaia-studio-gateway``) exchange
the person's token for Studio's audience and read ``GET /api/v1/me/tasks`` and
``/summary``; ``flow-console`` also lists the person's apps. Such a caller
reaches no other route: the gateway answers 403 before anything is forwarded,
and the control plane checks caller and channel again (ADR-0091).
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import jwt
import pytest
from assistant_keys import ISSUER, AssistKeys
from gateway_testkit import FakeControlPlane, Harness, build_harness

from papaia_studio_gateway.assistant_auth import JwksSource
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.task_source import (
    DEFAULT_CALLERS,
    TaskSourceAuth,
    TaskSourceError,
    TaskSourceSurface,
    app_choices,
)

AUDIENCE = "papaia-studio"
CALLERS = frozenset({"papaia-me", "flow-console", "papaia-studio-gateway", "papaia-work"})
TASKS = "/api/v1/me/tasks"
SUMMARY = "/api/v1/me/tasks/summary"
APPS = "/api/v1/apps/catalog?limit=200"


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


def _auth(idp: AssistKeys, **overrides: Any) -> TaskSourceAuth:
    values: dict[str, Any] = {
        "issuer": ISSUER,
        "audience": AUDIENCE,
        "callers": CALLERS,
        "keys": JwksSource(None, document=idp.idp_jwks()),
        "claims": ClaimMapping(department="department", person_id="person_id"),
    }
    values.update(overrides)
    return TaskSourceAuth(**values)


def _token(keys: AssistKeys, sub: str = "u-anna", **overrides: Any) -> str:
    claims: dict[str, Any] = {"aud": AUDIENCE, "azp": "papaia-me", "person_id": f"p-{sub}"}
    claims.update(overrides)
    return keys.token(sub, **claims)


@pytest.fixture
async def harness(keys: AssistKeys) -> AsyncIterator[Harness]:
    h = build_harness(FakeControlPlane())
    h.gateway.task_source = TaskSourceSurface(_auth(keys), rate_per_minute=30)
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _assertion(h: Harness) -> dict[str, Any]:
    claims: dict[str, Any] = jwt.decode(
        h.control_plane.proxied[-1].headers["x-papaia-studio-principal"],
        options={"verify_signature": False},
    )
    return claims


def test_the_shipped_callers_are_those_of_the_table() -> None:
    from test_components import _env  # noqa: PLC0415

    from papaia_studio_gateway.config import load_settings  # noqa: PLC0415

    assert load_settings(_env()).task_source_parties == DEFAULT_CALLERS == CALLERS


@pytest.mark.parametrize("caller", sorted(CALLERS))
@pytest.mark.parametrize("path", [TASKS, SUMMARY])
async def test_the_callers_read_the_task_routes(
    harness: Harness, keys: AssistKeys, caller: str, path: str
) -> None:
    bearer = _token(keys, azp=caller)
    response = await harness.client.get(path, headers={"Authorization": f"Bearer {bearer}"})
    assert response.status_code == 201, response.text  # the fake control plane's answer
    assert harness.control_plane.proxied[-1].url.path == path
    claims = _assertion(harness)
    assert claims["sub"] == "u-anna"
    assert claims["ty_channel"] == "tasks"
    assert claims["ty_caller"] == caller
    assert claims["ty_person"] == "p-u-anna"
    # No sign-in time is vouched for: the channel reaches no step-up route.
    assert "auth_time" not in claims
    # The person's token never travels on: the control plane gets the assertion only.
    assert "authorization" not in harness.control_plane.proxied[-1].headers
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("caller", sorted(CALLERS))
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/apps"),
        ("GET", "/api/v1/me"),
        ("GET", "/api/v1/me/tasks/flow"),
        ("POST", "/api/v1/apps"),
        ("POST", TASKS),
        ("DELETE", TASKS),
        ("GET", "/api/v1/reviews"),
        ("GET", "/api/v1/me/apps"),
        ("GET", "/api/v1/apps/catalog"),
        ("GET", "/api/v1/apps/catalog?limit=50"),
        ("GET", "/api/v1/apps/catalog?limit=200&q=x"),
        ("GET", "/api/v1/apps/catalog?limit=200&limit=200"),
        ("GET", "/api/v1/apps/catalog?limit=20%30"),
        ("GET", "/api/v1/apps/catalog/facets?limit=200"),
        ("POST", "/api/v1/apps/catalog?limit=200"),
    ],
)
async def test_a_console_token_on_another_route_answers_403(
    harness: Harness, keys: AssistKeys, caller: str, method: str, path: str
) -> None:
    bearer = _token(keys, azp=caller)
    response = await harness.client.request(
        method, path, headers={"Authorization": f"Bearer {bearer}"}, json={}
    )
    assert response.status_code == 403, response.text
    assert harness.control_plane.proxied == []
    (event,) = harness.sink.events("task_source_route_refused")
    assert event["caller"] == caller
    assert event["method"] == method
    assert bearer not in str(harness.sink.records)


@pytest.mark.parametrize("caller", sorted(CALLERS - {"flow-console"}))
async def test_only_flow_lists_the_apps(harness: Harness, keys: AssistKeys, caller: str) -> None:
    headers = {"Authorization": f"Bearer {_token(keys, azp=caller)}"}
    assert (await harness.client.get(APPS, headers=headers)).status_code == 403
    assert harness.control_plane.proxied == []


def _answer_apps(harness: Harness, monkeypatch: pytest.MonkeyPatch, answer: httpx.Response) -> None:
    """The control plane answers the app list with ``answer``."""

    async def send(request: httpx.Request, **_: Any) -> httpx.Response:
        harness.control_plane.proxied.append(request)
        return answer

    client = harness.gateway.api_http or harness.gateway.control_plane_http
    monkeypatch.setattr(client, "send", send)


async def test_flow_gets_only_what_an_author_chooses_an_app_by(
    harness: Harness, keys: AssistKeys, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = {"slug": "s", "owner": {"display_name": "Anna"}, "data_class": "internal"}
    items = [
        {**app, "id": "6f1c2b9e-1111-4c4c-8888-0123456789ab", "status": "reviewed",
         "name": "Leave\nrequest", "description": "Line one\n\x07\tline two"},
        {**app, "id": "a2", "status": "private", "name": "x" * 500, "description": "y" * 5000},
        {**app, "id": "a3", "status": "preview", "name": "Draft", "description": ""},
        {**app, "id": "a2", "status": "private", "name": "Twice", "description": ""},
        {**app, "id": "bad id", "status": "private", "name": "Bad", "description": ""},
        {**app, "id": "a4", "status": "private", "name": " ", "description": ""},
        {**app, "id": "a5", "status": "testgroup", "name": "No text", "description": None},
        "no app",
    ]  # fmt: skip
    answer = httpx.Response(200, json={"items": items, "next_page_token": "t"})
    _answer_apps(harness, monkeypatch, answer)
    headers = {"Authorization": f"Bearer {_token(keys, azp='flow-console')}"}
    response = await harness.client.get(APPS, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "items": [
            {
                "id": "6f1c2b9e-1111-4c4c-8888-0123456789ab",
                "name": "Leave request",
                "description": "Line one line two",
            },
            {"id": "a2", "name": "x" * 200, "description": "y" * 2000},
            {"id": "a5", "name": "No text", "description": ""},
        ]
    }
    sent = harness.control_plane.proxied[-1]
    assert (sent.url.path, sent.url.query) == ("/api/v1/apps/catalog", b"limit=200")
    assert _assertion(harness)["ty_caller"] == "flow-console"


def test_flows_list_never_exceeds_its_readers_bound() -> None:
    items = [{"id": f"a{n}", "name": f"App {n}", "status": "private"} for n in range(400)]
    choices = app_choices(json.dumps({"items": items}).encode())
    assert choices is not None
    assert len(choices["items"]) == 200


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (403, b'{"detail":"secret"}', 403),
        (500, b"boom", 502),
        (200, b"no json", 502),
        (200, b"[]", 502),
    ],
)
async def test_an_app_list_that_cannot_be_read_says_nothing_else(  # noqa: PLR0913, PLR0917
    harness: Harness,
    keys: AssistKeys,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    body: bytes,
    expected: int,
) -> None:
    _answer_apps(harness, monkeypatch, httpx.Response(status, content=body))
    headers = {"Authorization": f"Bearer {_token(keys, azp='flow-console')}"}
    response = await harness.client.get(APPS, headers=headers)
    assert response.status_code == expected
    assert "secret" not in response.text and "boom" not in response.text


async def test_a_client_the_operator_added_reads_tasks_only(keys: AssistKeys) -> None:
    h = build_harness(FakeControlPlane())
    h.gateway.task_source = TaskSourceSurface(_auth(keys, callers=CALLERS | {"own-portal"}))
    try:
        headers = {"Authorization": f"Bearer {_token(keys, azp='own-portal')}"}
        assert (await h.client.get(TASKS, headers=headers)).status_code == 201
        assert "ty_caller" not in _assertion(h)
        assert (await h.client.get(APPS, headers=headers)).status_code == 403
    finally:
        await h.client.aclose()


async def test_a_caller_outside_the_allow_list_is_refused(
    harness: Harness, keys: AssistKeys
) -> None:
    for party in ("assist-gate", "papaia-data", "papaia-studio-builder-mcp"):
        bearer = _token(keys, azp=party)
        response = await harness.client.get(TASKS, headers={"Authorization": f"Bearer {bearer}"})
        assert response.status_code == 403, party
    assert harness.control_plane.proxied == []
    assert {e["code"] for e in harness.sink.events("task_source_refused")} == {"caller"}


async def test_the_gateway_on_its_own_answers_401_for_a_person_token(keys: AssistKeys) -> None:
    h = build_harness(FakeControlPlane())
    try:
        bearer = _token(keys)
        response = await h.client.get(TASKS, headers={"Authorization": f"Bearer {bearer}"})
        assert response.status_code == 401
        assert h.control_plane.proxied == []
    finally:
        await h.client.aclose()


async def test_a_session_still_reads_its_own_tasks(harness: Harness) -> None:
    await harness.login()
    response = await harness.client.get(TASKS)
    assert response.status_code == 201
    assert _assertion(harness)["ty_channel"] == "shell"


@pytest.mark.parametrize(
    ("claim", "stored", "groups", "level"),
    [
        # The exchanging client maps no groups: those of the last console sign-in count.
        (None, {"Einkauf", "papaia-studio-q3"}, {"Einkauf", "papaia-studio-q3"}, 3),
        # A path also gives the name the console's sign-in has; the token is fresher.
        (["/Vertrieb/Einkauf"], {"IT"}, {"/Vertrieb/Einkauf", "Einkauf"}, None),
        (["/papaia-studio-q2"], set(), {"/papaia-studio-q2", "papaia-studio-q2"}, 2),
        (["Einkauf"], {"IT"}, {"Einkauf"}, None),
        (None, set(), set(), None),
    ],
)
async def test_groups_mean_the_same_as_in_the_console(  # noqa: PLR0913, PLR0917 - one table row
    harness: Harness,
    keys: AssistKeys,
    claim: list[str] | None,
    stored: set[str],
    groups: set[str],
    level: int | None,
) -> None:
    asked: list[str] = []

    async def known(tenant: str, sub: str) -> set[str]:
        asked.append(f"{tenant}/{sub}")
        return stored

    claims = ClaimMapping(person_id="person_id", qualification="group:^papaia-studio-q([0-4])$")
    harness.gateway.task_source = TaskSourceSurface(
        _auth(keys, claims=claims), rate_per_minute=30, known_groups=known
    )
    bearer = _token(keys, groups=claim)
    response = await harness.client.get(TASKS, headers={"Authorization": f"Bearer {bearer}"})
    assert response.status_code == 201, response.text
    sent = _assertion(harness)
    assert set(sent["ty_groups"]) == groups
    assert [q["level"] for q in sent["ty_qual"]] == ([] if level is None else [level])
    assert asked == (["default/u-anna"] if claim is None else [])


async def test_calls_per_person_are_limited(keys: AssistKeys) -> None:
    h = build_harness(FakeControlPlane())
    h.gateway.task_source = TaskSourceSurface(_auth(keys), rate_per_minute=2)
    try:
        headers = {"Authorization": f"Bearer {_token(keys)}"}
        codes = [(await h.client.get(SUMMARY, headers=headers)).status_code for _ in range(3)]
        assert codes == [201, 201, 429]
        other = {"Authorization": f"Bearer {_token(keys, 'u-ben')}"}
        assert (await h.client.get(SUMMARY, headers=other)).status_code == 201
    finally:
        await h.client.aclose()


async def _refused(auth: TaskSourceAuth, bearer: str) -> tuple[str, int]:
    with pytest.raises(TaskSourceError) as caught:
        await auth.authenticate(bearer)
    return caught.value.code, caught.value.status


async def test_a_valid_token_names_the_person_and_the_caller(keys: AssistKeys) -> None:
    caller = await _auth(keys).authenticate(_token(keys, azp="flow-console", person_id="p-17"))
    assert caller.identity.sub == "u-anna"
    assert caller.identity.person_id == "p-17"
    assert caller.identity.attributes["department"] == "north"
    assert caller.caller == "flow-console"


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"aud": "papaia-studio-assist"}, ("audience", 401)),
        ({"aud": [AUDIENCE, "flow"]}, ("audience", 401)),
        ({"iss": "https://evil.example.com/realms/acme"}, ("issuer", 401)),
        ({"azp": "assist-gate"}, ("caller", 403)),
        ({"azp": None}, ("caller", 403)),
        ({"client_id": "papaia-me"}, ("service_token", 403)),
        ({"exp": int(time.time()) - 60}, ("expired", 401)),
        ({"exp_in": 3600}, ("lifetime", 401)),
    ],
)
async def test_tokens_outside_the_contract_are_refused(
    keys: AssistKeys, overrides: dict[str, Any], expected: tuple[str, int]
) -> None:
    assert await _refused(_auth(keys), _token(keys, **overrides)) == expected


async def test_tokens_of_another_key_or_shape_are_refused(keys: AssistKeys) -> None:
    auth = _auth(keys)
    foreign = AssistKeys().token("u-anna", aud=AUDIENCE, azp="papaia-me")
    assert await _refused(auth, foreign) == ("signature", 401)
    symmetric = jwt.encode(
        {"iss": ISSUER, "sub": "u-anna", "aud": AUDIENCE, "azp": "papaia-me"},
        "shared-secret-of-a-forged-token-0123456789",
        algorithm="HS256",
    )
    assert await _refused(auth, symmetric) == ("invalid", 401)
    assert await _refused(auth, "not-a-token") == ("invalid", 401)


async def test_unreachable_keys_answer_503(keys: AssistKeys) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    try:
        auth = _auth(keys, keys=JwksSource(http, url="https://idp.example.com/certs"))
        assert await _refused(auth, _token(keys)) == ("keys_unavailable", 503)
    finally:
        await http.aclose()
