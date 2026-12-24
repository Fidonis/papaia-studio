"""``list_my_apps`` and ``list_my_tasks``: what the workplace shows on its start page (ADR-0094).

The workplace takes only the two shapes of a widget (kit exposes v1, Widgets). Its
reader is written down here as :func:`widget_problem`, rule by rule, so that an
answer it would turn into its error state fails a test of Studio.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import fake_control_plane
import httpx
import httpx2
import pytest
import respx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from papaia_studio_builder_mcp.auth import (
    BUILDER_CLIENTS_CLAIM,
    CEILING_CLAIM,
    CHANNEL_CLAIM,
    LOCALE_CLAIM,
)
from papaia_studio_builder_mcp.auth import BuilderIdentity as Identity
from papaia_studio_builder_mcp.server import create_app
from papaia_studio_builder_mcp.service import MY_LIST_MAX, BuilderError, BuilderService
from papaia_studio_builder_mcp.settings import BuilderSettings
from papaia_studio_cli.errors import ApiError

PUBLIC = "https://tools.example.com"
INTERNAL = "http://papaia-studio-builder-mcp:8090"
APP_ID = "6f1b8a2e-55c4-4c8f-9a37-00000000000{}"
_HIDDEN = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u200b\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]"
)


def widget_problem(document: Any, content_type: str) -> str | None:  # noqa: PLR0911 - one exit per rule
    """Why the workplace's reader would refuse ``document``; ``None`` when it takes it."""
    if not isinstance(document, dict):
        return "no object"
    if content_type == "count":
        count = document.get("count")
        return None if type(count) is int and 0 <= count < 2**53 else "count"
    items = document.get("items")
    if not isinstance(items, list):
        return "items"
    for item in items[:10]:
        title = item.get("title") if isinstance(item, dict) else None
        if not isinstance(title, str) or not 0 < len(title) <= 200:
            return "title"
        if _HIDDEN.search(title) or not title.strip():
            return "hidden characters"
        key = item.get("key")
        if key is not None and not re.fullmatch(r"[A-Za-z0-9-]{1,64}", key):
            return "key"
        if "time" in item:
            datetime.fromisoformat(item["time"])
    return None


def _app(number: int, name: str) -> dict[str, Any]:
    return {"id": APP_ID.format(number), "slug": f"app-{number}", "name": name, "team": "it"}


def _task(number: int, de: str, en: str, **extra: Any) -> dict[str, Any]:
    return {
        "format": "papaia.task-item/1",
        "id": f"studio:review:{number}",
        "source": "studio",
        "kind": "review",
        "title": {"de": de, "en": en},
        "subject": "SECRET-SUBJECT",
        "folder": "SECRET-FOLDER",
        "href": "/tasks",
        "created_at": "2026-11-14T08:00:00Z",
        "due_at": None,
        "risk_level": None,
        "ref": {"review_id": "SECRET-REF"},
        "decide": {"where": "studio", "max_age_s": 300, "one_click": False},
        "open_in": None,
        **extra,
    }


@pytest.fixture
def lists(
    control_plane: Any, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> Iterator[dict[str, Any]]:
    """The two routes of the person's own lists; answers are checked against the API contract."""
    state = _serve(control_plane, monkeypatch)
    yield state


def _serve(control_plane: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(
        fake_control_plane,
        "SERVED_ROUTES",
        fake_control_plane.SERVED_ROUTES | {"GET /api/v1/me/apps", "GET /api/v1/me/tasks"},
    )
    state: dict[str, Any] = {"apps": {"favourites": [], "recent": []}, "tasks": []}
    control_plane.overrides["GET /api/v1/me/apps"] = lambda _: httpx.Response(
        200, json=state["apps"]
    )
    control_plane.overrides["GET /api/v1/me/tasks"] = lambda _: httpx.Response(
        200, json={"format": "papaia.task-item/1", "tasks": state["tasks"]}
    )
    return state


async def test_a_person_without_favourites_gets_an_empty_list(
    service: BuilderService, identity: Identity, lists: dict[str, Any]
) -> None:
    for which in ("favourites", "recent"):
        found = await service.list_my_apps(identity, which=which)
        assert found == {"items": []}
        assert widget_problem(found, "list") is None
    tasks = await service.list_my_tasks(identity)
    assert tasks == {"count": 0, "items": []}
    assert widget_problem(tasks, "count") is None


async def test_my_apps_have_title_key_and_link(
    service: BuilderService, identity: Identity, lists: dict[str, Any]
) -> None:
    lists["apps"] = {
        "favourites": [_app(1, "Purchase requests"), _app(2, "Room\u202e plan\n" + "x" * 300)],
        "recent": [_app(3, "\u200b")],
    }
    found = await service.list_my_apps(identity, which="favourites")
    assert found["items"][0] == {
        "title": "Purchase requests",
        "key": APP_ID.format(1),
        "link": f"{PUBLIC}/run/{APP_ID.format(1)}",
    }
    assert len(found["items"][1]["title"]) == 200
    assert widget_problem(found, "list") is None
    assert len((await service.list_my_apps(identity, which="favourites", limit=1))["items"]) == 1
    # A name of invisible characters only is no title: the address stands in.
    recent = await service.list_my_apps(identity, which="recent")
    assert [i["title"] for i in recent["items"]] == ["app-3"]


async def test_my_tasks_count_all_and_show_only_titles(
    service: BuilderService, identity: Identity, lists: dict[str, Any]
) -> None:
    lists["tasks"] = [_task(n, f"Prüfen {n}", f"Review {n}") for n in range(14)]
    lists["tasks"][1]["created_at"] = None
    found = await service.list_my_tasks(identity)
    assert found["count"] == 14
    assert len(found["items"]) == MY_LIST_MAX
    # German when the language is unknown, as everywhere in the suite.
    assert found["items"][0] == {"title": "Prüfen 0", "time": "2026-11-14T08:00:00Z"}
    assert found["items"][1] == {"title": "Prüfen 1"}
    assert "SECRET" not in json.dumps(found)
    assert widget_problem(found, "count") is None and widget_problem(found, "list") is None
    english = Identity(identity.subject, "papaia-work", identity.ceiling, "t", "en-GB")
    assert (await service.list_my_tasks(english, limit=1))["items"][0]["title"] == "Review 0"
    german = Identity(identity.subject, "papaia-work", identity.ceiling, "t", "de-DE")
    assert (await service.list_my_tasks(german, limit=1))["items"][0]["title"] == "Prüfen 0"


async def test_the_bounds_are_enforced(service: BuilderService, identity: Identity) -> None:
    for limit in (0, 11):
        with pytest.raises(BuilderError):
            await service.list_my_apps(identity, which="recent", limit=limit)
        with pytest.raises(BuilderError):
            await service.list_my_tasks(identity, limit=limit)
    with pytest.raises(BuilderError):
        await service.list_my_apps(identity, which="all")  # type: ignore[arg-type]


async def test_an_older_platform_that_refuses_the_route_is_an_error_not_an_empty_list(
    service: BuilderService, identity: Identity, control_plane: Any, lists: dict[str, Any]
) -> None:
    control_plane.overrides["GET /api/v1/me/apps"] = lambda _: httpx.Response(
        403, json={"title": "Forbidden", "status": 403, "code": "forbidden"}
    )
    with pytest.raises(ApiError):
        await service.list_my_apps(identity, which="recent")


# -- over MCP, under the suite's internal name ------------------------------------------


@asynccontextmanager
async def _server(control_plane: Any, http: httpx.AsyncClient) -> AsyncIterator[Any]:
    metadata = {
        "issuer": PUBLIC,
        "token_endpoint": f"{PUBLIC}/gw/v1/oauth/token",
        "introspection_endpoint": f"{PUBLIC}/gw/v1/oauth/introspect",
    }
    app = create_app(
        BuilderSettings.from_env(
            {
                "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC,
                "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET": "s3cret",
                "PAPAIA_STUDIO_BUILDER_HOST": "0.0.0.0",  # noqa: S104 - as in the container
            }
        ),
        http,
    )
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        router.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=metadata)
        router.post(metadata["introspection_endpoint"]).respond(
            json={
                "active": True,
                "iss": PUBLIC,
                "sub": "user-1",
                "client_id": "papaia-work",
                "aud": f"{PUBLIC}/builder/mcp",
                "exp": 4_102_444_800,
                CEILING_CLAIM: "internal",
                CHANNEL_CLAIM: "builder",
                BUILDER_CLIENTS_CLAIM: "on",
                LOCALE_CLAIM: "en",
            }
        )
        router.post(metadata["token_endpoint"]).respond(
            json={"access_token": "api", "expires_in": 60}
        )
        control_plane.install(router)
        async with app.router.lifespan_context(app):
            yield app


async def test_both_tools_answer_under_the_internal_name_with_their_data_class(
    http: httpx.AsyncClient, control_plane: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _serve(control_plane, monkeypatch)
    state["apps"]["recent"] = [_app(1, "Room plan")]
    state["tasks"] = [_task(1, "Prüfen", "Review")]
    async with (
        _server(control_plane, http) as app,
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), headers={"Authorization": "Bearer a.b.c"}
        ) as client,
        streamable_http_client(f"{INTERNAL}/mcp", http_client=client) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        schemas = {t.name: t.output_schema for t in (await session.list_tools()).tools}
        assert schemas["list_my_apps"] and schemas["list_my_tasks"]
        apps = await session.call_tool("list_my_apps", {"which": "recent"})
        tasks = await session.call_tool("list_my_tasks", {})
        invalid = await session.call_tool("list_my_apps", {"which": "all"})
    for result in (apps, tasks):
        assert not result.is_error
        assert result.meta is not None and result.meta["papaia/data_class"] == "internal"
        assert json.loads(result.content[0].text) == result.structured_content  # type: ignore[union-attr]
    assert apps.structured_content["items"][0]["title"] == "Room plan"
    assert widget_problem(apps.structured_content, "list") is None
    # The person's language reaches the tool through the introspection answer.
    assert tasks.structured_content["items"][0]["title"] == "Review"
    assert tasks.structured_content["count"] == 1
    assert invalid.is_error


@pytest.mark.parametrize(
    "host", ["evil.example.com", "papaia-studio-builder-mcp:9999", "papaia-studio-builder-mcp"]
)
async def test_any_other_host_name_stays_refused(
    http: httpx.AsyncClient, control_plane: Any, host: str
) -> None:
    async with (
        _server(control_plane, http) as app,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=INTERNAL) as client,
    ):
        response = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={
                "Accept": "application/json, text/event-stream",
                "Authorization": "Bearer a.b.c",
                "Host": host,
            },
        )
    assert response.status_code == 421
