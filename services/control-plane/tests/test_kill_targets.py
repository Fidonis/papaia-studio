"""Finding the target of an emergency stop by name: what the role gets, and what it does not."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import App, Connector
from papaia_studio_control_plane.services.kill_targets import LIMIT

KILL = {"roles": ("killswitch",)}
LEVELS = ("app", "release", "owner", "connector", "source", "view")


async def _find(api: Any, level: str, q: str = "", **claims: Any) -> dict[str, Any]:
    response = await api.request(
        "GET",
        "/api/v1/killswitches:targets",
        "u-ops",
        claims={**KILL, **claims},
        params={"level": level, "q": q},
    )
    assert response.status_code == 200, response.text
    body = dict(response.json())
    # Names and ids only, whatever the level.
    assert set(body) == {"items", "more"}
    for item in body["items"]:
        assert set(item) == {"id", "name", "slug", "release_number"}
    return body


async def _names(api: Any, level: str, q: str = "", **claims: Any) -> list[tuple[str, str]]:
    return [(i["id"], i["name"]) for i in (await _find(api, level, q, **claims))["items"]]


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize(
    "roles",
    [
        (),
        ("platform_admin",),
        ("helpdesk",),
        ("auditor",),
        ("inventory_admin",),
        ("connector_admin",),
    ],
)
async def test_only_the_role_that_can_stop_something_may_look(
    api: Any, level: str, roles: tuple[str, ...]
) -> None:
    response = await api.request(
        "GET", f"/api/v1/killswitches:targets?level={level}", "u-x", claims={"roles": roles}
    )
    assert response.status_code == 403, response.text


async def test_the_lookup_does_not_open_the_lists_behind_it(api: Any) -> None:
    for path in ("/api/v1/inventory", "/api/v1/admin/users", "/api/v1/admin/rbac"):
        response = await api.request("GET", path, "u-ops", claims=KILL)
        assert response.status_code == 403, path


@pytest.mark.parametrize("level", ["scope", "tenant", "", "nope"])
async def test_levels_without_a_list_are_refused(api: Any, level: str) -> None:
    response = await api.request(
        "GET", f"/api/v1/killswitches:targets?level={level}", "u-ops", claims=KILL
    )
    assert response.status_code == 422


async def test_apps_versions_and_views_are_found_by_name_and_by_id(flow: Any) -> None:
    api = flow.api
    app_id, release = await flow.shared_app_in_review("kpi-board")
    other = await flow.create_app("calc")
    assert set(await _names(api, "app")) == {(app_id, "Kpi-Board"), (other["id"], "KPI board")}
    assert await _names(api, "app", "board KPI-") == [(app_id, "Kpi-Board")]
    assert await _names(api, "app", f" {app_id} ") == [(app_id, "Kpi-Board")]
    # A wildcard is a letter like any other, and what does not exist is not found.
    assert await _names(api, "app", "%") == []
    assert await _names(api, "app", "payroll") == []

    [found] = (await _find(api, "release", f"kpi {release['number']}"))["items"]
    assert found == {
        "id": release["id"],
        "name": "Kpi-Board",
        "slug": "kpi-board",
        "release_number": release["number"],
    }
    assert await _names(api, "release", "kpi 99") == []
    assert await _names(api, "release", "kpi 99999999999999999999") == []
    assert await _names(api, "release", release["id"]) == [(release["id"], "Kpi-Board")]
    assert await _names(api, "view", "ORDERS") == [("open-orders", "open-orders")]


async def test_people_are_found_only_while_they_own_an_app(flow: Any) -> None:
    api = flow.api
    await flow.touch("u-person", name="Pat Person")
    await flow.touch(flow.AUTHOR, name="Alex Author", **flow.author_claims())
    await flow.create_app("calc")
    assert await _names(api, "owner", "pat") == []
    assert await _names(api, "owner", "author ALEX") == [(flow.AUTHOR, "Alex Author")]
    assert await _names(api, "owner", flow.AUTHOR) == [(flow.AUTHOR, "Alex Author")]


async def test_an_archived_app_is_found_by_its_id_only(flow: Any, ctx: AppContext) -> None:
    app = await flow.create_app("calc")
    async with ctx.db.session() as session:
        row = await session.get(App, app["id"])
        assert row is not None
        row.state = "archived"
    assert await _names(flow.api, "app") == []
    assert await _names(flow.api, "app", "kpi") == []
    assert await _names(flow.api, "app", app["id"]) == [(app["id"], "KPI board")]


async def test_connections_and_the_platform_sources_behind_them(api: Any, ctx: AppContext) -> None:
    async with ctx.db.session() as session:
        for name, origin in (
            ("dms", "platform:paperless/paperless.documents@1.2.0"),
            ("dms-old", "platform:paperless/paperless.documents@1.1.0"),
            ("crm", None),
        ):
            session.add(
                Connector(
                    tenant_id="acme",
                    name=name,
                    url="https://intern.example/secret-path",
                    auth_mode="token_exchange",
                    audience="a",
                    origin=origin,
                    created_by="u-admin",
                )
            )
    assert await _names(api, "connector", "dms") == [("dms", "dms"), ("dms-old", "dms-old")]
    assert await _names(api, "source", "paper") == [
        ("platform:paperless", "paperless"),
        ("platform:paperless/paperless.documents", "paperless/paperless.documents"),
    ]


async def test_other_tenants_stay_invisible(flow: Any) -> None:
    app_id, release = await flow.shared_app_in_review("kpi-board")
    for level, q in (
        ("app", app_id),
        ("release", release["id"]),
        ("owner", flow.AUTHOR),
        ("view", "open"),
        ("app", ""),
    ):
        assert await _names(flow.api, level, q, tenant="globex") == [], level


async def test_a_long_list_says_that_there_is_more(api: Any, ctx: AppContext) -> None:
    async with ctx.db.session() as session:
        for n in range(LIMIT + 1):
            session.add(
                App(tenant_id="acme", slug=f"app-{n}", name=f"App {n:02}", team="t", created_by="u")
            )
    body = await _find(api, "app", "app")
    assert (len(body["items"]), body["more"]) == (LIMIT, True)
    assert (await _find(api, "app", "app 07"))["more"] is False
