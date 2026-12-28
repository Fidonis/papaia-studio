"""The policy switch ``builder_clients_enabled`` on every path of external builder clients.

Off means: no connection, no token, no refresh, no exchange and no request with a
token that already exists. The workplace (ADR-0094) keeps its reading tools; the
command line and the console are not external builder clients.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from gateway_testkit import (
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
)
from test_oauth import BUILDER_RESOURCE, FORM, _confirm, _poll, _post, _start
from test_platform_builder import enable, exchange, introspect, keys, token

from papaia_studio_core.channels import BuilderClients, builder_reads
from papaia_studio_core.messages import message

__all__ = ["keys"]  # the fixture of the platform's signing keys

BUILDER = "papaia-studio-builder"
OTHER = "other"
READS = ("apps/similar", "me/apps", "me/tasks")


@dataclass
class SwitchControlPlane(FakeControlPlane):
    """Serves a policy bundle per tenant; ``broken`` tenants have none that can be read."""

    switched_off: set[str] = field(default_factory=set)
    broken: set[str] = field(default_factory=set)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/internal/v1/policy-bundle":
            return super().handler(request)
        tenant = request.url.params["tenant"]
        if tenant in self.broken:
            return httpx.Response(503)
        bundle = copy.deepcopy(self.bundle) | {"tenant": tenant}
        bundle["preset"]["builder_clients_enabled"] = tenant not in self.switched_off
        return httpx.Response(200, json=bundle)


@pytest.fixture
def control_plane() -> SwitchControlPlane:
    return SwitchControlPlane()


@pytest.fixture
async def switch(control_plane: SwitchControlPlane, keys: Any) -> Any:  # noqa: F811
    harness = build_harness(control_plane)
    enable(harness, keys)
    await harness.gateway.state.poll_once()
    yield harness
    await harness.client.aclose()
    for closer in harness.gateway.closers:
        await closer()


async def change(harness: Harness, **state: set[str]) -> None:
    """A new policy version, seen by the gateway's next poll (every second)."""
    plane = harness.control_plane
    for name, tenants in state.items():
        setattr(plane, name, tenants)
    plane.policy_version += 1
    await harness.gateway.state.poll_once()


async def connect(harness: Harness, client: str = BUILDER, **identity: Any) -> Any:
    await harness.login(default_identity(**identity))
    started = await _start(harness, client)
    assert (await _confirm(harness, started["user_code"])).status_code == 200
    harness.client.cookies.clear()
    answer = await _poll(harness, started["device_code"], client)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def refresh(harness: Harness, refresh_token: str, client: str = BUILDER) -> Any:
    return await _post(
        harness,
        "/gw/v1/oauth/token",
        {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client},
    )


async def api(harness: Harness, access: str, path: str = "apps", method: str = "GET") -> Any:
    return await harness.client.request(
        method, f"/api/v1/{path}", headers={"Authorization": f"Bearer {access}"}
    )


def refused_as(state: str) -> tuple[int, str]:
    return (400, "access_denied") if state == "off" else (503, "temporarily_unavailable")


STATES = {"off": {"switched_off": {TENANT}}, "unknown": {"broken": {TENANT}}}


@pytest.mark.parametrize("state", STATES)
async def test_a_new_connection_is_refused_with_the_reason(switch: Harness, state: str) -> None:
    await change(switch, **STATES[state])
    status = 403 if state == "off" else 503
    for locale, lang in (("de-DE", "de"), ("en", "en")):
        await switch.login(default_identity(locale=locale))
        started = await _start(switch, BUILDER, resource=BUILDER_RESOURCE)
        code = started["user_code"]
        page = await switch.client.get("/gw/v1/oauth/device", params={"user_code": code})
        form = {"csrf": switch.csrf, "user_code": code, "decision": "approve"}
        headers = {**FORM, "Origin": switch.gateway.config.public_url}
        posted = await switch.client.post("/gw/v1/oauth/device", data=form, headers=headers)
        for answer in (page, posted):
            assert answer.status_code == status
            assert message(f"builder_clients.{state}", lang) in answer.text
            assert 'value="approve"' not in answer.text
        # Nothing was confirmed; the person may still decline.
        pending = await _poll(switch, started["device_code"], BUILDER)
        assert pending.json()["error"] == "authorization_pending"
        denied = await switch.client.post(
            "/gw/v1/oauth/device", data=form | {"decision": "deny"}, headers=headers
        )
        assert denied.status_code == 200
    assert switch.sink.events("builder_clients_refused")


@pytest.mark.parametrize("state", STATES)
async def test_a_confirmed_sign_in_yields_no_token_once_switched_off(
    switch: Harness, state: str
) -> None:
    await switch.login()
    started = await _start(switch, BUILDER)
    await _confirm(switch, started["user_code"])
    await change(switch, **STATES[state])
    answer = await _poll(switch, started["device_code"], BUILDER)
    assert (answer.status_code, answer.json()["error"]) == refused_as(state)
    assert answer.json()["error_description"] == message(f"builder_clients.{state}", "de")
    assert switch.gateway.oauth is not None
    store: Any = switch.gateway.oauth.store
    assert store.grants == {} and store.tokens == {}


@pytest.mark.parametrize("state", STATES)
async def test_living_tokens_stop_and_work_again_when_switched_on(
    switch: Harness, state: str
) -> None:
    tokens = await connect(switch)
    issued = (await exchange(switch, tokens["access_token"])).json()["access_token"]
    assert (await api(switch, issued)).status_code == 201
    assert (await introspect(switch, tokens["access_token"])).json()["ty_builder_clients"] == "on"
    before = len(switch.control_plane.proxied)

    await change(switch, **STATES[state])
    reason = message(f"builder_clients.{state}", "de")
    # The token issued before, for reading and for building alike.
    for method, path in (("GET", "apps"), ("POST", "apps"), *(("GET", p) for p in READS)):
        answer = await api(switch, issued, path, method)
        assert answer.status_code == (403 if state == "off" else 503), path
        assert answer.json()["code"] == f"builder_clients_{state}"
        assert answer.json()["detail"] == reason
    assert len(switch.control_plane.proxied) == before
    for answer in (
        await exchange(switch, tokens["access_token"]),
        await refresh(switch, tokens["refresh_token"]),
    ):
        assert (answer.status_code, answer.json()["error"]) == refused_as(state)
        assert answer.json()["error_description"] == reason
    # The builder server learns the reason and answers each tool with it.
    found = (await introspect(switch, tokens["access_token"])).json()
    assert (found["active"], found["ty_builder_clients"]) == (True, state)

    await change(switch, switched_off=set(), broken=set())
    assert (await api(switch, issued)).status_code == 201
    # The refusal did not use up the refresh token.
    assert (await refresh(switch, tokens["refresh_token"])).status_code == 200


async def test_a_stolen_refresh_token_still_ends_the_grant_while_switched_off(
    switch: Harness,
) -> None:
    tokens = await connect(switch)
    assert (await refresh(switch, tokens["refresh_token"])).status_code == 200
    await change(switch, switched_off={TENANT})
    reused = await refresh(switch, tokens["refresh_token"])
    assert reused.json()["error"] == "invalid_grant"
    assert switch.sink.events("oauth_refresh_reuse")
    assert (await introspect(switch, tokens["access_token"])).json() == {"active": False}


@pytest.mark.parametrize("state", STATES)
async def test_the_workplace_keeps_reading_and_builds_no_more(
    switch: Harness,
    keys: Any,  # noqa: F811
    state: str,
) -> None:
    bearer = token(keys)
    issued = (await exchange(switch, bearer)).json()["access_token"]
    assert (await api(switch, issued, "apps", "POST")).status_code == 201

    await change(switch, **STATES[state])
    assert (await introspect(switch, bearer)).json()["ty_builder_clients"] == state
    # A token that lives, and one exchanged after the switch.
    for access in (
        issued,
        (await exchange(switch, token(keys, "u-ben"))).json()["access_token"],
    ):
        for path in READS:
            assert (await api(switch, access, path)).status_code == 201, path
        for method, path in (
            ("GET", "apps"),
            ("POST", "apps"),
            ("GET", "apps/a/drafts/main"),
            ("GET", "apps/a/commits/c/files"),
            ("POST", "apps/a/drafts/main/commits"),
            ("POST", "me/apps"),
        ):
            answer = await api(switch, access, path, method)
            assert answer.status_code in {403, 503}, path
        assert (await api(switch, access)).json()["code"] == f"builder_clients_{state}"


async def test_the_switch_counts_for_its_tenant_only(switch: Harness) -> None:
    here = await connect(switch)
    there = await connect(switch, sub="u-olga", tenant=OTHER)
    await change(switch, switched_off={OTHER})
    assert (await exchange(switch, here["access_token"])).status_code == 200
    assert (await exchange(switch, there["access_token"])).json()["error"] == "access_denied"
    await change(switch, switched_off={TENANT}, broken={OTHER})
    assert (await exchange(switch, here["access_token"])).json()["error"] == "access_denied"
    assert (await exchange(switch, there["access_token"])).status_code == 503


async def test_the_command_line_and_the_console_are_not_covered(switch: Harness) -> None:
    await change(switch, switched_off={TENANT})
    cli = await connect(switch, "papaia-studio-cli")
    assert (await api(switch, cli["access_token"])).status_code == 201
    again = await refresh(switch, cli["refresh_token"], "papaia-studio-cli")
    assert again.status_code == 200
    await switch.login()
    assert (await switch.client.get("/api/v1/apps")).status_code == 201


async def test_an_unreadable_policy_never_counts_as_allowed(switch: Harness) -> None:
    state = switch.gateway.state
    assert await state.builder_clients(TENANT) is BuilderClients.ON
    # An invalid preset.
    good = switch.control_plane.bundle["preset"]
    switch.control_plane.bundle["preset"] = {"name": "broken"}
    await change(switch)
    assert await state.builder_clients(TENANT) is BuilderClients.UNKNOWN
    switch.control_plane.bundle["preset"] = good
    await change(switch)
    assert await state.builder_clients(TENANT) is BuilderClients.ON
    # No poll for too long: the cached bundle no longer counts either.
    now = state._now()
    state._now = lambda: now + 30
    assert await state.builder_clients(TENANT) is BuilderClients.UNKNOWN
    # A server without a policy source.
    assert switch.gateway.oauth is not None
    switch.gateway.oauth._builder_clients = None
    assert await switch.gateway.oauth.builder_clients(TENANT) is BuilderClients.UNKNOWN


def test_only_the_workplace_reads_and_only_these_routes() -> None:
    for path in READS:
        assert builder_reads("papaia-work", "GET", path)
        assert not builder_reads("papaia-work", "POST", path)
        assert not builder_reads(BUILDER, "GET", path)
    for path in ("apps", "apps/similar/drafts", "me", "templates", "builder/prompt-pack"):
        assert not builder_reads("papaia-work", "GET", path)
