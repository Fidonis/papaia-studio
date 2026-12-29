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

import pytest
import respx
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

from papaia_studio_gateway.store import AppStore, schema_name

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
    assert (state["step"], state["status"], state["mine"]) == ("done_at", "submitted", True)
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
