"""A driver's confirmation handed over to a Flow process (ADR-0113), against PostgreSQL.

The dispatcher gives an order to a driver; the driver confirms "accepted" and
"done" on the phone. "Done" goes on to a process, once per confirmation, as the
driver, with the same guarantees as the hand-over of a new entry (ADR-0104).
"""

from __future__ import annotations

import copy
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from assistant_keys import AssistKeys
from gateway_testkit import APP_ID, Harness, build_harness, default_identity
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from test_assignment import PEOPLE, ref
from test_assignment import manifest as assignment_manifest
from test_flow_submissions import (
    FLOW_API,
    FlowDouble,
    control_plane,
    network,  # noqa: F401 - shared fixture
)
from test_postgres import database, pool  # noqa: F401 - shared fixtures
from test_task_source import _auth

from papaia_studio_core.channels import RUN_CALLER
from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.store import AppStore, schema_name
from papaia_studio_gateway.task_source import TaskSourceSurface

pytestmark = pytest.mark.postgres

DRIVER_A = default_identity(sub="u-anna", groups=frozenset({"drivers"}))
DRIVER_B = default_identity(sub="u-ben", groups=frozenset({"drivers"}))
DISPATCHER = default_identity(sub="u-dora", groups=frozenset({"dispatch"}))
TARGET = "driver-orders"
DONE = "2027-01-04T15:30:00+00:00"


def manifest(*, llm: bool = False) -> dict[str, Any]:
    document = copy.deepcopy(assignment_manifest(llm=llm))
    spec = document["spec"]
    table = spec["store"]["tables"][-1]
    table["assignment"]["handover"] = [
        {
            "step": "done_at",
            "target": TARGET,
            "fields": {"customer": "customer", "pallets": "pallets", "done_at": "done_at"},
            "link": {"field": "order", "screen": "orders"},
        }
    ]
    spec["permissions"].append({"kind": "egress", "channel": "flow", "targets": [TARGET]})
    return document


@dataclass
class Rig:
    h: Harness
    flow: FlowDouble
    pool: AsyncConnectionPool[Any]

    async def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body: dict[str, Any] = (await self.h.rpc(method, params)).json()
        return body

    async def ok(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body = await self.answer(method, params)
        assert body["ok"] is True, body
        result: dict[str, Any] = body["result"]
        return result

    async def order(self, customer: str = "Muster GmbH") -> str:
        row = {"customer": customer, "due": "2027-01-04", "pallets": 3}
        return str((await self.ok("store.insert", {"table": "orders", "rows": [row]}))["ids"][0])

    async def give(self, row: str, sub: str | None) -> None:
        target = None if sub is None else ref(sub)
        await self.ok("store.assign", {"table": "orders", "id": row, "assignee": target})

    async def confirm(self, row: str, column: str = "done_at", **where: Any) -> dict[str, Any]:
        """What the list of the driver sends: only while the step is open."""
        condition = {"id": row, "_assigned": "me", column: {"is_null": True}} | where
        return await self.ok(
            "store.update", {"table": "orders", "where": condition, "set": {column: DONE}}
        )

    async def again(self, row: str) -> dict[str, Any]:
        return await self.answer("flow.submit", {"table": "orders", "id": row, "step": "done_at"})

    async def handovers(self, row: str) -> list[dict[str, Any]]:
        items = (await self.ok("store.assignments", {"table": "orders", "ids": [row]}))["items"]
        found: list[dict[str, Any]] = items[0].get("handovers", [])
        return found

    async def marks(self) -> list[Any]:
        async with self.pool.connection() as conn:
            result = await conn.execute(
                f'SELECT _step_flow FROM "{schema_name(APP_ID)}".orders'  # noqa: S608 - test
            )
            return [row[0] for row in await result.fetchall()]


async def _make(pool: AsyncConnectionPool[Any], document: dict[str, Any]) -> Rig:  # noqa: F811
    cp = control_plane(document)
    cp.people = PEOPLE
    h = build_harness(cp, store=AppStore(pool), egress_enabled=True)
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    await h.gateway.state.poll_once()
    return Rig(h, FlowDouble(), pool)


@pytest.fixture
async def rig(
    pool: AsyncConnectionPool[Any],  # noqa: F811
    network: respx.MockRouter,  # noqa: F811
    request: pytest.FixtureRequest,
) -> AsyncIterator[Rig]:
    rig = await _make(pool, manifest(**getattr(request, "param", {})))
    network.post(f"{FLOW_API}/api/v1/runs").mock(side_effect=rig.flow.start)
    network.get(url__regex=rf"{FLOW_API}/api/v1/runs/\d+").mock(side_effect=rig.flow.read)
    await rig.h.login(DISPATCHER)
    yield rig
    await rig.h.client.aclose()
    for closer in rig.h.gateway.closers:
        await closer()


async def _given_to_ben(rig: Rig) -> str:
    row = await rig.order()
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_B)
    return row


async def test_done_goes_on_to_the_process_as_the_driver_once(rig: Rig) -> None:
    row = await _given_to_ben(rig)
    # "Accepted" hands nothing over.
    accepted = await rig.confirm(row, "accepted_at")
    assert accepted == {"count": 1}
    done = await rig.confirm(row)
    assert done["count"] == 1
    assert done["handovers"] == [{"id": row, "step": "done_at", "status": "started", "run_id": "1"}]
    # The run is the driver's; what runs is what the row says, with the link.
    assert rig.flow.runs["1"] == {
        "by": "u-ben",
        "input": {
            "customer": "Muster GmbH",
            "pallets": 3,
            "done_at": "2027-01-04T15:30:00+00:00",
            "order": f"https://tools.example.com/a/purchase-requests/orders/{row}",
        },
    }
    # Pressing again changes nothing and starts nothing.
    assert await rig.confirm(row) == {"count": 0}
    again = await rig.again(row)
    assert again["result"] == {"status": "started", "run_id": "1"}
    assert len(rig.flow.runs) == 1
    (state,) = await rig.handovers(row)
    # The driver reads what Flow says about their run now.
    assert (state["step"], state["status"], state["mine"]) == ("done_at", "waiting", True)
    assert state["run_id"] == "1"
    # Who sees the list sees that it went on, not whose run it is.
    await rig.h.login(DISPATCHER)
    (state,) = await rig.handovers(row)
    assert (state["status"], state["mine"]) == ("submitted", False)
    scopes = [d.scope for d in rig.h.decisions() if d.method == "flow.submit"]
    assert set(scopes) == {f"egress:flow/{TARGET}", "store:orders"}


async def test_whoever_else_fills_the_column_starts_nothing(rig: Rig) -> None:
    row = await rig.order()
    await rig.give(row, "u-ben")
    # The dispatcher may change every column, but the confirmation is not theirs.
    answer = await rig.ok(
        "store.update", {"table": "orders", "where": {"id": row}, "set": {"done_at": DONE}}
    )
    assert answer == {"count": 1}
    assert rig.flow.runs == {}
    assert not (await rig.marks())[0]
    # Nor can anybody hand over a confirmation that is not theirs.
    refused = await rig.again(row)
    assert refused["ok"] is False and refused["error"]["code"] == "not_found"


async def test_a_confirmation_flow_did_not_get_stays_open_and_goes_later(rig: Rig) -> None:
    row = await _given_to_ben(rig)
    rig.flow.mode = "down"
    done = await rig.confirm(row)
    assert done["count"] == 1
    assert done["handovers"][0]["status"] == "open"
    (state,) = await rig.handovers(row)
    assert (state["status"], state["mine"]) == ("open", True)
    # Another driver, and the dispatcher, cannot hand over Ben's confirmation.
    await rig.h.login(DISPATCHER)
    assert (await rig.again(row))["ok"] is False
    rig.flow.mode = "ok"
    await rig.h.login(DRIVER_B)
    again = await rig.again(row)
    assert again["result"]["status"] == "started"
    assert rig.flow.runs["1"]["by"] == "u-ben"


async def test_a_lost_answer_is_repeated_with_the_same_key(rig: Rig) -> None:
    row = await _given_to_ben(rig)
    rig.flow.mode = "lost"
    done = await rig.confirm(row)
    assert done["handovers"][0] == {
        "id": row,
        "step": "done_at",
        "status": "unclear",
        "repeatable": True,
    }
    (mark,) = await rig.marks()
    assert mark["done_at"]["state"] == "sent"
    rig.flow.mode = "ok"
    # Within the attempt's time the start may still be under way.
    (mark,) = await rig.marks()
    async with rig.pool.connection() as conn:
        earlier = datetime.fromisoformat(mark["done_at"]["at"]) - timedelta(minutes=2)
        moved = mark["done_at"] | {"at": earlier.isoformat()}
        await conn.execute(
            f'UPDATE "{schema_name(APP_ID)}".orders '  # noqa: S608 - test
            "SET _step_flow = jsonb_build_object('done_at', %s::jsonb)",
            (Jsonb(moved),),
        )
    again = await rig.again(row)
    assert again["result"] == {"status": "started", "run_id": "1"}
    assert len(rig.flow.runs) == 1


async def test_each_confirmation_after_a_new_assignment_is_its_own_start(rig: Rig) -> None:
    row = await _given_to_ben(rig)
    await rig.confirm(row)
    await rig.h.login(DISPATCHER)
    await rig.give(row, "u-anna")  # empties the confirmation
    await rig.h.login(DRIVER_A)
    assert (await rig.confirm(row))["handovers"][0]["run_id"] == "2"
    await rig.h.login(DISPATCHER)
    await rig.give(row, None)
    await rig.give(row, "u-anna")
    await rig.h.login(DRIVER_A)
    # The same person again, within a day: a new confirmation, a new key.
    assert (await rig.confirm(row))["handovers"][0]["run_id"] == "3"
    assert [r["by"] for r in rig.flow.runs.values()] == ["u-ben", "u-anna", "u-anna"]


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_in_an_app_with_a_model_the_driver_sees_what_goes_on(rig: Rig) -> None:
    row = await _given_to_ben(rig)
    done = await rig.confirm(row)
    assert done["count"] == 1
    assert done["handovers"][0]["status"] == "open"
    assert done["handovers"][0]["code"] == "confirmation_required"
    assert rig.flow.runs == {}
    asked = await rig.again(row)
    assert asked["ok"] is False and asked["error"]["code"] == "confirmation_required"


# ------------------------------------------------- a workflow assigns an entry


def _runs(rig: Rig, idp: Any) -> str:
    """Turn on the route for runs; the fake control plane also answers ``current``."""
    rig.h.gateway.task_source = TaskSourceSurface(
        _auth(idp), rate_per_minute=30, runs=_auth(idp, callers=frozenset({RUN_CALLER}))
    )
    cp = rig.h.control_plane
    (release,) = cp.releases.values()
    cp.releases[(release["tenant"], release["slug"], "current")] = release
    return RUN_CALLER


@pytest.fixture(scope="module")
def idp() -> AssistKeys:
    return AssistKeys()


async def _run_assign(
    rig: Rig, idp: Any, row: str, person: str | None, *, sub: str = "u-dora", **claims: Any
) -> Any:
    values: dict[str, Any] = {"aud": "papaia-studio", "azp": "flow-engine", "groups": ["dispatch"]}
    values.update(claims)
    bearer = idp.token(sub, **values)
    return await rig.h.client.post(
        f"/api/v1/apps/purchase-requests/tables/orders/entries/{row}/assignment",
        headers={"Authorization": f"Bearer {bearer}", "Idempotency-Key": "7:assign:0"},
        json={"person": person, "data_class": "internal"},
    )


async def test_a_workflow_run_gives_an_entry_to_a_driver_as_the_dispatcher(
    rig: Rig, idp: Any
) -> None:
    _runs(rig, idp)
    row = await rig.order()
    answer = await _run_assign(rig, idp, row, "u-ben")
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"count": 1}
    assert answer.headers["cache-control"] == "no-store"
    # The same again changes nothing.
    assert (await _run_assign(rig, idp, row, "u-ben")).json() == {"count": 1}
    # The driver finds it in their list, with the trail of the dispatcher.
    await rig.h.login(DRIVER_B)
    mine = await rig.ok("store.query", {"table": "orders", "where": {"_assigned": "me"}})
    assert [r["id"] for r in mine["rows"]] == [row]
    (item,) = (await rig.ok("store.assignments", {"table": "orders", "ids": [row]}))["items"]
    assert item["assignee"] == {"me": True}
    assert [(s["kind"], s["by"]) for s in item["steps"]] == [("assigned", {"me": False})]
    await rig.h.login(DISPATCHER)
    (item,) = (await rig.ok("store.assignments", {"table": "orders", "ids": [row]}))["items"]
    assert [(s["kind"], s["by"]["name"], s["to"]["name"]) for s in item["steps"]] == [
        ("assigned", "Dora", "Ben")
    ]
    await rig.h.login(DRIVER_B)
    decisions = [d for d in rig.h.decisions() if d.method == "store.assign"]
    assert decisions[-1].channel == "flow"
    assert decisions[-1].decision == "allow"
    # Taken back by the run.
    released = await _run_assign(rig, idp, row, None)
    assert released.status_code == 200, released.text
    mine = await rig.ok("store.query", {"table": "orders", "where": {"_assigned": "me"}})
    assert mine["rows"] == []


async def test_a_run_has_no_more_rights_than_its_person(rig: Rig, idp: Any) -> None:
    _runs(rig, idp)
    row = await rig.order()
    # A driver's run may not assign: no grant ``assign``.
    driver = await _run_assign(rig, idp, row, "u-anna", sub="u-ben", groups=["drivers"])
    assert driver.status_code == 403, driver.text
    # Nobody who could not do the work.
    stranger = await _run_assign(rig, idp, row, "u-nobody")
    assert stranger.status_code == 400, stranger.text
    assert stranger.json()["error"]["reason_codes"] == ["assignee_unknown"]


@pytest.mark.parametrize(
    ("claims", "status", "code"),
    [
        ({"azp": "papaia-me"}, 403, "caller"),  # a task source is no run
        ({"client_id": "svc-flow-orders"}, 403, "service_token"),  # a service account
        ({"groups": None}, 403, "groups_missing"),  # never the groups of an old sign-in
        ({"aud": "flow"}, 401, "audience"),
    ],
)
async def test_only_the_person_token_of_a_run_is_taken(
    rig: Rig, idp: Any, claims: dict[str, Any], status: int, code: str
) -> None:
    _runs(rig, idp)
    row = await rig.order()
    answer = await _run_assign(rig, idp, row, "u-ben", **claims)
    assert (answer.status_code, answer.json().get("code")) == (status, code)
    assert [d for d in rig.h.decisions() if d.method == "store.assign"] == []


async def test_the_shell_cannot_name_the_release_in_force(rig: Rig, idp: AssistKeys) -> None:
    """Only a run names no version; the shell sends the one it was started with."""
    _runs(rig, idp)
    answer = (await rig.h.rpc("store.query", {"table": "orders"}, version="current")).json()
    assert answer["ok"] is False and answer["error"]["code"] == "not_found"


async def test_a_run_cannot_write_down_what_it_has_seen(rig: Rig, idp: AssistKeys) -> None:
    """The class of the run is where the frame starts: above the table, nothing is written."""
    _runs(rig, idp)
    row = await rig.order()
    bearer = idp.token("u-dora", aud="papaia-studio", azp="flow-engine", groups=["dispatch"])
    answer = await rig.h.client.post(
        f"/api/v1/apps/purchase-requests/tables/orders/entries/{row}/assignment",
        headers={"Authorization": f"Bearer {bearer}"},
        json={"person": "u-ben", "data_class": "special"},
    )
    assert answer.status_code == 403, answer.text
    await rig.h.login(DRIVER_B)
    mine = await rig.ok("store.query", {"table": "orders", "where": {"_assigned": "me"}})
    assert mine["rows"] == []


async def test_the_route_is_off_without_the_channel(rig: Rig, idp: Any) -> None:
    row = await rig.order()
    answer = await _run_assign(rig, idp, row, "u-ben")
    assert answer.status_code == 404


APPROVED = {
    "state": "succeeded",
    "steps": [{"type": "approval", "output": {"decision": "approve"}}],
    "payload_view": "full",
    "notes": {"dispatch": "Rechnung geht morgen raus."},
}


async def test_the_driver_reads_the_outcome_and_notes_of_their_run(rig: Rig) -> None:
    row = await _given_to_ben(rig)
    await rig.confirm(row)
    rig.flow.view = APPROVED
    (state,) = await rig.handovers(row)
    assert state["status"] == "approved"
    assert state["decision"] == "approve"
    assert state["notes"] == {"dispatch": "Rechnung geht morgen raus."}
    assert state["mine"] is True
    reads = rig.flow.requests
    # Nobody else reads the run, its decision or its notes, not even the dispatcher;
    # Flow is not even asked for it.
    await rig.h.login(DISPATCHER)
    (state,) = await rig.handovers(row)
    assert state == {"step": "done_at", "mine": False, "at": state["at"], "status": "submitted"}
    assert rig.flow.requests == reads


async def test_the_driver_reads_the_step_their_run_waits_at(rig: Rig) -> None:
    row = await _given_to_ben(rig)
    await rig.confirm(row)
    rig.flow.view = {"waiting_step": {"id": "check", "title": "Rechnung prüfen", "kind": "form"}}
    (state,) = await rig.handovers(row)
    assert state["status"] == "waiting"
    assert state["waiting_step"] == {"title": "Rechnung prüfen", "kind": "form"}
    # The dispatcher reads that it was handed over, not where the run stands.
    await rig.h.login(DISPATCHER)
    (state,) = await rig.handovers(row)
    assert "waiting_step" not in state


async def test_without_flow_the_state_of_the_run_is_unknown_and_the_list_stays(
    rig: Rig,
    network: respx.MockRouter,  # noqa: F811
) -> None:
    row = await _given_to_ben(rig)
    await rig.confirm(row)
    network.get(url__regex=rf"{FLOW_API}/api/v1/runs/\d+").mock(
        side_effect=httpx.ConnectError("no route")
    )
    (state,) = await rig.handovers(row)
    assert (state["status"], state["mine"], state["run_id"]) == ("unknown", True, "1")
    assert "decision" in state and state["decision"] is None


async def test_after_reading_the_notes_the_driver_still_confirms_the_next_order(rig: Rig) -> None:
    first = await rig.order("Muster GmbH")
    second = await rig.order("Beispiel AG")
    await rig.give(first, "u-ben")
    await rig.give(second, "u-ben")
    await rig.h.login(DRIVER_B)
    await rig.confirm(first)
    rig.flow.view = APPROVED
    (state,) = await rig.handovers(first)
    assert state["notes"]
    # The notes raised the frame to the target's ceiling (``internal``), which the
    # driver may read: the next confirmation is no row above their clearance.
    done = await rig.confirm(second)
    assert done["count"] == 1
    assert done["handovers"][0]["status"] == "started"


@pytest.mark.parametrize("ceiling", [None, "personal"])
async def test_a_run_above_the_drivers_clearance_is_not_read_and_does_not_lock_them_out(
    rig: Rig, ceiling: str | None
) -> None:
    """Drivers at ``internal``, a target whose runs may say more: loading the list
    must not lift the frame above the driver, or every next confirmation would be
    a row they could not read back (ADR-0104)."""
    target = rig.h.control_plane.bundle["egress_targets"][0]
    if ceiling is None:
        target.pop("max_class", None)
    else:
        target["max_class"] = ceiling
    rig.h.control_plane.bundle["clearances"] = [{"groups": ["dispatch"], "max_class": "personal"}]
    rig.h.reload_bundle()
    first = await rig.order("Muster GmbH")
    second = await rig.order("Beispiel AG")
    await rig.give(first, "u-ben")
    await rig.give(second, "u-ben")
    await rig.h.login(DRIVER_B)
    assert (await rig.confirm(first))["handovers"][0]["status"] == "started"
    rig.flow.view = APPROVED
    (state,) = await rig.handovers(first)
    # Even the state of such a run counts as ``personal`` (the class of a Flow step):
    # it is not read, and the step says "handed over" as for anybody else.
    assert state == {"step": "done_at", "mine": True, "at": state["at"], "status": "submitted"}
    assert (await rig.h.label("u-ben")).data_class <= DataClass.INTERNAL
    done = await rig.confirm(second)
    assert done["count"] == 1
