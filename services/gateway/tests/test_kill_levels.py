"""Every level of the kill-switch hierarchy, driven through the gateway's RPC endpoint.

The core matcher has its own table test; these tests prove that the gateway
feeds it the right facts (tenant, app, release, the release's owners, the
connector and the view of the call) and that a killed call never reaches the
backend. Negative controls show each switch stops only what it names.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import APP_ID, RELEASE_ID, SLUG, TENANT, Harness, core_error

HR_API = "https://hr.example.com/api"
KILLED = {"code": "killed", "message_key": "policy.killed"}
#: An app-wide switch stops the app (spec S-06 no. 2) ...
APP_STOPPED = {**KILLED, "module_code": "STUDIO-HALT-001"}
#: ... a switch on a connector or a view stops that connection only (S-06 no. 1).
CONNECTION_STOPPED = {**KILLED, "module_code": "STUDIO-SOURCE-004"}
SEARCH = {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}
VIEW = {"view": "open-orders", "params": {}}


async def _kill(harness: Harness, level: str, target: str, tenant: str = TENANT) -> None:
    harness.control_plane.switches.append({"tenant": tenant, "level": level, "target": target})
    harness.control_plane.version += 1
    await harness.gateway.state.poll_once()


def _connector_calls(harness: Harness) -> int:
    """Authenticated HTTP requests the MCP connector received (a tool call takes several)."""
    assert harness.mcp is not None
    return sum(1 for h in harness.mcp.seen_headers if "authorization" in h)


@pytest.mark.parametrize(
    ("level", "target"),
    [
        ("tenant", TENANT),
        ("app", APP_ID),
        ("release", RELEASE_ID),
        ("owner", "u-author"),  # the release document lists u-author as owner
    ],
)
@respx.mock
async def test_app_wide_levels_stop_every_call(harness: Harness, level: str, target: str) -> None:
    view_route = respx.get(f"{HR_API}/orders").mock(return_value=httpx.Response(200, json=[]))
    await harness.login()
    assert (await harness.rpc("app.info")).json()["ok"] is True
    before = _connector_calls(harness)

    await _kill(harness, level, target)

    assert core_error(await harness.rpc("app.info")) == APP_STOPPED
    assert core_error(await harness.rpc("data.call", SEARCH)) == APP_STOPPED
    assert core_error(await harness.rpc("data.view", VIEW)) == APP_STOPPED
    assert _connector_calls(harness) == before
    assert not view_route.called
    # The shell cannot even mount it again.
    frame = await harness.open_frame()
    assert "frame" not in frame.json()
    assert frame.json()["error"]["code"] == "killed"


@pytest.mark.parametrize(
    ("level", "target"),
    [
        ("tenant", "other-tenant"),
        ("app", "app-2"),
        ("release", "r2"),
        ("owner", "u-somebody-else"),
        ("connector", "crm"),
        ("view", "staff-list"),
    ],
)
async def test_switches_for_something_else_do_not_apply(
    harness: Harness, level: str, target: str
) -> None:
    await harness.login()
    await _kill(harness, level, target)
    assert (await harness.rpc("app.info")).json()["ok"] is True
    before = _connector_calls(harness)
    response = await harness.rpc("data.call", SEARCH)
    assert response.json()["ok"] is True, response.json()
    assert _connector_calls(harness) > before


async def test_a_switch_of_another_tenant_never_applies(harness: Harness) -> None:
    await harness.login()
    await _kill(harness, "tenant", TENANT, tenant="other-tenant")
    await _kill(harness, "app", APP_ID, tenant="other-tenant")
    assert (await harness.rpc("app.info")).json()["ok"] is True
    assert (await harness.rpc("data.call", SEARCH)).json()["ok"] is True


@respx.mock
async def test_connector_level_stops_that_connector_only(harness: Harness) -> None:
    view_route = respx.get(f"{HR_API}/orders").mock(
        return_value=httpx.Response(200, json=[{"id": 1, "region": "north"}])
    )
    await harness.login()
    await _kill(harness, "connector", "docs")
    before = _connector_calls(harness)

    assert core_error(await harness.rpc("data.call", SEARCH)) == CONNECTION_STOPPED
    assert _connector_calls(harness) == before
    # The app itself and data from elsewhere keep working.
    assert (await harness.rpc("app.info")).json()["ok"] is True
    staff = await harness.rpc("data.call", {"connector": "hr", "tool": "list_staff", "args": {}})
    assert staff.json()["ok"] is True, staff.json()
    assert (await harness.rpc("data.view", VIEW)).json()["ok"] is True
    assert view_route.call_count == 1


@respx.mock
async def test_view_level_stops_that_view_only(harness: Harness) -> None:
    view_route = respx.get(f"{HR_API}/orders").mock(return_value=httpx.Response(200, json=[]))
    await harness.login()
    await _kill(harness, "view", "open-orders")

    assert core_error(await harness.rpc("data.view", VIEW)) == CONNECTION_STOPPED
    assert not view_route.called
    assert (await harness.rpc("app.info")).json()["ok"] is True
    assert (await harness.rpc("data.call", SEARCH)).json()["ok"] is True


async def test_lifting_a_switch_restores_access(harness: Harness) -> None:
    await harness.login()
    await _kill(harness, "owner", "u-author")
    assert core_error(await harness.rpc("app.info")) == APP_STOPPED
    harness.control_plane.switches.clear()
    harness.control_plane.version += 1
    await harness.gateway.state.poll_once()
    assert (await harness.rpc("app.info")).json()["ok"] is True


async def test_owner_level_follows_the_release_owners(harness: Harness, control_plane: Any) -> None:
    """The owner switch matches the owners the control plane resolved, not the author alone."""
    release = control_plane.releases[(TENANT, "purchase-requests", RELEASE_ID)]
    release["owners"] = ["u-author", "u-deputy"]
    await harness.login()
    await _kill(harness, "owner", "u-deputy")
    assert core_error(await harness.rpc("app.info")) == APP_STOPPED


OPEN_APP = {"app_id": APP_ID, "app_slug": SLUG, "version": RELEASE_ID}


async def _asked(harness: Harness, **params: str) -> object:
    response = await harness.client.get("/gw/v1/halt", params=params)
    assert response.status_code == 200, response.text
    return response.json().get("app_stopped", "absent")


@pytest.mark.parametrize(
    ("level", "target"),
    [("tenant", TENANT), ("app", APP_ID), ("release", RELEASE_ID), ("owner", "u-author")],
)
async def test_an_open_app_learns_of_its_stop_and_of_the_lift(
    harness: Harness, level: str, target: str
) -> None:
    await harness.login()
    assert await _asked(harness, **OPEN_APP) is False
    await _kill(harness, level, target)
    assert await _asked(harness, **OPEN_APP) is True
    harness.control_plane.switches.clear()
    harness.control_plane.version += 1
    await harness.gateway.state.poll_once()
    assert await _asked(harness, **OPEN_APP) is False


@pytest.mark.parametrize(
    ("level", "target", "tenant"),
    [
        ("app", "app-2", TENANT),
        ("release", "r2", TENANT),
        ("owner", "u-somebody-else", TENANT),
        ("connector", "docs", TENANT),  # stops a connection, not the app
        ("app", APP_ID, "other-tenant"),
    ],
)
async def test_an_open_app_is_not_told_of_other_stops(
    harness: Harness, level: str, target: str, tenant: str
) -> None:
    await harness.login()
    await _kill(harness, level, target, tenant=tenant)
    assert await _asked(harness, **OPEN_APP) is False


async def test_a_gateway_that_does_not_know_claims_no_stop(harness: Harness) -> None:
    await harness.login()
    assert await _asked(harness) == "absent"
    # An owner switch needs the release; one that cannot be resolved says nothing.
    await _kill(harness, "owner", "u-somebody-else")
    assert await _asked(harness, **{**OPEN_APP, "app_slug": "nope", "version": "nope"}) is None
    harness.gateway.state._last_ok = None  # noqa: SLF001 - no good poll of the control plane
    assert await _asked(harness, **OPEN_APP) is None


async def test_the_question_of_an_open_app_costs_no_control_plane_call(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    await harness.login()
    await _kill(harness, "app", "app-2")

    async def refuse(*_: object, **__: object) -> None:
        pytest.fail("the release was resolved")

    monkeypatch.setattr(harness.gateway.state, "release", refuse)
    for _ in range(3):
        assert await _asked(harness, **OPEN_APP) is False


async def test_the_question_of_an_open_app_needs_a_session(harness: Harness) -> None:
    assert (await harness.client.get("/gw/v1/halt", params=OPEN_APP)).status_code == 401
