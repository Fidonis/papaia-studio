""" "Freischaltung anfragen" from the builder (STU-31-A8, S-26 ``studio.build.no_connection``).

While no connection is enabled for apps, the builder offers the action. A
request is filed once per person and day, only for people with build right,
and becomes one task "Anbindung für Apps freischalten" for every platform or
connector administrator in the shared format ``papaia.task-item/1``. It stays
open until a connection becomes active after it. The trail holds one event
with the correlation id and never a name.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from sqlalchemy import select, text

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import Connector, TrailEvent

TASK_ITEM = json.loads(
    (Path(__file__).parent / "fixtures" / "task-item.v1.schema.json").read_text(encoding="utf-8")
)
PATH = "/api/v1/integration-requests"
NO_RIGHT = {"person": "p-anna", "name": "Anna Beispiel"}
ADMIN = {"roles": ("platform_admin",), "qual": "Q3", "name": "Ada Admin"}
CONNECTOR_ADMIN = {"roles": ("connector_admin",), "name": "Cora Connector"}


@pytest.fixture
def strict(ctx: AppContext) -> AppContext:
    ctx.settings = ctx.settings.model_copy(update={"default_preset": "strict"})
    return ctx


def author(flow: Any) -> dict[str, Any]:
    claims: dict[str, Any] = flow.author_claims("u-anna", name="Anna Beispiel")
    return claims


async def ask(flow: Any, claims: dict[str, Any], body: Any = None, sub: str = "u-anna") -> Any:
    return await flow.api.request(
        "POST", PATH, sub, claims=claims, json={} if body is None else body
    )


def task_list_problems(document: Any) -> list[str]:
    registry: Registry[Any] = Registry().with_resource(
        TASK_ITEM["$id"], Resource.from_contents(TASK_ITEM)
    )
    validator = Draft202012Validator(
        {"$ref": TASK_ITEM["$id"] + "#/$defs/list"},
        registry=registry,
        format_checker=FormatChecker(),
    )
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(document)]


async def tasks(flow: Any, sub: str, claims: dict[str, Any]) -> list[dict[str, Any]]:
    response = await flow.api.request("GET", "/api/v1/me/tasks", sub, claims=claims)
    assert response.status_code == 200, response.text
    assert task_list_problems(response.json()) == []
    items: list[dict[str, Any]] = response.json()["tasks"]
    return [i for i in items if i["kind"] == "integration_request"]


async def count(ctx: AppContext) -> int:
    async with ctx.db.session() as session:
        statement = text("SELECT count(*) FROM integration_requests")
        return int((await session.execute(statement)).scalar_one())


async def trail(ctx: AppContext) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = (await session.execute(select(TrailEvent).order_by(TrailEvent.seq))).scalars()
        return [r for r in rows if r.event_type.startswith("integration_request.")]


async def activate_connection(ctx: AppContext, clock: Any, **changes: Any) -> None:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "tenant_id": "acme",
        "name": f"archiv-{uuid.uuid4().hex[:6]}",
        "url": "https://archiv.example.com/mcp",
        "auth_mode": "token_exchange",
        "audience": "archiv",
        "created_by": "u-admin",
        "state": "active",
        "enabled": True,
        "created_at": clock.now,
        "updated_at": clock.now,
    }
    values.update(changes)
    async with ctx.db.session() as session:
        session.add(Connector(**values))
        await session.commit()


async def test_a_request_becomes_one_task_for_each_administrator(
    flow: Any, strict: AppContext
) -> None:
    claims = author(flow)
    await flow.touch("u-anna", **claims)
    first = await ask(flow, claims)
    assert first.status_code == 202, first.text
    assert first.json() == {"state": "requested"}
    again = await ask(flow, claims)
    assert (again.status_code, again.json()) == (202, {"state": "requested"})
    assert await count(strict) == 1

    await flow.touch("u-admin", **ADMIN)
    (item,) = await tasks(flow, "u-admin", ADMIN)
    assert item["title"] == {
        "de": "Anbindung für Apps freischalten: Anfrage von Anna Beispiel",
        "en": "Enable an integration for apps: request from Anna Beispiel",
    }
    assert item["subject"] == "Anna Beispiel"
    assert item["href"] == "/admin/integrations"
    assert item["decide"]["one_click"] is False
    assert "open_in" not in item
    # Connector administrators enable connections too; the person who asked sees no task.
    await flow.touch("u-cora", **CONNECTOR_ADMIN)
    assert len(await tasks(flow, "u-cora", CONNECTOR_ADMIN)) == 1
    assert await tasks(flow, "u-anna", claims) == []

    (event,) = await trail(strict)
    assert event.event_type == "integration_request.created"
    assert "correlation_id" in event.body["data"]
    assert "Anna" not in json.dumps(event.body)


async def test_a_person_without_build_right_files_nothing(flow: Any, strict: AppContext) -> None:
    await flow.touch("u-anna", **NO_RIGHT)
    refused = await ask(flow, NO_RIGHT)
    assert refused.status_code == 403
    body = refused.json()
    assert (body["code"], body["error"]) == ("STUDIO-BUILD-001", "forbidden_or_not_found")
    assert await count(strict) == 0
    assert await trail(strict) == []


@pytest.mark.parametrize("body", [{"connector": "archiv"}, {"reason": "x"}, []])
async def test_the_body_takes_no_field(flow: Any, strict: AppContext, body: Any) -> None:
    claims = author(flow)
    await flow.touch("u-anna", **claims)
    assert (await ask(flow, claims, body)).status_code == 422
    assert await count(strict) == 0


async def test_one_request_per_person_and_day(flow: Any, strict: AppContext, clock: Any) -> None:
    claims = author(flow)
    await flow.touch("u-anna", **claims)
    assert (await ask(flow, claims)).status_code == 202
    clock.now += timedelta(days=1)
    assert (await ask(flow, claims)).status_code == 202
    assert await count(strict) == 2
    await flow.touch("u-admin", **ADMIN)
    assert len(await tasks(flow, "u-admin", ADMIN)) == 1


async def test_an_active_connection_after_the_request_closes_the_task(
    flow: Any, strict: AppContext, clock: Any
) -> None:
    claims = author(flow)
    await flow.touch("u-anna", **claims)
    await flow.touch("u-admin", **ADMIN)
    # Neither an older connection nor one waiting for a second person answers it.
    await activate_connection(strict, clock, updated_at=clock.now - timedelta(hours=1))
    assert (await ask(flow, claims)).status_code == 202
    await activate_connection(strict, clock, state="pending_creation", enabled=False)
    assert len(await tasks(flow, "u-admin", ADMIN)) == 1
    clock.now += timedelta(minutes=5)
    await activate_connection(strict, clock)
    assert await tasks(flow, "u-admin", ADMIN) == []


async def test_people_without_an_administrator_role_see_no_request(
    flow: Any, strict: AppContext
) -> None:
    claims = author(flow)
    await flow.touch("u-anna", **claims)
    assert (await ask(flow, claims)).status_code == 202
    other = flow.author_claims("u-ben")
    await flow.touch("u-ben", **other)
    assert await tasks(flow, "u-ben", other) == []
