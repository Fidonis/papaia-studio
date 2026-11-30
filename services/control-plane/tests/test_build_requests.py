"""Build right for handovers from papaia Data and build requests (S-15 Nr. 2, RE-77, UXA-S04).

A person without build right gets ``403 STUDIO-BUILD-001`` before anything is
stored, for the handover and for its landing page. "Baurecht anfragen" files
one request per person and day; every person with the administrator role
sees it as one task "Baurecht für <Name>" in the shared format
``papaia.task-item/1``; the item names the Manager as the place where it is
acted on (``open_in``), and administrators read the Manager's role page from
``GET /api/v1/build-requests/manager``.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError
from referencing import Registry, Resource
from sqlalchemy import select, text

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import TrailEvent
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.handover import CONTRACT_VERSION

MANAGER_ROLES = "https://manager.example.com/users?module=studio"
TASK_ITEM = json.loads(
    (Path(__file__).parent / "fixtures" / "task-item.v1.schema.json").read_text(encoding="utf-8")
)
#: Strict preset: nobody holds the first level without evidence.
NO_RIGHT = {"person": "p-anna", "name": "Anna Beispiel"}
ADMIN = {"roles": ("platform_admin",), "qual": "Q3", "name": "Ada Admin"}


INTERNAL = {"Authorization": "Bearer " + "i" * 40}


def handover_object(**changes: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "idempotency_key": "6f1c2a8e-2b0d-4c51-9a63-3c1b7d2f4e10",
        "title": "Auftragswert nach Region",
        "analysis": {"id": "nach-region", "version": 3},
        "dataset": {"id": "auftraege", "version": 2},
        "metrics": [{"id": "auftragswert", "version": 1}],
        "charts": [{"kind": "kachel", "metric": {"id": "auftragswert", "version": 1}}],
        "data_class": "internal",
        "review_status": "geprueft",
        "return_url": "https://data.example.com/analyses/nach-region/versions/3",
    }
    document.update(changes)
    return document


async def receive(flow: Any, sub: str, claims: dict[str, Any], **changes: Any) -> Any:
    return await flow.api.client.post(
        "/internal/v1/handovers",
        params={"tenant": "acme"},
        json={"object": handover_object(**changes)},
        headers={**INTERNAL, **flow.api.as_(sub, **claims)},
    )


async def internal(flow: Any, path: str, sub: str, claims: dict[str, Any], body: Any = None) -> Any:
    return await flow.api.client.request(
        "GET" if body is None else "POST",
        f"/internal/v1/handovers/{path}",
        params={"tenant": "acme"},
        json=body,
        headers={**INTERNAL, **flow.api.as_(sub, **claims)},
    )


async def trail(ctx: AppContext, prefix: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = (await session.execute(select(TrailEvent).order_by(TrailEvent.seq))).scalars()
        return [r for r in rows if r.event_type.startswith(prefix)]


@pytest.fixture
def strict(ctx: AppContext) -> AppContext:
    ctx.settings = ctx.settings.model_copy(
        update={"default_preset": "strict", "manager_roles_url": MANAGER_ROLES}
    )
    return ctx


def task_list_problems(document: Any) -> list[str]:
    """Where ``document`` leaves ``papaia.task-item/1`` (``#/$defs/list``)."""
    registry: Registry[Any] = Registry().with_resource(
        TASK_ITEM["$id"], Resource.from_contents(TASK_ITEM)
    )
    validator = Draft202012Validator(
        {"$ref": TASK_ITEM["$id"] + "#/$defs/list"},
        registry=registry,
        format_checker=FormatChecker(),
    )
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(document)]


async def build_request(flow: Any, sub: str = "u-anna", **claims: Any) -> Any:
    return await flow.api.client.post(
        "/internal/v1/build-requests",
        params={"tenant": "acme"},
        json={},
        headers={**INTERNAL, **flow.api.as_(sub, **(claims or NO_RIGHT))},
    )


async def tasks(flow: Any, sub: str, claims: dict[str, Any]) -> list[dict[str, Any]]:
    response = await flow.api.request("GET", "/api/v1/me/tasks", sub, claims=claims)
    assert response.status_code == 200, response.text
    # The list stays exactly the shared format, build requests included.
    assert task_list_problems(response.json()) == []
    items: list[dict[str, Any]] = response.json()["tasks"]
    return [i for i in items if i["kind"] == "build_request"]


async def count(ctx: AppContext, table: str) -> int:
    async with ctx.db.session() as session:
        return int((await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())  # noqa: S608


# -- refusal before anything is stored ------------------------------------------------------


async def test_a_handover_without_build_right_stores_nothing(flow: Any, strict: AppContext) -> None:
    await flow.touch("u-anna", **NO_RIGHT)
    response = await receive(flow, "u-anna", NO_RIGHT)
    assert response.status_code == 403, response.text
    body = response.json()
    assert (body["code"], body["error"]) == ("STUDIO-BUILD-001", "forbidden_or_not_found")
    assert await count(strict, "data_handovers") == 0
    assert await trail(strict, "data_handover.") == []


async def test_the_build_right_is_checked_before_the_object(flow: Any, strict: AppContext) -> None:
    """A person without build right learns nothing about the object's validity."""
    await flow.touch("u-anna", **NO_RIGHT)
    response = await receive(flow, "u-anna", NO_RIGHT, rows=[[1]])
    assert response.status_code == 403
    assert response.json()["code"] == "STUDIO-BUILD-001"


async def test_the_landing_page_refuses_a_person_who_lost_the_build_right(
    flow: Any, strict: AppContext
) -> None:
    with_right = flow.author_claims("u-anna")
    await flow.touch("u-anna", **with_right)
    handover_id = (await receive(flow, "u-anna", with_right)).json()["id"]
    response = await internal(flow, handover_id, "u-anna", NO_RIGHT)
    assert response.status_code == 403
    assert response.json()["code"] == "STUDIO-BUILD-001"
    checked = await internal(flow, f"{handover_id}:checked", "u-anna", NO_RIGHT, body={})
    assert checked.status_code == 403
    still = await internal(flow, handover_id, "u-anna", with_right)
    assert still.json()["state"] == "received"


# -- build requests -------------------------------------------------------------------------


async def test_a_build_request_creates_exactly_one_task(flow: Any, strict: AppContext) -> None:
    await flow.touch("u-anna", **NO_RIGHT)
    first = await build_request(flow)
    assert first.status_code == 202, first.text
    assert first.json() == {"state": "requested"}
    again = await build_request(flow)
    assert again.status_code == 202
    assert again.json() == {"state": "requested"}
    assert await count(strict, "build_requests") == 1

    await flow.touch("u-admin", **ADMIN)
    (item,) = await tasks(flow, "u-admin", ADMIN)
    assert item["title"] == {
        "de": "Baurecht für Anna Beispiel",
        "en": "Build right for Anna Beispiel",
    }
    assert item["subject"] == "Anna Beispiel"
    assert item["href"] == "/tasks"
    assert item["open_in"] == {"module": "manager", "target": "roles", "id": "studio"}
    assert "link" not in item
    assert item["decide"]["one_click"] is False
    # A second administrator gets the same one task, a person without the role none.
    await flow.touch("u-admin2", **ADMIN)
    assert len(await tasks(flow, "u-admin2", ADMIN)) == 1
    assert await tasks(flow, "u-anna", NO_RIGHT) == []

    events = await trail(strict, "build_request.")
    assert [e.event_type for e in events] == ["build_request.created"]
    data = events[0].body["data"]
    assert "correlation_id" in data
    assert "Anna" not in str(events[0].body)


async def test_one_request_per_person_and_day(flow: Any, strict: AppContext, clock: Any) -> None:
    await flow.touch("u-anna", **NO_RIGHT)
    assert (await build_request(flow)).status_code == 202
    clock.now += timedelta(days=1)
    assert (await build_request(flow)).status_code == 202
    assert await count(strict, "build_requests") == 2
    # Still one task per person: the newest open request.
    await flow.touch("u-admin", **ADMIN)
    assert len(await tasks(flow, "u-admin", ADMIN)) == 1


async def manager(flow: Any, sub: str, claims: dict[str, Any], **params: str) -> Any:
    return await flow.api.request(
        "GET", "/api/v1/build-requests/manager", sub, claims=claims, params=params or None
    )


async def test_administrators_read_the_manager_roles_page(flow: Any, strict: AppContext) -> None:
    await flow.touch("u-admin", **ADMIN)
    response = await manager(flow, "u-admin", ADMIN)
    assert response.status_code == 200, response.text
    assert response.json() == {"roles_url": MANAGER_ROLES}


async def test_the_manager_roles_page_is_empty_when_not_configured(
    flow: Any, ctx: AppContext
) -> None:
    ctx.settings = ctx.settings.model_copy(update={"default_preset": "strict"})
    await flow.touch("u-anna", **NO_RIGHT)
    assert (await build_request(flow)).status_code == 202
    await flow.touch("u-admin", **ADMIN)
    (item,) = await tasks(flow, "u-admin", ADMIN)
    assert item["open_in"]["module"] == "manager"
    response = await manager(flow, "u-admin", ADMIN)
    assert response.status_code == 200
    assert response.json() == {"roles_url": None}


async def test_only_administrators_read_the_manager_roles_page(
    flow: Any, strict: AppContext
) -> None:
    await flow.touch("u-anna", **NO_RIGHT)
    refused = await manager(flow, "u-anna", NO_RIGHT)
    assert refused.status_code == 403
    assert MANAGER_ROLES not in refused.text
    await flow.touch("u-admin", **ADMIN)
    with_query = await manager(flow, "u-admin", ADMIN, url="https://evil.example.com")
    assert with_query.status_code == 422


def test_an_empty_manager_setting_means_no_link(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Compose hands ``PAPAIA_STUDIO_CP_MANAGER_ROLES_URL=`` over when it is unset."""
    values = {k: v for k, v in settings.model_dump().items() if k != "manager_roles_url"}

    def build() -> Settings:
        return Settings(_env_file=None, **values)  # type: ignore[call-arg]

    monkeypatch.setenv("PAPAIA_STUDIO_CP_MANAGER_ROLES_URL", "")
    assert build().manager_roles_url is None
    monkeypatch.setenv("PAPAIA_STUDIO_CP_MANAGER_ROLES_URL", "  ")
    assert build().manager_roles_url is None
    monkeypatch.setenv("PAPAIA_STUDIO_CP_MANAGER_ROLES_URL", MANAGER_ROLES)
    assert build().manager_roles_url == MANAGER_ROLES
    for wrong in ("http://manager.example.com/users", "javascript:alert(1)"):
        monkeypatch.setenv("PAPAIA_STUDIO_CP_MANAGER_ROLES_URL", wrong)
        with pytest.raises(ValidationError):
            build()


async def test_a_person_with_build_right_needs_no_request(flow: Any, strict: AppContext) -> None:
    claims = flow.author_claims("u-alice")
    await flow.touch("u-alice", **claims)
    response = await build_request(flow, "u-alice", **claims)
    assert response.status_code == 202
    assert response.json() == {"state": "not_needed"}
    assert await count(strict, "build_requests") == 0


async def test_the_request_closes_once_the_person_can_build(flow: Any, strict: AppContext) -> None:
    await flow.touch("u-anna", **NO_RIGHT)
    assert (await build_request(flow)).status_code == 202
    await flow.touch("u-admin", **ADMIN)
    assert len(await tasks(flow, "u-admin", ADMIN)) == 1
    # The Manager gave Anna the role; her next handover goes through.
    granted = flow.author_claims("u-anna", name="Anna Beispiel")
    response = await receive(flow, "u-anna", granted)
    assert response.status_code == 201, response.text
    assert await tasks(flow, "u-admin", ADMIN) == []
    events = [e.event_type for e in await trail(strict, "build_request.")]
    assert events == ["build_request.created", "build_request.closed"]


async def test_a_build_request_needs_the_internal_caller_and_a_person(
    flow: Any, strict: AppContext
) -> None:
    no_secret = await flow.api.client.post(
        "/internal/v1/build-requests",
        params={"tenant": "acme"},
        json={},
        headers=flow.api.as_("u-anna", **NO_RIGHT),
    )
    assert no_secret.status_code == 401
    no_person = await flow.api.client.post(
        "/internal/v1/build-requests", params={"tenant": "acme"}, json={}, headers=INTERNAL
    )
    assert no_person.status_code == 401
    unknown = await flow.api.client.post(
        "/internal/v1/build-requests",
        params={"tenant": "acme"},
        json={"name": "Someone else"},
        headers={**INTERNAL, **flow.api.as_("u-anna", **NO_RIGHT)},
    )
    assert unknown.status_code == 422
    assert await count(strict, "build_requests") == 0
