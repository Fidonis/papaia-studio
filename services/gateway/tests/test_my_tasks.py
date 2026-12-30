"""'Meine Aufgaben' in Studio: one list and one count from the kit collector (STU-22, PLT-81).

The gateway merges Studio's own tasks (the control plane, for the signed-in
person) with Flow's and Data's (where the platform catalog lists them, with
the person's token exchanged for exactly that audience) through
``pk_tasks.collect()``. The count is the collector's, so it is the same number
Flow's console and the personal area show. A source that does not answer is
named in the kit's hint line, never replaced by an older answer.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Mapping
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import Harness, build_harness, default_identity
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of
from papaia_kit import tasks as pk_tasks
from papaia_kit.catalog import Catalog, Entry, State, Surface, default_lifetime
from papaia_kit.errors import ErrorClass
from papaia_kit.exchange import ExchangedToken, ExchangeError

from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.crypto import token_digest
from papaia_studio_gateway.flow_steps import FlowTasksConfig
from papaia_studio_gateway.my_tasks import HostCheck, MyTasks, SessionExchanger, shown_item
from papaia_studio_gateway.sessions import KioskInfo

TOKEN_ENDPOINT = "https://idp.example.com/token"
FLOW_API = "http://flow-api:8000"
DATA_API = "http://papaia-data:8080"
NOTES_API = "http://notes:9000"
FLOW_UI = "https://flow.corp.example"
URL = "/gw/v1/me/tasks"
HINT_FLOW = "Flow ist gerade nicht erreichbar. Aufgaben aus Flow sind gerade nicht abrufbar."


def _item(source: str, number: int, **extra: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "format": "papaia.task-item/1",
        "id": f"{source}:task:{number}",
        "source": source,
        "kind": "run_approval" if source == "flow" else "review",
        "title": {"de": f"Freigabe {number}", "en": f"Approval {number}"},
        "subject": f"Ablauf {number}",
        "folder": "Einkauf",
        "href": f"/tasks/approvals/{number}" if source == "flow" else f"/reviews/rv-{number}",
        "created_at": "2026-11-20T09:00:00+00:00",
        "due_at": f"2026-12-0{number}T09:00:00+00:00",
        "risk_level": None,
        "ref": {"task": str(number)},
        "decide": {"where": source, "max_age_s": 300, "one_click": False},
    }
    item.update(extra)
    return item


# Anna has three Flow tasks (one served by a Studio app) and one Studio review;
# Ben and Carla have none.
FLOW_TASKS: dict[str, list[dict[str, Any]]] = {
    "u-anna": [
        _item("flow", 1),
        _item(
            "flow",
            2,
            kind="studio_app",
            open_in={"module": "studio", "target": "task", "id": "flow:task:2"},
            app_ref="kpi-form",
        ),
        _item("flow", 3, due_at=None),
    ],
}
STUDIO_TASKS: dict[str, list[dict[str, Any]]] = {"u-anna": [_item("studio", 4)]}


def _list(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"format": "papaia.task-item/1", "tasks": items}


def _summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"open": len(items), "overdue": 0, "revision": f"r{len(items)}"}


def _notes() -> Entry:
    """An add-on of a third party that declares the task routes."""
    return Entry(
        "notes.tasks",
        "rest",
        "notes",
        "1.0.0",
        State.RUNNING,
        "sha256:" + "5" * 64,
        {
            "audience": "papaia-notes",
            "address": NOTES_API,
            "title": {"de": "Notizen", "en": "Notes"},
            "operations": [
                {
                    "name": "list_tasks",
                    "via": "rest",
                    "method": "GET",
                    "path": "/api/v1/me/tasks",
                    "effect": "read",
                }
            ],
        },
    )


def _catalog(*, flow: State | None = State.RUNNING, flow_ui: bool = True) -> Catalog:
    entries: dict[str, Entry] = {
        "data-api": Entry(
            "data-api",
            "rest",
            "papaia-data",
            "1.0.0",
            State.RUNNING,
            "sha256:" + "1" * 64,
            {"audience": "papaia-data", "address": DATA_API},
        ),
    }
    surfaces: list[Surface] = []
    if flow is not None:
        entries["flow-api"] = Entry(
            "flow-api",
            "rest",
            "papaia-flow",
            "1.0.0",
            flow,
            "sha256:" + "0" * 64,
            {"audience": "flow", "address": FLOW_API},
        )
        if flow_ui:
            entries["flow-ui"] = Entry(
                "flow-ui", "ui", "papaia-flow", "1.0.0", flow, "sha256:" + "2" * 64, {}
            )
            surfaces.append(
                Surface(
                    "flow",
                    "flow-ui",
                    flow,
                    {"de": "Flow", "en": "Flow"},
                    "flow",
                    10,
                    FLOW_UI + "/",
                    (),
                    "same_tab",
                    {},
                )
            )
    return Catalog(
        "sha256:" + "3" * 64,
        "2026-11-21T09:00:00Z",
        entries,
        tuple(surfaces),
        {},
        default_lifetime(None),
    )


def _flow_config() -> FlowTasksConfig:
    return FlowTasksConfig(
        api_url=FLOW_API,
        console_url=FLOW_UI,
        exchange=TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_FLOW",
                "audience": "flow",
            }
        ),
    )


async def _harness(
    control_plane: Any, sub: str = "u-anna", *, catalog: Catalog | None = None, flow: bool = True
) -> Harness:
    control_plane.my_tasks = STUDIO_TASKS
    harness = build_harness(
        control_plane,
        flow=_flow_config() if flow else None,
        platform_catalog=catalog if catalog is not None else _catalog(),
    )
    harness.gateway.rpc._secrets = type(harness.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_FLOW": "s"}
    )
    await harness.login(default_identity(sub=sub))
    return harness


class Module:
    """Flow or Data: the two task routes, answering per person from the exchanged token."""

    def __init__(self, tasks: Mapping[str, list[dict[str, Any]]], audience: str) -> None:
        self.tasks = tasks
        self.audience = audience
        self.down = False
        self.bearers: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            return httpx.Response(503)
        claims = claims_of(request.headers["authorization"].removeprefix("Bearer "))
        self.bearers.append(claims)
        if claims["aud"] != self.audience:
            return httpx.Response(401)
        items = list(self.tasks.get(claims["sub"], []))
        if request.url.path.endswith("/summary"):
            return httpx.Response(200, json=_summary(items))
        return httpx.Response(200, json=_list(items))


def _mock(router: respx.MockRouter, flow: Module, data: Module, issuer: IssuerDouble) -> None:
    router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
    router.get(url__regex=rf"^{FLOW_API}/api/v1/me/tasks(/summary)?$").mock(side_effect=flow)
    router.get(url__regex=rf"^{DATA_API}/api/v1/me/tasks(/summary)?$").mock(side_effect=data)


async def _open(harness: Harness, flow: Module, data: Module | None = None) -> httpx.Response:
    with respx.mock(assert_all_called=False) as router:
        _mock(router, flow, data or Module({}, "papaia-data"), IssuerDouble())
        return await harness.client.get(URL)


async def test_anna_sees_her_flow_tasks_and_ben_and_carla_see_none(control_plane: Any) -> None:
    flow = Module(FLOW_TASKS, "flow")
    anna = await _harness(control_plane, "u-anna")
    response = await _open(anna, flow)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert [t["id"] for t in body["tasks"]] == [
        "flow:task:1",
        "flow:task:2",
        "studio:task:4",
        "flow:task:3",
    ]
    first = body["tasks"][0]
    assert first["title"] == {"de": "Freigabe 1", "en": "Approval 1"}
    assert first["subject"] == "Ablauf 1"
    assert first["due_at"] == "2026-12-01T09:00:00+00:00"
    assert first["source"] == "flow" and first["source_label"] == "Flow"
    assert "ref" not in first and "decide" not in first
    assert body["count"] == 4 and body["overdue"] == 0
    assert body["unavailable"] == [] and body["hints"] == {"de": [], "en": []}

    for person in ("u-ben", "u-carla"):
        other = await _harness(control_plane, person)
        answer = (await _open(other, flow)).json()
        assert answer["tasks"] == [], person
        assert answer["count"] == 0, person


async def test_the_count_is_the_one_flow_shows(control_plane: Any) -> None:
    """Flow's console collects with Flow as its own source and Studio remote:
    the same items in the same order and the same count."""
    flow = Module(FLOW_TASKS, "flow")
    harness = await _harness(control_plane, "u-anna")
    studio_answer = (await _open(harness, flow)).json()

    class StudioRoutes:
        def get(self, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, bytes]:
            items = STUDIO_TASKS["u-anna"]
            body = _summary(items) if url.endswith("/summary") else _list(items)
            return 200, json.dumps(body).encode()

    class Issuer:
        def exchange(
            self, subject_token: str, audience: str, *, correlation_id: str | None = None
        ) -> ExchangedToken:
            assert audience == "papaia-studio"
            return ExchangedToken(
                access_token="studio-token",
                audience=audience,
                sub="u-anna",
                expires_at=0.0,
                correlation_id=correlation_id or "c",
            )

    studio_entry = Entry(
        "studio",
        "rest",
        "papaia-studio",
        "1.0.0",
        State.RUNNING,
        "sha256:" + "4" * 64,
        {"audience": "papaia-studio", "address": "http://studio-gateway:8080"},
    )
    in_flow = pk_tasks.collect(
        "anna-token",
        catalog=Catalog("", "", {"studio": studio_entry}, (), {}, default_lifetime(None)),
        exchange=Issuer(),
        http=StudioRoutes(),
        local=pk_tasks.LocalSource(
            "flow",
            tasks=lambda: _list(FLOW_TASKS["u-anna"]),
            summary=lambda: _summary(FLOW_TASKS["u-anna"]),
        ),
        sources=tuple(s for s in pk_tasks.SOURCES if s.name != "data"),
    )
    assert studio_answer["count"] == in_flow.count == 4
    assert [t["id"] for t in studio_answer["tasks"]] == [t["id"] for t in in_flow.tasks]


async def test_links_open_where_the_task_is_done(control_plane: Any) -> None:
    flow = Module(FLOW_TASKS, "flow")
    body = (await _open(await _harness(control_plane), flow)).json()
    links = {t["id"]: t["link"] for t in body["tasks"]}
    # Decided in Flow: its own interface from the catalog, https only.
    assert links["flow:task:1"] == {"kind": "module", "url": f"{FLOW_UI}/tasks/approvals/1"}
    # Served by a Studio app: the console's task page (S-18).
    assert links["flow:task:2"] == {"kind": "studio", "path": "/tasks/2"}
    assert links["studio:task:4"] == {"kind": "studio", "path": "/reviews/rv-4"}

    # Without an interface address in the catalog the item names its module
    # instead of a link to an address that does not exist (STU-22-A3).
    bare = await _harness(control_plane, catalog=_catalog(flow_ui=False))
    body = (await _open(bare, flow)).json()
    links = {t["id"]: t["link"] for t in body["tasks"]}
    assert links["flow:task:1"] is None
    assert links["flow:task:2"] == {"kind": "studio", "path": "/tasks/2"}


@pytest.mark.parametrize("stopped", [True, False])
async def test_flow_down_keeps_studio_and_says_so(control_plane: Any, *, stopped: bool) -> None:
    flow = Module(FLOW_TASKS, "flow")
    flow.down = not stopped
    catalog = _catalog(flow=State.STOPPED if stopped else State.RUNNING)
    body = (await _open(await _harness(control_plane, catalog=catalog), flow)).json()
    assert [t["id"] for t in body["tasks"]] == ["studio:task:4"]
    assert body["count"] == 1
    assert body["unavailable"] == ["flow"]
    assert body["hints"]["de"] == [HINT_FLOW]
    assert body["hints"]["en"] == [
        "Flow is not reachable right now. Tasks from Flow cannot be retrieved right now."
    ]
    if stopped:
        assert flow.bearers == []


async def test_without_flow_there_is_no_hint(control_plane: Any) -> None:
    flow = Module(FLOW_TASKS, "flow")
    for harness in (
        await _harness(control_plane, catalog=_catalog(flow=None)),
        await _harness(control_plane, flow=False),
    ):
        response = await _open(harness, flow)
        assert response.status_code == 200
        body = response.json()
        assert [t["id"] for t in body["tasks"]] == ["studio:task:4"]
        assert body["unavailable"] == [] and body["hints"] == {"de": [], "en": []}
    assert flow.bearers == []


async def test_a_module_without_a_confirmed_pairing_is_left_out_quietly(control_plane: Any) -> None:
    """Nobody who reads the list can confirm a pairing: no hint, unlike an outage."""
    harness = await _harness(control_plane)
    flow = Module(FLOW_TASKS, "flow")
    for status, unavailable in ((403, []), (503, ["flow"])):
        with respx.mock(assert_all_called=False) as router:
            issuer = IssuerDouble()

            def token(
                request: httpx.Request, status: int = status, issuer: IssuerDouble = issuer
            ) -> httpx.Response:
                if b"audience=flow" in request.content:
                    return httpx.Response(status, json={"error": "access_denied"})
                return issuer(request)

            _mock(router, flow, Module({}, "papaia-data"), issuer)
            router.post(TOKEN_ENDPOINT).mock(side_effect=token)
            body = (await harness.client.get(URL)).json()
        assert [t["id"] for t in body["tasks"]] == ["studio:task:4"]
        assert body["unavailable"] == unavailable
        assert len(body["hints"]["de"]) == len(unavailable)
    assert flow.bearers == []


async def test_only_admitted_modules_are_asked_and_kritis_needs_tls(control_plane: Any) -> None:
    harness = await _harness(control_plane)
    flow = Module(FLOW_TASKS, "flow")
    mine = harness.gateway.my_tasks
    assert mine is not None
    mine._admits = lambda entry: entry.provider != "papaia-flow"  # noqa: SLF001
    body = (await _open(harness, flow)).json()
    assert (body["count"], body["unavailable"]) == (1, [])
    mine._admits = lambda _entry: True  # noqa: SLF001
    mine._require_https = True  # noqa: SLF001
    body = (await _open(harness, flow)).json()
    assert body["count"] == 1
    # Neither the token nor a request reached a plain address.
    assert flow.bearers == []


async def test_completion_shows_on_the_next_read(control_plane: Any) -> None:
    tasks = {"u-anna": list(FLOW_TASKS["u-anna"])}
    flow = Module(tasks, "flow")
    harness = await _harness(control_plane)
    assert (await _open(harness, flow)).json()["count"] == 4
    tasks["u-anna"] = tasks["u-anna"][1:]
    body = (await _open(harness, flow)).json()
    assert body["count"] == 3
    assert "flow:task:1" not in [t["id"] for t in body["tasks"]]


async def test_each_source_gets_its_own_exchanged_token(control_plane: Any) -> None:
    flow = Module(FLOW_TASKS, "flow")
    data = Module({}, "papaia-data")
    issuer = IssuerDouble()
    harness = await _harness(control_plane)
    with respx.mock(assert_all_called=False) as router:
        _mock(router, flow, data, issuer)
        assert (await harness.client.get(URL)).status_code == 200
    assert {f["audience"][0] for f in issuer.forms} == {"flow", "papaia-data"}
    assert all(f["subject_token"] == [harness.idp_token] for f in issuer.forms)
    assert {b["aud"] for b in flow.bearers} == {"flow"}
    assert {b["aud"] for b in data.bearers} == {"papaia-data"}
    # Studio's own list comes from the control plane for the session's person.
    own = [r for r in control_plane.proxied if r.url.path.startswith("/api/v1/me/tasks")]
    assert len(own) == 2
    assert all(claims_of(r.headers["x-papaia-studio-principal"])["sub"] == "u-anna" for r in own)


async def test_a_revoked_sign_in_asks_to_sign_in_again(control_plane: Any) -> None:
    flow = Module(FLOW_TASKS, "flow")
    issuer = IssuerDouble()
    issuer.revoked.add("u-anna")
    harness = await _harness(control_plane)
    with respx.mock(assert_all_called=False) as router:
        _mock(router, flow, Module({}, "papaia-data"), issuer)
        response = await harness.client.get(URL)
    assert response.status_code == 401
    assert flow.bearers == []


async def test_the_route_needs_the_persons_own_session(control_plane: Any) -> None:
    harness = build_harness(control_plane, platform_catalog=_catalog())
    assert (await harness.client.get(URL)).status_code == 401
    harness = await _harness(control_plane)
    cross = await harness.client.get(URL, headers={"Origin": "https://evil.example"})
    assert cross.status_code == 403
    # Nothing in the request chooses the person.
    assert (await harness.client.get(URL, params={"sub": "u-ben"})).status_code == 400


async def test_a_kiosk_session_has_no_task_list(control_plane: Any) -> None:
    harness = await _harness(control_plane)
    session = await harness.sessions.get(token_digest(harness.session_id))
    assert session is not None
    kiosk = dataclasses.replace(
        session,
        kind="kiosk",
        kiosk=KioskInfo("6f1c2b9e-1111-4c4c-8888-0123456789ab", "T", 60, 30, False, frozenset()),
    )
    await harness.sessions.create(kiosk)
    response = await harness.client.get(URL)
    # Refused before the route: the kiosk allowlist answers as without a session.
    assert response.status_code == 401


def test_the_exchanger_asks_only_for_task_sources() -> None:
    calls: list[str] = []

    async def exchange(audience: str) -> str:
        calls.append(audience)
        return "token-for-" + audience

    async def run() -> None:
        loop = asyncio.get_running_loop()
        exchanger = SessionExchanger(
            loop,
            exchange,
            subject_token="anna",
            sub="u-anna",
            audiences=["flow", "papaia-notes"],
            timeout=2.0,
        )

        def in_thread() -> None:
            token = exchanger.exchange("anna", "flow")
            assert token.headers()["Authorization"] == "Bearer token-for-flow"
            # Studio's own audience, and a built-in source this catalog does not have.
            for audience in ("papaia-studio", "papaia-data"):
                with pytest.raises(ExchangeError) as refused:
                    exchanger.exchange("anna", audience)
                assert refused.value.error_class is ErrorClass.FORBIDDEN_OR_NOT_FOUND
            with pytest.raises(ExchangeError) as foreign:
                exchanger.exchange("ben", "flow")
            assert foreign.value.error_class is ErrorClass.UNAUTHENTICATED

        await asyncio.to_thread(in_thread)

    asyncio.run(run())
    assert calls == ["flow"]
    assert "anna" not in repr(SessionExchanger)


def test_shown_items_never_link_outside_https() -> None:
    catalog = _catalog()
    plain = dataclasses.replace(catalog.surfaces[0], public_url="http://flow.corp.example/")
    unsafe = dataclasses.replace(catalog, surfaces=(plain,))
    assert shown_item(_item("flow", 1), unsafe)["link"] is None
    assert shown_item(_item("flow", 1), catalog)["link"] == {
        "kind": "module",
        "url": f"{FLOW_UI}/tasks/approvals/1",
    }
    manager = _item("studio", 5, open_in={"module": "manager", "target": "roles", "id": "r"})
    assert shown_item(manager, catalog)["link"] == {"kind": "manager"}
    odd = _item("flow", 6, open_in={"module": "studio", "target": "task", "id": "flow:task:x"})
    assert shown_item(odd, catalog)["link"] == {
        "kind": "module",
        "url": f"{FLOW_UI}/tasks/approvals/6",
    }


async def test_a_module_of_the_catalog_is_a_source_under_its_own_name(control_plane: Any) -> None:
    catalog = _catalog()
    catalog = dataclasses.replace(catalog, entries={**catalog.entries, "notes.tasks": _notes()})
    notes = Module({"u-anna": [_item("notes", 5, kind="note")]}, "papaia-notes")
    harness = await _harness(control_plane, catalog=catalog)
    issuer = IssuerDouble()
    with respx.mock(assert_all_called=False) as router:
        _mock(router, Module({}, "flow"), Module({}, "papaia-data"), issuer)
        router.get(url__regex=rf"^{NOTES_API}/api/v1/me/tasks(/summary)?$").mock(side_effect=notes)
        body = (await harness.client.get(URL)).json()
    item = next(t for t in body["tasks"] if t["source"] == "notes")
    assert item["source_label"] == "Notizen"
    assert item["source_labels"] == {"de": "Notizen", "en": "Notes"}
    assert item["link"] is None
    # One token per source, each with exactly one audience.
    audiences = [f["audience"] for f in issuer.forms]
    assert sorted(audiences) == [["flow"], ["papaia-data"], ["papaia-notes"]]


@pytest.mark.parametrize("resolves", [False, True])
async def test_data_without_a_network_path_is_left_out_quietly(
    control_plane: Any, *, resolves: bool
) -> None:
    harness = await _harness(control_plane)
    config = _flow_config()
    asked: list[str] = []

    def lookup(host: str) -> bool:
        asked.append(host)
        return resolves

    harness.gateway.my_tasks = MyTasks(
        harness.gateway.rpc._http,  # noqa: SLF001
        catalog=_catalog,
        exchange=lambda: config.exchange,
        resolves=lookup,
    )
    flow, data = Module(FLOW_TASKS, "flow"), Module({}, "papaia-data")
    flow.down = data.down = True
    body = (await _open(harness, flow, data)).json()
    # Flow always gets its hint; Data only once a path to it exists.
    assert body["unavailable"] == (["flow", "data"] if resolves else ["flow"])
    assert asked == ["papaia-data"]


def test_a_host_name_is_looked_up_once_a_minute() -> None:
    now = [0.0]
    asked: list[str] = []
    found = [False]

    def resolve(host: str) -> None:
        asked.append(host)
        if not found[0]:
            raise OSError("unknown host")

    check = HostCheck(resolve, clock=lambda: now[0])
    assert [check("data"), check("data")] == [False, False]
    found[0] = True
    now[0] = 59.0
    assert not check("data")
    now[0] = 60.0
    assert check("data")
    assert asked == ["data", "data"]


def test_a_deputy_opens_the_step_as_deputy() -> None:
    step = {"open_in": {"module": "studio", "target": "task", "id": "flow:task:7"}}
    own = _item("flow", 7, **step)
    deputy = _item("flow", 7, **step, ref={"task": "7", "on_behalf_of": "u-ben"})
    assert shown_item(own, _catalog())["link"] == {"kind": "studio", "path": "/tasks/7"}
    shown = shown_item(deputy, _catalog())
    assert shown["link"] == {"kind": "studio", "path": "/tasks/7?deputy=1"}
    assert "u-ben" not in str(shown)
