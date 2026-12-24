"""Enabling requests for Flow processes and the runs people started (ADR-0092)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.jobs import run_jobs_once
from papaia_studio_control_plane.models import FlowEnableRequest, FlowRunStart, TrailEvent
from papaia_studio_control_plane.services import flow_requests

PADMIN = {"roles": ("platform_admin",), "person": "p-admin", "name": "Ada Admin"}
PADMIN2 = {"roles": ("platform_admin",), "person": "p-admin2"}
CADMIN = {"roles": ("connector_admin",), "person": "p-cora", "name": "Cora Connector"}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
REQUESTS = "/internal/v1/flow-enable-requests"
RUNS = "/internal/v1/flow-runs"


async def call(
    flow: Any, method: str, path: str, sub: str, claims: dict[str, Any], **options: Any
) -> Any:
    """An internal call of the gateway for the asserted person."""
    params = {"tenant": "acme", **options.pop("params", {})}
    return await flow.api.client.request(
        method,
        path,
        params=params,
        headers={**INTERNAL, **flow.api.as_(sub, **claims)},
        **options,
    )


def author(flow: Any, sub: str = "u-anna", name: str = "Anna Beispiel") -> dict[str, Any]:
    claims: dict[str, Any] = flow.author_claims(sub, name=name)
    return claims


async def ask(flow: Any, workflow: str = "purchase", sub: str = "u-anna") -> Any:
    body = {"workflow": workflow, "title": "Einkauf"}
    return await call(flow, "POST", REQUESTS, sub, author(flow, sub), json=body)


async def enable(flow: Any, workflow: str = "purchase", mode: str = "start") -> None:
    """A target through its two people, without address and connector."""
    spec = {"channel": "flow", "target": f"t-{mode}", "workflow": workflow, "mode": mode}
    if mode == "signal":
        spec["signal"] = "go"
    proposed = await flow.api.request(
        "PUT",
        f"/api/v1/config/egress-targets/t-{mode}",
        "u-padm",
        claims=PADMIN,
        json={"spec": spec},
    )
    assert proposed.status_code == 202, proposed.text
    change = proposed.json()["change_id"]
    decided = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-padm2", claims=PADMIN2
    )
    assert decided.status_code == 200, decided.text


async def events(ctx: AppContext) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = (await session.execute(select(TrailEvent).order_by(TrailEvent.seq))).scalars()
        return [r for r in rows if r.event_type.startswith("flow_enable_request.")]


# -- enabling requests -------------------------------------------------------------


async def test_one_open_request_per_workflow_for_the_administration(
    flow: Any, ctx: AppContext
) -> None:
    await flow.touch("u-anna", **author(flow))
    await flow.touch("u-ben", **author(flow, "u-ben", "Ben Beispiel"))
    for sub in ("u-anna", "u-anna", "u-ben"):
        filed = await ask(flow, sub=sub)
        assert (filed.status_code, filed.json()) == (202, {"state": "requested"})
    for sub, claims in (("u-padm", PADMIN), ("u-cora", CADMIN)):
        listed = await call(flow, "GET", REQUESTS, sub, claims)
        (item,) = listed.json()["items"]
        assert (item["workflow"], item["title"], item["requested_by"]) == (
            "purchase",
            "Einkauf",
            "Anna Beispiel",
        )
    refused = await call(flow, "GET", REQUESTS, "u-anna", author(flow))
    assert refused.status_code == 403
    # The builder learns that somebody asked, not who.
    known = await call(flow, "GET", f"{REQUESTS}/open", "u-ben", author(flow, "u-ben"))
    assert known.json() == {"workflows": ["purchase"], "declined": []}
    (event,) = await events(ctx)
    assert event.event_type == "flow_enable_request.created"
    assert "Anna" not in str(event.body)


async def test_without_build_right_nothing_is_stored(flow: Any, ctx: AppContext) -> None:
    ctx.settings = ctx.settings.model_copy(update={"default_preset": "strict"})
    response = await call(
        flow,
        "POST",
        REQUESTS,
        "u-new",
        {"person": "p-new"},
        json={"workflow": "purchase", "title": "Einkauf"},
    )
    assert (response.status_code, response.json()["code"]) == (403, "STUDIO-BUILD-001")
    async with ctx.db.session() as session:
        assert (await session.execute(select(FlowEnableRequest))).first() is None


async def test_a_target_in_force_answers_the_request(flow: Any, ctx: AppContext) -> None:
    await ask(flow)
    # A signal target starts nothing: the request stays open.
    await enable(flow, mode="signal")
    assert len((await call(flow, "GET", REQUESTS, "u-padm", PADMIN)).json()["items"]) == 1
    await enable(flow)
    assert (await call(flow, "GET", REQUESTS, "u-padm", PADMIN)).json() == {"items": []}
    assert [e.event_type.split(".")[1] for e in await events(ctx)] == ["created", "fulfilled"]
    again = await ask(flow)
    assert (again.status_code, again.json()["code"]) == (409, "already_enabled")


async def test_a_declined_request_is_closed_and_may_be_made_again(
    flow: Any, ctx: AppContext
) -> None:
    await ask(flow)
    (item,) = (await call(flow, "GET", REQUESTS, "u-padm", PADMIN)).json()["items"]
    path = f"{REQUESTS}/{item['id']}/decline"
    assert (await call(flow, "POST", path, "u-anna", author(flow))).status_code == 403
    # Only who could enable it decides: connector administrators see it.
    assert (await call(flow, "POST", path, "u-cora", CADMIN)).status_code == 403
    too_long = await call(flow, "POST", path, "u-padm", PADMIN, json={"reason": "x" * 501})
    assert too_long.status_code == 422
    assert (await call(flow, "POST", path, "u-padm", PADMIN)).status_code == 204
    assert (await call(flow, "POST", path, "u-padm", PADMIN)).status_code == 404
    assert (await call(flow, "GET", REQUESTS, "u-padm", PADMIN)).json() == {"items": []}
    assert (await ask(flow)).status_code == 202
    assert len((await call(flow, "GET", REQUESTS, "u-padm", PADMIN)).json()["items"]) == 1


async def _answers(flow: Any, sub: str = "u-anna") -> Any:
    known = await call(flow, "GET", f"{REQUESTS}/open", sub, author(flow, sub))
    return known.json()


async def test_the_person_who_asked_reads_the_answer(
    flow: Any, clock: Any, ctx: AppContext
) -> None:
    await ask(flow)
    (item,) = (await call(flow, "GET", REQUESTS, "u-padm", PADMIN)).json()["items"]
    reason = "Please use the leave app."
    path = f"{REQUESTS}/{item['id']}/decline"
    declined = await call(flow, "POST", path, "u-padm", PADMIN, json={"reason": f" {reason} "})
    assert declined.status_code == 204, declined.text
    (answer,) = (await _answers(flow))["declined"]
    assert (answer["workflow"], answer["reason"], answer["expired"]) == ("purchase", reason, False)
    assert answer["closed_at"]
    # Nobody else learns of it, and the trail keeps no free text.
    assert await _answers(flow, "u-ben") == {"workflows": [], "declined": []}
    assert reason not in str([e.body for e in await events(ctx)])
    # Enabled later: the last answer is yes.
    clock.now += timedelta(minutes=1)
    await ask(flow)
    assert (await _answers(flow))["workflows"] == ["purchase"]
    clock.now += timedelta(minutes=1)
    await enable(flow)
    assert await _answers(flow) == {"workflows": [], "declined": []}


async def test_a_request_without_an_answer_ends_and_is_deleted(
    flow: Any, clock: Any, ctx: AppContext
) -> None:
    await ask(flow)
    clock.now += timedelta(days=89)
    await run_jobs_once(ctx)
    assert (await _answers(flow))["workflows"] == ["purchase"]
    clock.now += timedelta(days=1, minutes=1)
    await run_jobs_once(ctx)
    assert (await call(flow, "GET", REQUESTS, "u-padm", PADMIN)).json() == {"items": []}
    answers = await _answers(flow)
    assert answers["workflows"] == []
    assert [(d["workflow"], d["expired"]) for d in answers["declined"]] == [("purchase", True)]
    async with ctx.db.session() as session:
        (kept,) = await flow_requests.enable_requests_of(session, "acme", "u-anna")
        assert (kept["title"], kept["state"], kept["reason"]) == ("Einkauf", "declined", None)
        assert await flow_requests.enable_requests_of(session, "acme", "u-ben") == []
    clock.now += timedelta(days=90, minutes=1)
    await run_jobs_once(ctx)
    async with ctx.db.session() as session:
        assert (await session.execute(select(FlowEnableRequest))).first() is None


async def test_the_list_for_tasks_is_empty_for_everyone_else(flow: Any, ctx: AppContext) -> None:
    await ask(flow)

    class Someone:
        tenant, sub = "acme", "u-anna"

        def __init__(self, *roles: str) -> None:
            self.roles = roles

        def has_role(self, *roles: Any) -> bool:
            return any(r.value in self.roles for r in roles)

    async with ctx.db.session() as session:
        nobody: Any = Someone("reviewer")
        admin: Any = Someone("connector_admin")
        assert await flow_requests.open_enable_requests(session, nobody) == []
        (item,) = await flow_requests.open_enable_requests(session, admin)
        assert (item.workflow, item.title) == ("purchase", "Einkauf")


# -- started runs --------------------------------------------------------------------


async def record(flow: Any, app_id: str, run_id: str, sub: str = "u-anna", **body: Any) -> Any:
    document = {"app_id": app_id, "target": "leave", "run_id": run_id, **body}
    return await call(flow, "POST", RUNS, sub, author(flow, sub), json=document)


async def listed(flow: Any, app_id: str, sub: str = "u-anna", target: str = "leave") -> list[str]:
    params = {"app_id": app_id, "target": target}
    response = await call(flow, "GET", RUNS, sub, author(flow, sub), params=params)
    assert response.status_code == 200, response.text
    return [item["run_id"] for item in response.json()["items"]]


async def test_a_person_gets_their_own_runs_of_one_app_and_target(
    flow: Any, clock: Any, ctx: AppContext
) -> None:
    first = (await flow.create_app("app-one"))["id"]
    second = (await flow.create_app("app-two"))["id"]
    for run_id in ("1", "2", "2"):
        assert (await record(flow, first, run_id)).status_code == 204
        clock.now += timedelta(minutes=1)
    await record(flow, first, "3", target="other")
    clock.now += timedelta(minutes=1)
    await record(flow, second, "4")
    await record(flow, first, "5", sub="u-ben")
    assert await listed(flow, first) == ["2", "1"]
    assert await listed(flow, first, target="other") == ["3"]
    assert await listed(flow, second) == ["4"]
    assert await listed(flow, first, sub="u-ben") == ["5"]

    # "My data" says that they are kept, to the person alone.
    for sub, started in (("u-anna", 4), ("u-ben", 1)):
        own = await call(flow, "GET", "/api/v1/me/data", sub, author(flow, sub))
        assert (own.json()["started_workflows"], own.json()["workflow_requests"]) == (started, 0)

    async with ctx.db.session() as session:
        exported = await flow_requests.runs_of(session, "acme", "u-anna")
        assert [r["run_id"] for r in exported] == ["4", "3", "2", "1"]
        assert set(exported[0]) == {"run_id", "app", "app_id", "target", "started_at"}
        assert await flow_requests.erase_runs(session, "acme", "u-anna") == 4
        assert await flow_requests.erase_runs(session, "acme", "u-anna") == 0
        assert await flow_requests.runs_of(session, "acme", "u-anna") == []
        await session.commit()
    assert await listed(flow, first, sub="u-ben") == ["5"]


async def test_at_most_twenty_runs_and_none_older_than_90_days(
    flow: Any, clock: Any, ctx: AppContext
) -> None:
    app_id = (await flow.create_app())["id"]
    for n in range(25):
        await record(flow, app_id, str(n))
        clock.now += timedelta(seconds=1)
    assert await listed(flow, app_id) == [str(n) for n in range(24, 4, -1)]
    await ask(flow)
    async with ctx.db.session() as session:
        row = (await session.execute(select(FlowEnableRequest))).scalar_one()
        row.state, row.closed_at = "declined", clock.now
        await session.commit()
    clock.now += timedelta(days=90, minutes=1)
    await record(flow, app_id, "99")
    assert await listed(flow, app_id) == ["99"]
    results = await run_jobs_once(ctx)
    assert results["flow_requests_purge"] == 26
    async with ctx.db.session() as session:
        assert len((await session.execute(select(FlowRunStart))).all()) == 1
        assert (await session.execute(select(FlowEnableRequest))).first() is None


@pytest.mark.parametrize(
    "body", [{"run_id": "../1"}, {"run_id": ""}, {"target": "A b"}, {"sub": "u-ben"}]
)
async def test_malformed_entries_are_refused(flow: Any, body: dict[str, Any]) -> None:
    app_id = (await flow.create_app())["id"]
    document = {"app_id": app_id, "target": "leave", "run_id": "1", **body}
    refused = await call(flow, "POST", RUNS, "u-anna", author(flow), json=document)
    assert refused.status_code == 422
    assert (await record(flow, str(uuid.uuid4()), "1")).status_code == 404


async def test_the_routes_need_the_gateway(flow: Any) -> None:
    for path in (RUNS, REQUESTS, f"{REQUESTS}/open"):
        response = await flow.api.client.get(
            path,
            params={"tenant": "acme", "app_id": str(uuid.uuid4()), "target": "a"},
            headers=flow.api.as_("u-anna", **author(flow)),
        )
        assert response.status_code in {401, 403}, path
