"""Flow and Data from the platform catalog (ADR-0091).

The operator installs modules, Studio finds them: no address is typed in, a
stopped or missing neighbour is a quiet state, and explicit settings keep the
last word.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import httpx
import pytest
from gateway_testkit import FakeControlPlane, build_harness
from papaia_kit.catalog import Catalog, Entry, State, Surface, default_lifetime
from test_components import _env
from test_runtime import CONSOLE_MANIFEST, CONSOLE_ROUTES

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.bootstrap import build_gateway, suite_links
from papaia_studio_gateway.config import Settings, load_settings
from papaia_studio_gateway.suite_links import SuiteLinks, SuiteTransport

FLOW_API = "http://flow-module-relay:8080"
FLOW_UI = "https://flow.example.com"
DATA_API = "http://data:8080"
LIST_TASKS = {
    "name": "list_tasks",
    "via": "rest",
    "method": "GET",
    "path": "/api/v1/me/tasks",
    "effect": "read",
}
FLOW_SETTINGS = {
    "PAPAIA_STUDIO_FLOW_TASKS_ENABLED": "true",
    "PAPAIA_STUDIO_FLOW_URL": "http://typed-flow:8000",
    "PAPAIA_STUDIO_FLOW_CONSOLE_URL": "https://typed-flow.example.com/",
    "PAPAIA_STUDIO_FLOW_TOKEN_ENDPOINT": "https://idp.example.com/typed-token",
    "PAPAIA_STUDIO_FLOW_CLIENT_ID": "typed-client",
    "PAPAIA_STUDIO_FLOW_CLIENT_SECRET_REF": "env:PAPAIA_STUDIO_SECRET_FLOW",
}
DATA_SETTINGS = {
    "PAPAIA_STUDIO_DATA_URL": "http://typed-data:8000",
    "PAPAIA_STUDIO_DATA_TOKEN_ENDPOINT": "https://idp.example.com/typed-token",
    "PAPAIA_STUDIO_DATA_CLIENT_ID": "typed-client",
    "PAPAIA_STUDIO_DATA_CLIENT_SECRET_REF": "env:PAPAIA_STUDIO_SECRET_DATA",
}


def _entry(entry_id: str, provider: str, state: State | None = State.RUNNING, **data: Any) -> Entry:
    return Entry(entry_id, "rest", provider, "1.0.0", state, "sha256:" + "0" * 64, data)


def _flow(state: State = State.RUNNING, provider: str = "papaia-flow") -> list[Entry]:
    return [
        # Same audience, no task routes: never taken for the task source.
        _entry("flow.events", provider, state, audience="flow", address="http://other:1"),
        _entry(
            "flow.runs", provider, state, audience="flow", address=FLOW_API, operations=[LIST_TASKS]
        ),
        _entry("flow.console", provider, state),
    ]


def _data(state: State = State.RUNNING) -> list[Entry]:
    return [_entry("data.metrics", "papaia-data", state, audience="papaia-data", address=DATA_API)]


def _surface(url: str = FLOW_UI + "/", targets: dict[str, Any] | None = None) -> Surface:
    title = {"de": "Flow", "en": "Flow"}
    data = {"targets": targets or {}}
    return Surface(
        "flow", "flow.console", State.RUNNING, title, "flow", 30, url, (), "same_tab", data
    )


def _catalog(*entries: Entry, surfaces: tuple[Surface, ...] = ()) -> Catalog:
    return Catalog("", "", {e.id: e for e in entries}, surfaces, {}, default_lifetime(None))


def _settings(**overrides: str) -> Settings:
    base = {
        "PAPAIA_STUDIO_MODE": "suite",
        "PAPAIA_STUDIO_OIDC_ISSUER": "https://sso.example.com/realms/papaia",
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio-gateway",
        "PAPAIA_STUDIO_OIDC_CLIENT_SECRET": "s",
    }
    return load_settings(_env(**(base | overrides)))


def _links(catalog: Catalog | None, **overrides: str) -> SuiteLinks:
    return SuiteLinks(_settings(**overrides), lambda: catalog)


def test_a_running_flow_is_used_as_the_catalog_lists_it() -> None:
    links = _links(_catalog(*_flow(), surfaces=(_surface(),)))
    assert links.flow_state() == "ready"
    flow = links.flow()
    assert flow is not None
    assert (flow.api_url, flow.console_url) == (FLOW_API, FLOW_UI)
    exchange = flow.exchange
    assert str(exchange.token_endpoint) == (
        "https://sso.example.com/realms/papaia/protocol/openid-connect/token"
    )
    assert exchange.client_id == "papaia-studio-gateway"
    assert exchange.client_secret_ref == "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET"
    assert exchange.audience == "flow"
    assert links.flow_starts()


def test_a_running_data_is_used_as_the_catalog_lists_it() -> None:
    data = _links(_catalog(*_data()), PAPAIA_STUDIO_DATA_EXPORT_CLASS_MAX="confidential").data()
    assert data is not None
    assert data.data_url == DATA_API
    assert data.exchange.audience == "papaia-data"
    assert data.export_class_max is DataClass.CONFIDENTIAL


@pytest.mark.parametrize("surface", [(), (_surface("http://flow.example.com/"),)])
def test_flow_without_a_public_https_address_has_no_console(surface: tuple[Surface, ...]) -> None:
    flow = _links(_catalog(*_flow(), surfaces=surface)).flow()
    assert flow is not None
    assert flow.console_url == ""


@pytest.mark.parametrize(
    ("catalog", "state"),
    [
        (None, "absent"),
        (_catalog(), "absent"),
        (_catalog(*_flow(State.STOPPED), *_data(State.STOPPED)), "stopped"),
        # Another add-on that names the audience never gets a person's token.
        (_catalog(*_flow(provider="papaia-notes")), "absent"),
    ],
)
def test_an_absent_or_stopped_neighbour_is_a_quiet_state(
    catalog: Catalog | None, state: str
) -> None:
    links = _links(catalog)
    assert links.flow_state() == state
    assert links.flow() is None
    assert links.data() is None
    assert not links.flow_starts()


def test_the_delegation_page_comes_from_the_catalog_only() -> None:
    page = {"delegation": {"pattern": "/delegation"}}
    links = _links(_catalog(*_flow(), surfaces=(_surface(targets=page),)))
    assert links.delegation_page() == f"{FLOW_UI}/delegation"
    for surfaces in ((), (_surface(),), (_surface("http://flow.example.com/", page),)):
        assert _links(_catalog(*_flow(), surfaces=surfaces)).delegation_page() is None
    stopped = _catalog(*_flow(State.STOPPED), surfaces=(_surface(targets=page),))
    assert _links(stopped).delegation_page() is None
    assert _links(None).delegation_page() is None


def _with(entry: Entry, **data: Any) -> Entry:
    return dataclasses.replace(entry, data={**entry.data, **data})


@pytest.mark.parametrize(
    ("callers", "ready"),
    [
        (["papaia-me"], False),
        (["papaia-me", "papaia-studio-gateway"], True),
        # Nobody knows: an older core, or a list the catalog cut at its limit.
        (None, True),
        ([], True),
        ([f"client-{n}" for n in range(100)], True),
    ],
)
async def test_a_module_that_does_not_know_studio_is_not_connected(
    callers: list[str] | None, *, ready: bool
) -> None:
    given = {} if callers is None else {"azp": callers}
    flow, data = _with(_flow()[1], **given), _with(_data()[0], **given)
    links = _links(_catalog(flow, data))
    assert links.flow_state() == ("ready" if ready else "absent")
    assert (links.flow() is not None, links.data() is not None) == (ready, ready)
    assert links.flow_starts() is ready
    assert (links.admits(flow), links.admits(data)) == (ready, ready)
    async with _answering({"flow-module-relay": 200, "data": 200}) as client:
        links.client = client
        states = await links.states()
    expected = "reachable" if ready else "refused"
    assert states == {"flow": expected, "data": expected}


async def test_kritis_sends_no_token_to_a_plain_address() -> None:
    kritis = {"PAPAIA_STUDIO_SECURITY_PROFILE": "kritis"}
    flow, data = _with(_flow()[1], address="https://papaia-flow-api:8080"), _data()[0]
    links = _links(_catalog(flow, data), **kritis)
    assert links.strict
    assert links.flow_state() == "ready" and links.flow() is not None
    assert links.data() is None
    assert links.admits(flow) and not links.admits(data)
    async with _answering({"papaia-flow-api": 200, "data": 200}) as client:
        links.client = client
        assert await links.states() == {"flow": "reachable", "data": "insecure"}
    plain = _links(_catalog(*_flow()), **kritis)
    assert (plain.flow_state(), plain.flow()) == ("absent", None)
    # The profile standard takes the addresses as listed.
    assert _links(_catalog(*_flow(), data)).data() is not None


def test_modules_take_effect_without_a_restart() -> None:
    now: list[Catalog | None] = [None]
    links = SuiteLinks(_settings(), lambda: now[0])
    seen = [links.flow_state()]
    for catalog in (_catalog(*_flow()), _catalog(*_flow(State.STOPPED)), _catalog()):
        now[0] = catalog
        seen.append(links.flow_state())
    assert seen == ["absent", "ready", "stopped", "absent"]


@pytest.mark.parametrize("catalog", [None, _catalog(), _catalog(*_flow(), *_data())])
@pytest.mark.parametrize("mode", ["suite", "standalone"])
def test_explicit_settings_win(catalog: Catalog | None, mode: str) -> None:
    links = _links(catalog, PAPAIA_STUDIO_MODE=mode, **FLOW_SETTINGS, **DATA_SETTINGS)
    flow, data, exchange = links.flow(), links.data(), links.task_exchange()
    assert flow is not None and data is not None and exchange is not None
    assert links.flow_state() == "ready"
    assert flow.api_url == "http://typed-flow:8000"
    assert flow.console_url == "https://typed-flow.example.com"
    assert flow.exchange.client_id == exchange.client_id == "typed-client"
    assert data.data_url == "http://typed-data:8000"
    assert data.exchange.client_id == "typed-client"


def test_an_explicit_off_wins_over_the_catalog() -> None:
    catalog = _catalog(*_flow(), *_data())
    tasks_off = _links(catalog, PAPAIA_STUDIO_FLOW_TASKS_ENABLED="false")
    assert (tasks_off.flow_state(), tasks_off.flow()) == ("absent", None)
    assert tasks_off.task_exchange() is None
    egress_off = _links(catalog, PAPAIA_STUDIO_EGRESS_ENABLED="false")
    assert (egress_off.flow_state(), egress_off.flow()) == ("absent", None)
    # The exit is closed; the person's own task list and Data are no exit.
    assert egress_off.task_exchange() is not None
    assert egress_off.data() is not None
    # Settings for the task list alone never open an exit that was closed on purpose.
    typed = _links(catalog, PAPAIA_STUDIO_EGRESS_ENABLED="false", **FLOW_SETTINGS)
    assert typed.flow() is not None
    assert not typed.flow_starts()


@pytest.mark.parametrize(
    "overrides", [{"PAPAIA_STUDIO_MODE": "standalone"}, {"PAPAIA_STUDIO_OIDC_CLIENT_SECRET": ""}]
)
def test_nothing_is_derived_outside_the_stack_or_without_a_client_secret(
    overrides: dict[str, str],
) -> None:
    links = _links(_catalog(*_flow(), *_data()), **overrides)
    assert links.flow_state() == "absent"
    assert links.flow() is None and links.data() is None and links.task_exchange() is None


def test_the_gateway_reads_the_catalog_file_and_survives_a_broken_one(tmp_path: Any) -> None:
    path = tmp_path / "services.json"
    settings = _settings(PAPAIA_STUDIO_PLATFORM_CATALOG=str(path))
    assert suite_links(settings).flow_state() == "absent"
    path.write_text("{broken", encoding="utf-8")
    assert suite_links(settings).flow_state() == "absent"
    assert suite_links(settings).data() is None


def _answering(status: dict[str, int]) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/healthz"
        assert "authorization" not in request.headers
        code = status.get(request.url.host)
        if code is None:
            raise httpx.ConnectError("no such host")
        return httpx.Response(code)

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


@pytest.mark.parametrize(
    ("entries", "overrides", "answers", "expected"),
    [
        ([], {}, {}, ("absent", "absent")),
        (
            [*_flow(State.STOPPED), *_data(State.STOPPED)],
            {},
            {},
            ("stopped", "stopped"),
        ),
        (
            [*_flow(), *_data()],
            {},
            {"flow-module-relay": 200, "data": 200},
            ("reachable", "reachable"),
        ),
        # The relay of Flow 0.1 has no health check; it is there all the same.
        (_flow(), {}, {"flow-module-relay": 404}, ("reachable", "absent")),
        ([*_flow(), *_data()], {}, {"flow-module-relay": 503}, ("refused", "unreachable")),
        (_flow(), {"PAPAIA_STUDIO_FLOW_TASKS_ENABLED": "false"}, {}, ("off", "absent")),
    ],
)
async def test_the_state_of_each_link_for_the_operator(
    entries: list[Entry],
    overrides: dict[str, str],
    answers: dict[str, int],
    expected: tuple[str, str],
) -> None:
    links = _links(_catalog(*entries), **overrides)
    async with _answering(answers) as client:
        links.client = client
        states = await links.states()
    assert (states["flow"], states["data"]) == expected


async def test_an_exchange_the_identity_provider_refused_shows_as_refused() -> None:
    links = _links(_catalog(*_flow()))
    links.exchanged("flow", False)
    async with _answering({"flow-module-relay": 200}) as client:
        links.client = client
        assert (await links.states())["flow"] == "refused"


async def test_the_state_route_names_states_only_and_exists_in_the_stack_alone() -> None:
    h = build_harness(FakeControlPlane())
    try:
        assert (await h.client.get("/suitez")).status_code == 404
        h.gateway.links = _links(_catalog(*_flow(State.STOPPED)))
        assert (await h.client.get("/suitez")).status_code == 404
        object.__setattr__(h.gateway.config, "suite", True)
        # Through the public host, or any proxy: nothing.
        assert (await h.client.get("/suitez")).status_code == 404
        inside = "http://papaia-studio-gateway:8080/suitez"
        passed_on = await h.client.get(inside, headers={"X-Forwarded-For": "203.0.113.7"})
        assert passed_on.status_code == 404
        response = await h.client.get(inside)
        assert response.json() == {"flow": "stopped", "data": "absent", "task_source": "off"}
        assert response.headers["cache-control"] == "no-store"
    finally:
        await h.client.aclose()


async def test_the_platform_ca_vouches_for_flow_and_data_only() -> None:
    entry = _flow()[1]
    data = {**entry.data, "address": "https://papaia-flow-api:8080"}
    entry = dataclasses.replace(entry, data=data)
    links = _links(_catalog(entry))

    def via(name: str) -> httpx.MockTransport:
        return httpx.MockTransport(lambda _request: httpx.Response(200, text=name))

    transport = SuiteTransport(links, "unused.crt", via("usual"), via("platform"))
    async with httpx.AsyncClient(transport=transport) as client:
        seen = {
            url: (await client.get(url)).text
            for url in (
                "https://papaia-flow-api:8080/api/v1/me/tasks",
                "http://papaia-flow-api:8080/",
                "https://papaia-flow-api:9443/",
                "https://hooks.example.com/",
            )
        }
    assert list(seen.values()) == ["platform", "usual", "usual", "usual"]


async def test_the_gateway_starts_in_the_stack_without_any_neighbour(tmp_path: Any) -> None:
    settings = _settings(
        PAPAIA_STUDIO_PLATFORM_CATALOG=str(tmp_path / "services.json"),
        PAPAIA_STUDIO_CONSOLE_MANIFEST=str(CONSOLE_MANIFEST),
        PAPAIA_STUDIO_CONSOLE_ROUTES=str(CONSOLE_ROUTES),
    )
    gateway = await build_gateway(settings)
    try:
        assert gateway.links is not None
        assert gateway.links.flow_state() == "absent"
        assert await gateway.links.states() == {"flow": "absent", "data": "absent"}
    finally:
        for close in gateway.closers:
            await close()
