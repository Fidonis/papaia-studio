"""Registered chat clients (ADR-0099): own id, own switch, own ceiling, for running tokens too."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from gateway_testkit import PUBLIC_URL, TENANT, Harness, build_harness, default_identity
from test_builder_clients_switch import (
    BUILDER,
    OTHER,
    READS,
    SwitchControlPlane,
    api,
    change,
    connect,
    refresh,
)
from test_oauth import FORM, _confirm, _poll, _post, _start
from test_platform_builder import enable, exchange, introspect, keys, token
from test_runtime import _env

from papaia_studio_core.channels import RESERVED_BUILDER_CLIENTS, BuilderClients
from papaia_studio_core.messages import message
from papaia_studio_gateway.bootstrap import build_gateway
from papaia_studio_gateway.config import load_settings

__all__ = ["keys"]  # the fixture of the platform's signing keys

DESK = "desk-assistant"
SECOND = "second-tool"


def entry(client_id: str, ceiling: str = "internal", *, on: bool = True, name: str = "") -> Any:
    return {
        "client_id": client_id,
        "name": name or client_id.title(),
        "class_ceiling": ceiling,
        "enabled": on,
    }


@dataclass
class RegistryControlPlane(SwitchControlPlane):
    """Also serves the registered clients per tenant; tenants in ``lost`` cannot be read."""

    registry: dict[str, list[Any]] = field(default_factory=dict)
    lost: set[str] = field(default_factory=set)
    registry_calls: int = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if not path.endswith("/builder-clients") or not path.startswith("/internal/v1/tenants/"):
            return super().handler(request)
        self.registry_calls += 1
        tenant = path.split("/")[4]
        if self.fail or tenant in self.lost:
            return httpx.Response(503)
        return httpx.Response(
            200, json={"tenant": tenant, "clients": self.registry.get(tenant, [])}
        )


@pytest.fixture
def control_plane() -> RegistryControlPlane:
    return RegistryControlPlane(registry={TENANT: [entry(DESK), entry(SECOND)]})


@pytest.fixture
async def gate(control_plane: RegistryControlPlane, keys: Any) -> Any:  # noqa: F811
    harness = build_harness(control_plane)
    enable(harness, keys)
    assert harness.gateway.oauth is not None
    harness.gateway.oauth._registry = harness.gateway.state.builder_registry
    await harness.gateway.state.poll_once()
    yield harness
    await harness.client.aclose()
    for closer in harness.gateway.closers:
        await closer()


async def register(harness: Harness, *entries: Any, tenant: str = TENANT) -> None:
    """New registrations of ``tenant``, seen by the gateway's next poll."""
    plane: Any = harness.control_plane
    plane.registry = {**plane.registry, tenant: list(entries)}
    await change(harness)


async def start(harness: Harness, client: str) -> httpx.Response:
    answer = await _post(harness, "/gw/v1/oauth/device_authorization", {"client_id": client})
    assert isinstance(answer, httpx.Response)
    return answer


async def api_token(harness: Harness, tokens: Any) -> str:
    answer = await exchange(harness, tokens["access_token"])
    assert answer.status_code == 200, answer.text
    return str(answer.json()["access_token"])


def sent_ceiling(harness: Harness) -> str:
    """The ceiling the control plane was told with the last proxied request."""
    request: Any = harness.control_plane.proxied[-1]
    claims = jwt.decode(
        request.headers["x-papaia-studio-principal"], options={"verify_signature": False}
    )
    return str(claims["ty_class_ceiling"])


async def test_a_registered_client_signs_in_under_its_own_name(gate: Harness) -> None:
    await register(gate, entry(DESK, name="Desk <assistant>"))
    await gate.login()
    code = (await _start(gate, DESK))["user_code"]
    page = await gate.client.get("/gw/v1/oauth/device", params={"user_code": code})
    assert "Desk &lt;assistant&gt;" in page.text
    tokens = await connect(gate, DESK)
    assert (tokens["ty_channel"], tokens["ty_class_ceiling"]) == ("builder", "internal")
    found = (await introspect(gate, tokens["access_token"])).json()
    assert (found["client_id"], found["ty_builder_clients"]) == (DESK, "on")
    assert (await api(gate, await api_token(gate, tokens))).status_code == 201
    renewed = await refresh(gate, tokens["refresh_token"], DESK)
    assert renewed.status_code == 200
    await gate.login()
    listed = (await gate.client.get("/gw/v1/oauth/grants")).json()["items"]
    assert {(g["client_id"], g["client_name"]) for g in listed} == {(DESK, "Desk <assistant>")}


async def test_an_id_that_is_not_registered_is_refused_at_the_start(gate: Harness) -> None:
    for client in ("nobody", "Desk-Assistant", "papaia-studio-builder-mcp", "papaia-work"):
        answer = await start(gate, client)
        assert (answer.status_code, answer.json()["error"]) == (401, "invalid_client"), client
    # Not even when the registry names an id of the platform.
    await register(gate, *(entry(name) for name in RESERVED_BUILDER_CLIENTS))
    for client in ("papaia-studio-builder-mcp", "papaia-work"):
        assert (await start(gate, client)).json()["error"] == "invalid_client"


async def test_codes_and_tokens_belong_to_the_program_that_asked(gate: Harness) -> None:
    await gate.login()
    started = await _start(gate, DESK)
    await _confirm(gate, started["user_code"])
    for client, error in ((SECOND, "invalid_client"), (BUILDER, "invalid_grant")):
        assert (await _poll(gate, started["device_code"], client)).json()["error"] == error
    tokens = (await _poll(gate, started["device_code"], DESK)).json()
    for client, error in ((SECOND, "invalid_client"), (BUILDER, "invalid_grant")):
        assert (await refresh(gate, tokens["refresh_token"], client)).json()["error"] == error
    assert (await refresh(gate, tokens["refresh_token"], DESK)).status_code == 200


async def test_switched_off_one_program_stops_and_the_others_go_on(gate: Harness) -> None:
    desk, second = await connect(gate, DESK), await connect(gate, SECOND)
    issued, other = await api_token(gate, desk), await api_token(gate, second)
    before = len(gate.control_plane.proxied)

    await register(gate, entry(DESK, on=False), entry(SECOND))
    reason = message("builder_clients.client_off", "de")
    assert reason != message("builder_clients.off", "de")
    answer = await api(gate, issued)
    assert answer.status_code == 403
    assert answer.json()["code"] == "builder_clients_client_off"
    assert answer.json()["detail"] == reason
    assert len(gate.control_plane.proxied) == before
    for refused in (
        await exchange(gate, desk["access_token"]),
        await refresh(gate, desk["refresh_token"], DESK),
    ):
        assert (refused.status_code, refused.json()["error"]) == (400, "access_denied")
        assert refused.json()["error_description"] == reason
    # The builder server answers each function with the reason.
    found = (await introspect(gate, desk["access_token"])).json()
    assert (found["active"], found["ty_builder_clients"]) == (True, "client_off")
    events = gate.sink.events("builder_clients_refused")
    assert len(events) == 3
    assert {(e["client"], e["tenant"]) for e in events} == {(DESK, TENANT)}

    assert (await api(gate, other)).status_code == 201
    assert (await refresh(gate, second["refresh_token"], SECOND)).status_code == 200

    # Switched on again within its lifetime, the connection continues.
    await register(gate, entry(DESK), entry(SECOND))
    assert (await api(gate, issued)).status_code == 201
    assert (await refresh(gate, desk["refresh_token"], DESK)).status_code == 200


async def test_a_program_switched_off_is_refused_on_the_confirmation_page(gate: Harness) -> None:
    await register(gate, entry(DESK, on=False))
    await gate.login()
    started = await _start(gate, DESK)
    code = started["user_code"]
    page = await gate.client.get("/gw/v1/oauth/device", params={"user_code": code})
    posted = await gate.client.post(
        "/gw/v1/oauth/device",
        data={"csrf": gate.csrf, "user_code": code, "decision": "approve"},
        headers={**FORM, "Origin": PUBLIC_URL},
    )
    for answer in (page, posted):
        assert answer.status_code == 403
        assert message("builder_clients.client_off", "de") in answer.text
    # Confirmed first, switched off before the program fetched its token.
    await register(gate, entry(DESK))
    await _confirm(gate, code)
    await register(gate, entry(DESK, on=False))
    assert (await _poll(gate, started["device_code"], DESK)).json()["error"] == "access_denied"
    store: Any = gate.gateway.oauth.store if gate.gateway.oauth else None
    assert store.grants == {}


async def test_a_lowered_ceiling_binds_running_tokens(gate: Harness) -> None:
    tokens = await connect(gate, DESK)
    issued = await api_token(gate, tokens)
    await api(gate, issued)
    assert sent_ceiling(gate) == "internal"

    await register(gate, entry(DESK, "public"))
    await api(gate, issued)
    assert sent_ceiling(gate) == "public"
    found = (await introspect(gate, tokens["access_token"])).json()
    assert found["ty_class_ceiling"] == "public"
    exchanged = (await exchange(gate, tokens["access_token"])).json()
    assert exchanged["ty_class_ceiling"] == "public"
    renewed = (await refresh(gate, tokens["refresh_token"], DESK)).json()
    assert renewed["ty_class_ceiling"] == "public"


async def test_a_raised_ceiling_needs_a_new_sign_in(gate: Harness) -> None:
    await register(gate, entry(DESK, "public"))
    tokens = await connect(gate, DESK)
    assert tokens["ty_class_ceiling"] == "public"
    await register(gate, entry(DESK))
    found = (await introspect(gate, tokens["access_token"])).json()
    assert found["ty_class_ceiling"] == "public"
    await api(gate, await api_token(gate, tokens))
    assert sent_ceiling(gate) == "public"
    renewed = (await refresh(gate, tokens["refresh_token"], DESK)).json()
    assert renewed["ty_class_ceiling"] == "public"
    assert (await connect(gate, DESK))["ty_class_ceiling"] == "internal"


async def test_the_built_in_client_needs_no_registration_but_obeys_one(gate: Harness) -> None:
    await register(gate)
    tokens = await connect(gate)
    issued = await api_token(gate, tokens)
    assert (await api(gate, issued)).status_code == 201

    await register(gate, entry(BUILDER, "public", name="Chat"))
    await api(gate, issued)
    assert sent_ceiling(gate) == "public"

    await register(gate, entry(BUILDER, on=False))
    assert (await api(gate, issued)).json()["code"] == "builder_clients_client_off"
    refused = await refresh(gate, tokens["refresh_token"])
    assert refused.json()["error"] == "access_denied"


async def test_the_switch_of_the_tenant_wins(gate: Harness, keys: Any) -> None:  # noqa: F811
    issued = await api_token(gate, await connect(gate, DESK))
    bearer = token(keys)
    work = (await exchange(gate, bearer)).json()["access_token"]
    await change(gate, switched_off={TENANT})
    assert (await api(gate, issued)).json()["code"] == "builder_clients_off"
    await register(gate, entry(DESK, on=False))
    assert (await api(gate, issued)).json()["code"] == "builder_clients_off"
    # The workplace reads on, whatever a registration of its name says.
    await register(gate, entry("papaia-work", "public", on=False))
    for path in READS:
        assert (await api(gate, work, path)).status_code == 201, path
    await change(gate, switched_off=set())
    assert (await introspect(gate, bearer)).json()["ty_builder_clients"] == "on"
    assert (await api(gate, work, "apps", "POST")).status_code == 201
    assert sent_ceiling(gate) == "internal"


async def test_every_step_after_the_start_asks_the_tenant_of_the_person(gate: Harness) -> None:
    await gate.login(default_identity(sub="u-olga", tenant=OTHER))
    code = (await _start(gate, DESK))["user_code"]
    page = await gate.client.get("/gw/v1/oauth/device", params={"user_code": code})
    assert page.status_code == 403
    await register(gate, entry(DESK, "public"), tenant=OTHER)
    there = await connect(gate, DESK, sub="u-olga", tenant=OTHER)
    here = await connect(gate, DESK)
    assert (there["ty_class_ceiling"], here["ty_class_ceiling"]) == ("public", "internal")
    await register(gate, entry(DESK, on=False), tenant=OTHER)
    assert (await exchange(gate, there["access_token"])).json()["error"] == "access_denied"
    assert (await exchange(gate, here["access_token"])).status_code == 200


async def test_an_unreadable_registry_never_counts_as_allowed(gate: Harness) -> None:
    built_in, desk = await connect(gate), await connect(gate, DESK)
    issued = [await api_token(gate, t) for t in (built_in, desk)]
    await change(gate, lost={TENANT})
    for access in issued:
        answer = await api(gate, access)
        assert (answer.status_code, answer.json()["code"]) == (503, "builder_clients_unknown")
    assert (await exchange(gate, desk["access_token"])).status_code == 503
    found = (await introspect(gate, desk["access_token"])).json()
    assert (found["ty_builder_clients"], found["ty_class_ceiling"]) == ("unknown", "public")
    assert (await start(gate, DESK)).status_code == 503
    await change(gate, lost=set())
    assert (await api(gate, issued[1])).status_code == 201


async def test_an_unreachable_control_plane_refuses_once_the_state_is_stale(
    gate: Harness,
) -> None:
    issued = await api_token(gate, await connect(gate, DESK))
    gate.control_plane.fail = True
    state = gate.gateway.state
    now = state._now()
    state._now = lambda: now + state._max_staleness + 1
    answer = await api(gate, issued)
    assert (answer.status_code, answer.json()["code"]) == (503, "builder_clients_unknown")


async def test_the_registry_is_cached_and_dropped_with_the_policy_version(gate: Harness) -> None:
    plane: Any = gate.control_plane
    state = gate.gateway.state
    before = plane.registry_calls
    for _ in range(3):
        assert set(await state.builder_registry(TENANT) or {}) == {DESK, SECOND}
    assert plane.registry_calls == before + 1
    await register(gate, entry(DESK))
    assert set(await state.builder_registry(TENANT) or {}) == {DESK}
    # An answer that does not say whether a program is on is no answer.
    await register(gate, {k: v for k, v in entry(DESK).items() if k != "enabled"})
    assert await state.builder_registry(TENANT) is None


async def test_an_answer_from_before_a_change_does_not_stay_in_the_cache(gate: Harness) -> None:
    state, plane = gate.gateway.state, gate.control_plane
    client: Any = state._client
    read = client.builder_registry

    async def overtaken(tenant: str) -> Any:
        answer = await read(tenant)
        client.builder_registry = read
        await register(gate, entry(DESK, on=False))
        return answer

    plane.policy_version += 1
    await state.poll_once()
    client.builder_registry = overtaken
    await state.builder_registry(TENANT)
    registry = await state.builder_registry(TENANT)
    assert registry is not None and not registry[DESK].enabled


async def test_without_a_registry_only_the_built_in_client_exists(gate: Harness) -> None:
    server = gate.gateway.oauth
    assert server is not None
    server._registry = None
    assert await server.client_access(TENANT, BUILDER) is BuilderClients.ON
    assert await server.client_access(TENANT, DESK) is BuilderClients.CLIENT_OFF
    assert (await start(gate, DESK)).json()["error"] == "invalid_client"


async def test_the_start_reads_the_registrations_of_the_default_tenant(gate: Harness) -> None:
    server = gate.gateway.oauth
    assert server is not None
    server._settings = replace(server.settings, default_tenant=OTHER)
    assert (await start(gate, DESK)).json()["error"] == "invalid_client"
    await register(gate, entry(DESK), tenant=OTHER)
    assert (await start(gate, DESK)).status_code == 200


async def test_the_gateway_is_wired_to_the_registry(tmp_path: Path) -> None:
    settings = load_settings(
        _env(PAPAIA_STUDIO_STS_KEYS_DIR=str(tmp_path), PAPAIA_STUDIO_TENANT_DEFAULT="acme")
    )
    gateway = await build_gateway(settings)
    try:
        server = gateway.oauth
        assert server is not None
        assert server._registry == gateway.state.builder_registry
        assert server.settings.default_tenant == "acme"
    finally:
        for closer in gateway.closers:
            await closer()
