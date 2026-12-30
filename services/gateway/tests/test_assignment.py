"""Entries assigned to a person who confirms them (ADR-0104), against PostgreSQL.

Two drivers and a dispatcher: a driver reads what they entered and what is
assigned to them through every way rows can be read, confirms it and changes
nothing else about it.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    APP_ID,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
    without_llm,
)
from psycopg_pool import AsyncConnectionPool
from test_injection_defence import LLM_EU, LLM_LOCAL, _completion
from test_postgres import database, pool  # noqa: F401 - shared fixtures

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import StoreTable, person_ref
from papaia_studio_gateway.attachments import AttachmentRecord
from papaia_studio_gateway.dialog_text import entry_title
from papaia_studio_gateway.ifc import Label
from papaia_studio_gateway.store import (
    MAX_ASSIGNMENT_STEPS,
    MAX_TRAIL,
    AppStore,
    schema_name,
)

pytestmark = pytest.mark.postgres

DRIVER_A = default_identity(sub="u-anna", groups=frozenset({"drivers"}))
DRIVER_B = default_identity(sub="u-ben", groups=frozenset({"drivers"}))
DISPATCHER = default_identity(sub="u-dora", groups=frozenset({"dispatch"}))
CLERK = default_identity(sub="u-carl", groups=frozenset({"clerks"}))

ALL_WRITES = {"read": True, "insert": True, "update": True, "delete": True}
GRANTS = [
    {"who": {"kind": "group", "id": "drivers"}, **ALL_WRITES, "rows": "involved"},
    {"who": {"kind": "group", "id": "dispatch"}, **ALL_WRITES, "assign": True},
    {"who": {"kind": "group", "id": "clerks"}, "read": True, "update": True},
]
PEOPLE = [
    {"sub": "u-anna", "name": "Anna", "groups": ["drivers"], "may_open": True},
    {"sub": "u-ben", "name": "Ben", "groups": ["drivers"], "may_open": True},
    {"sub": "u-dora", "name": "Dora", "groups": ["dispatch"], "may_open": True},
    {"sub": "u-eve", "name": "Eve", "groups": ["visitors"], "may_open": True},
    {"sub": "u-gone", "name": "Gone", "groups": ["drivers"], "may_open": False},
]
TODAY = "2027-01-04"


def manifest(*, llm: bool = False, blind: bool = False) -> dict[str, Any]:
    document = copy.deepcopy(manifest_dict())
    if not llm:
        document = without_llm(document)
    spec = document["spec"]
    spec["store"]["tables"].append(
        {
            "name": "orders",
            "class": "internal",
            "columns": [
                {"name": "customer", "type": "text"},
                {"name": "due", "type": "date"},
                {"name": "pallets", "type": "integer"},
                {"name": "photo", "type": "attachment"},
                {"name": "accepted_at", "type": "datetime"},
                {"name": "done_at", "type": "datetime"},
                {"name": "proof", "type": "attachment"},
            ],
            "assignment": {"confirm": ["accepted_at", "done_at", "proof"]},
            "grants": GRANTS,
        }
    )
    if blind:  # clerks change what they may not read
        blind_clerks = {"who": {"kind": "group", "id": "clerks"}, "update": True}
        spec["store"]["tables"][-1]["grants"] = [*GRANTS[:2], blind_clerks]
    next(p for p in spec["permissions"] if p["kind"] == "store")["tables"].append("orders")
    spec["permissions"].append({"kind": "media", "capture": ["photo"], "class": "internal"})
    if not any(p["kind"] == "export" for p in spec["permissions"]):
        spec["permissions"].append({"kind": "export", "formats": ["csv"]})
    return document


def ref(sub: str) -> str:
    return person_ref(TENANT, APP_ID, sub)


@dataclass
class Rig:
    h: Harness
    cp: FakeControlPlane
    pool: AsyncConnectionPool[Any]

    async def ok(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body = (await self.h.rpc(method, params)).json()
        assert body["ok"] is True, body
        result: dict[str, Any] = body["result"]
        return result

    async def refused(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body = (await self.h.rpc(method, params)).json()
        assert body["ok"] is False, body
        error: dict[str, Any] = body["error"]
        return error

    async def order(self, customer: str = "Muster GmbH", **values: Any) -> str:
        row = {"customer": customer, "due": TODAY, "pallets": 3, **values}
        answer = await self.ok("store.insert", {"table": "orders", "rows": [row]})
        return str(answer["ids"][0])

    async def give(self, row: str, sub: str | None) -> dict[str, Any]:
        target = None if sub is None else ref(sub)
        return await self.ok("store.assign", {"table": "orders", "id": row, "assignee": target})

    async def customers(self, where: dict[str, Any] | None = None) -> list[str]:
        params = {"table": "orders"} | ({} if where is None else {"where": where})
        return sorted(r["customer"] for r in (await self.ok("store.query", params))["rows"])

    async def update(self, row: str, **values: Any) -> int:
        params = {"table": "orders", "where": {"id": row}, "set": values}
        return int((await self.ok("store.update", params))["count"])

    async def entry(self, row: str) -> dict[str, Any]:
        items = (await self.ok("store.assignments", {"table": "orders", "ids": [row]}))["items"]
        assert len(items) == 1
        item: dict[str, Any] = items[0]
        return item

    async def photo(self, sub: str) -> str:
        """A photo of this person in the app's store of attachments."""
        attachments = self.h.gateway.rpc.attachments
        assert attachments is not None
        photo = str(uuid.uuid4())
        await attachments.put(
            AttachmentRecord(
                id=photo,
                tenant=TENANT,
                app_id=APP_ID,
                release_id="r1",
                owner_sub=sub,
                mime="image/jpeg",
                size_bytes=3,
                width=1,
                height=1,
                label=Label(DataClass.INTERNAL),
                data=b"\xff\xd8\xff",
                created_at=datetime.now(UTC),
            )
        )
        return photo


@pytest.fixture
async def rig(
    pool: AsyncConnectionPool[Any],  # noqa: F811
    request: pytest.FixtureRequest,
) -> AsyncIterator[Rig]:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest(**getattr(request, "param", {}))))
    cp.people = PEOPLE
    h = build_harness(cp, store=AppStore(pool))
    await h.gateway.state.poll_once()
    yield Rig(h, cp, pool)
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def test_a_driver_reads_own_and_assigned_orders_in_every_way(rig: Rig) -> None:
    await rig.h.login(DRIVER_A)
    await rig.order("Anna's own", pallets=1)
    await rig.h.login(DISPATCHER)
    for_ben = await rig.order("For Ben", pallets=10, photo=await rig.photo("u-dora"))
    await rig.order("Nobody's", pallets=100)
    await rig.give(for_ben, "u-ben")
    assert await rig.customers() == ["Anna's own", "For Ben", "Nobody's"]

    async def seen(identity: Any) -> tuple[list[str], Any, str]:
        await rig.h.login(identity)
        figures = await rig.ok(
            "store.aggregate", {"table": "orders", "queries": [{"column": "pallets"}]}
        )
        export = await rig.h.rpc("export.create", {"table": "orders", "format": "csv"})
        assert export.status_code == 200
        return await rig.customers(), figures["results"][0]["total"], export.text

    names, total, _ = await seen(DRIVER_A)
    assert (names, total["rows"], total["sum"]) == (["Anna's own"], 1, 1)
    names, total, _ = await seen(DRIVER_B)
    assert (names, total["rows"], total["sum"]) == (["For Ben"], 1, 10)
    names, total, _ = await seen(DISPATCHER)
    assert (len(names), total["rows"], total["sum"]) == (3, 3, 111)


async def test_the_photo_of_an_assigned_order_is_the_drivers_to_see_and_nobody_elses(
    rig: Rig,
) -> None:
    await rig.h.login(DISPATCHER)
    photo = await rig.photo("u-dora")
    row = await rig.order(photo=photo)
    await rig.h.login(DRIVER_B)
    assert not (await rig.h.rpc("media.read", {"attachment_id": photo})).json()["ok"]
    await rig.h.login(DISPATCHER)
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_B)
    assert (await rig.h.rpc("media.read", {"attachment_id": photo})).json()["ok"]
    await rig.h.login(DRIVER_A)
    assert not (await rig.h.rpc("media.read", {"attachment_id": photo})).json()["ok"]


async def test_the_driver_confirms_and_changes_nothing_else(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_B)
    assert await rig.update(row, accepted_at="2027-01-04T07:10:00Z") == 1
    proof = await rig.photo("u-ben")
    assert await rig.update(row, done_at="2027-01-04T11:00:00Z", proof=proof) == 1
    assert await rig.update(row, pallets=1) == 0
    assert await rig.update(row, done_at=None, customer="Other") == 0
    gone = await rig.ok("store.delete", {"table": "orders", "where": {"id": row}})
    assert gone["count"] == 0
    # the other driver reaches it in no way, not even to confirm it
    await rig.h.login(DRIVER_A)
    assert await rig.update(row, accepted_at=None) == 0
    items = await rig.ok("store.assignments", {"table": "orders", "ids": [row]})
    assert items["items"] == []
    # the dispatcher sees the photo of the proof through the order
    await rig.h.login(DISPATCHER)
    assert (await rig.h.rpc("media.read", {"attachment_id": proof})).json()["ok"]


async def test_an_own_order_is_fixed_while_it_is_assigned(rig: Rig) -> None:
    await rig.h.login(DRIVER_A)
    row = await rig.order()
    assert await rig.update(row, pallets=4) == 1
    await rig.h.login(DISPATCHER)
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_A)
    assert await rig.customers() == ["Muster GmbH"]  # still theirs to read
    assert await rig.update(row, pallets=5) == 0
    assert await rig.update(row, accepted_at="2027-01-04T07:10:00Z") == 0
    assert (await rig.ok("store.delete", {"table": "orders", "where": {"id": row}}))["count"] == 0
    await rig.h.login(DISPATCHER)
    await rig.give(row, "u-anna")  # to the person who entered it: the same rule
    await rig.h.login(DRIVER_A)
    assert await rig.update(row, pallets=5) == 0
    assert await rig.update(row, accepted_at="2027-01-04T07:10:00Z") == 1
    await rig.h.login(DISPATCHER)
    await rig.give(row, None)
    await rig.h.login(DRIVER_A)
    assert await rig.update(row, pallets=5) == 1


async def test_only_the_right_to_assign_assigns(rig: Rig) -> None:
    await rig.h.login(DRIVER_A)
    row = await rig.order()
    params = {"table": "orders", "id": row, "assignee": ref("u-anna")}
    for identity in (DRIVER_A, CLERK):  # reading and changing every row is not enough
        await rig.h.login(identity)
        assert (await rig.refused("store.assign", params))["code"] == "forbidden_or_not_found"
        await rig.refused("store.assignees", {"table": "orders"})
    # the assignment is no column: no write names it
    await rig.h.login(DRIVER_A)
    for column in ("_assignee_sub", "_trail", "_assigned", "_owner_sub"):
        bad = {"customer": "x", column: "u-anna"}
        assert (await rig.refused("store.insert", {"table": "orders", "rows": [bad]}))[
            "code"
        ] == "invalid_params"
        change = {"table": "orders", "where": {"id": row}, "set": {column: "u-anna"}}
        assert (await rig.refused("store.update", change))["code"] == "invalid_params"


async def test_the_assignee_is_a_person_of_the_directory_who_can_do_it(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    listed = await rig.ok("store.assignees", {"table": "orders"})
    assert [p["name"] for p in listed["people"]] == ["Anna", "Ben", "Dora"]
    assert "u-anna" not in str(listed)
    found = await rig.ok("store.assignees", {"table": "orders", "search": "be"})
    assert found["people"] == [{"ref": ref("u-ben"), "name": "Ben"}]
    for wrong in (ref("u-eve"), ref("u-gone"), ref("u-nobody"), str(uuid.uuid4())):
        error = await rig.refused("store.assign", {"table": "orders", "id": row, "assignee": wrong})
        assert error["message_key"] == "gateway.assignee_unknown"
    for text in ("Ben", "u-ben"):
        await rig.refused("store.assign", {"table": "orders", "id": row, "assignee": text})
    assert (await rig.entry(row))["assignee"] is None


async def test_the_trail_says_who_did_what_when_and_names_only_for_the_dispatcher(
    rig: Rig,
) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    start = datetime.now(UTC)
    await rig.give(row, "u-ben")
    await rig.give(row, "u-ben")  # said twice, done once
    await rig.h.login(DRIVER_B)
    await rig.update(row, accepted_at="2027-01-04T07:10:00Z")
    mine = await rig.entry(row)
    assert mine["assignee"] == {"me": True}
    assert [(s["kind"], s["by"]) for s in mine["steps"]] == [
        ("assigned", {"me": False}),
        ("confirmed", {"me": True}),
    ]
    await rig.h.login(DISPATCHER)
    await rig.update(row, pallets=7)
    full = await rig.entry(row)
    assert (full["assignee"]["name"], full["created_by"]["name"]) == ("Ben", "Dora")
    steps = full["steps"]
    assert [(s["kind"], s["by"]["name"]) for s in steps] == [
        ("assigned", "Dora"),
        ("confirmed", "Ben"),
        ("changed", "Dora"),
    ]
    assert steps[0]["to"]["name"] == "Ben"
    assert steps[1]["columns"] == ["accepted_at"]
    assert all(datetime.fromisoformat(s["at"]) >= start.replace(microsecond=0) for s in steps)
    assert "u-ben" not in str(full)


async def test_a_new_driver_starts_without_the_confirmation_of_the_last(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_B)
    await rig.update(row, accepted_at="2027-01-04T07:10:00Z")
    await rig.h.login(DISPATCHER)
    await rig.give(row, "u-anna")
    rows = (await rig.ok("store.query", {"table": "orders"}))["rows"]
    assert rows[0]["accepted_at"] is None
    kinds = [s["kind"] for s in (await rig.entry(row))["steps"]]
    assert kinds == ["assigned", "confirmed", "assigned"]
    await rig.h.login(DRIVER_B)
    assert await rig.customers() == []


async def test_the_filter_by_assignment(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    first, second = await rig.order("One"), await rig.order("Two", due="2027-01-05")
    await rig.order("Three")
    await rig.give(first, "u-ben")
    await rig.give(second, "u-ben")
    assert await rig.customers({"_assigned": "nobody"}) == ["Three"]
    assert await rig.customers({"_assigned": "somebody"}) == ["One", "Two"]
    assert await rig.customers({"_assigned": "me"}) == []
    await rig.h.login(DRIVER_B)
    await rig.order("Own")
    assert await rig.customers({"_assigned": "me"}) == ["One", "Two"]
    assert await rig.customers({"_assigned": "me", "due": TODAY}) == ["One"]
    for wrong in ("u-ben", {"eq": "u-ben"}, None, ["me"]):
        params = {"table": "orders", "where": {"_assigned": wrong}}
        assert (await rig.refused("store.query", params))["code"] == "invalid_params"
    await rig.refused("store.query", {"table": "vermerke", "where": {"_assigned": "me"}})


async def test_the_database_itself_hides_the_rows_of_others(rig: Rig) -> None:
    """The row policies hold without any condition in the statement."""
    await rig.h.login(DISPATCHER)
    row = await rig.order("For Ben")
    await rig.order("Nobody's")
    await rig.give(row, "u-ben")
    schema = schema_name(APP_ID)
    async with rig.pool.connection() as conn, conn.transaction():
        await conn.execute(
            "DO $$ BEGIN CREATE ROLE dro_reader NOLOGIN; EXCEPTION "
            "WHEN duplicate_object THEN NULL; END $$"
        )
        await conn.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO dro_reader')
        await conn.execute(f'GRANT SELECT ON "{schema}".orders TO dro_reader')
        await conn.execute("SET LOCAL ROLE dro_reader")

        async def visible(owner: str, assignee: str) -> int:
            await conn.execute(
                "SELECT set_config('papaia.owner_sub', %s, true), "
                "set_config('papaia.assignee_sub', %s, true)",
                (owner, assignee),
            )
            result = await conn.execute(
                f'SELECT count(*) FROM "{schema}".orders'  # noqa: S608 - test
            )
            found = await result.fetchone()
            assert found is not None
            return int(found[0])

        assert await visible("u-ben", "u-ben") == 1
        assert await visible("u-ben", "") == 0
        assert await visible("u-anna", "u-anna") == 0


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_an_assignment_after_a_model_answer_waits_for_the_person(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    await rig.ok("store.query", {"table": "orders"})  # may hold stored model answers
    params = {"table": "orders", "id": row, "assignee": ref("u-ben")}
    error = await rig.refused("store.assign", params)
    token = error["confirmation"]["token"] if "confirmation" in error else None
    assert token, error
    done = (await rig.h.rpc("store.assign", params, confirm=token)).json()
    assert done["ok"] is True, done


async def test_a_table_from_before_gets_columns_and_policy(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    schema = schema_name(APP_ID)
    async with rig.pool.connection() as conn:
        await conn.execute(f'DROP POLICY papaia_assigned_rows ON "{schema}".orders')
        await conn.execute(
            f'ALTER TABLE "{schema}".orders DROP COLUMN _assignee_sub, DROP COLUMN _trail'
        )
    rig.h.gateway.rpc._store = AppStore(rig.pool)  # noqa: SLF001 - a restarted gateway
    assert (await rig.entry(row))["assignee"] is None
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_B)
    assert await rig.customers() == ["Muster GmbH"]


async def test_the_trail_keeps_the_last_steps_and_every_assignment(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    await rig.give(row, "u-anna")
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_B)
    for _ in range(MAX_TRAIL + 1):
        await rig.update(row, accepted_at="2027-01-04T07:10:00Z")
    await rig.h.login(DISPATCHER)
    steps = (await rig.entry(row))["steps"]
    assert [s["kind"] for s in steps[:2]] == ["assigned", "assigned"]
    assert [s["to"]["name"] for s in steps[:2]] == ["Anna", "Ben"]
    assert len([s for s in steps if s["kind"] == "confirmed"]) == MAX_TRAIL


async def test_a_choice_never_tells_the_driver_what_the_dispatcher_saw(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    await rig.h.raise_label(DataClass.CONFIDENTIAL, sub="u-dora")
    params = {"table": "orders", "id": row, "assignee": ref("u-ben")}
    error = await rig.refused("store.assign", params)
    assert error["message_key"] == "gateway.ifc_store_write_down"


async def test_an_entry_from_before_the_assignment_can_be_given_and_confirmed(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    async with rig.pool.connection() as conn:
        await conn.execute(
            f"UPDATE \"{schema_name(APP_ID)}\".orders SET _label = 'public'"  # noqa: S608 - test
        )
    await rig.ok("store.assignees", {"table": "orders"})  # the frame now counts as internal
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_B)
    assert await rig.update(row, done_at="2027-01-04T11:00:00Z", proof=await rig.photo("u-ben"))


async def test_an_app_learns_what_the_person_may_do_to_leave_out_what_is_of_no_use(
    rig: Rig,
) -> None:
    rights = {}
    for identity in (DRIVER_A, DISPATCHER, CLERK):
        await rig.h.login(identity)
        rights[identity.sub] = (await rig.ok("app.info", {}))["tables"]["orders"]
    assert rights == {
        "u-anna": ["read", "insert", "update", "delete"],
        "u-dora": ["read", "insert", "update", "delete", "assign"],
        "u-carl": ["read", "update"],
    }


# ------------------------------------------------- what the shell's dialog calls things

LABELS = {
    "tables": {
        "orders": {
            "label": "Fahraufträge",
            "columns": {"customer": "Kunde", "accepted_at": "Angenommen am", "pallets": "Paletten"},
        }
    },
    "values": {"customer": {"vip": "Stammkunde"}},
}


async def _label(rig: Rig) -> None:
    """The release with the labels of its screens, as the control plane sends them."""
    for key, doc in rig.cp.releases.items():
        rig.cp.releases[key] = {**doc, "labels": LABELS}


async def _after_a_model_answer(rig: Rig) -> None:
    message = {"model": "default", "messages": [{"role": "user", "content": "x"}]}
    with respx.mock(assert_all_called=False) as router:
        for url in (LLM_EU, LLM_LOCAL):
            router.post(url).mock(return_value=httpx.Response(200, json=_completion("Fine")))
        await rig.ok("llm.chat", message)


async def _card(rig: Rig, method: str, params: dict[str, Any]) -> dict[str, Any]:
    error = await rig.refused(method, params)
    assert error["code"] == "confirmation_required", error
    card: dict[str, Any] = error["confirmation"]
    return card


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_the_dialog_names_order_and_person(rig: Rig) -> None:
    await _label(rig)
    await rig.h.login(DISPATCHER)
    row = await rig.order("Musterbau")
    await _after_a_model_answer(rig)
    # Whatever the app says about the entry beside the call is not taken.
    params = {"table": "orders", "id": row, "assignee": ref("u-anna")}
    card = await _card(rig, "store.assign", params)
    assert (card["connection"], card["object_title"], card["object"]) == (
        "Fahraufträge",
        "Musterbau",
        row,
    )
    assert card["details"] == [{"name": "assignee", "value": "Anna", "kind": "assignee"}]
    assert (await rig.refused("store.assign", {**params, "title": "Other"}))["code"] == (
        "invalid_params"
    )
    back = await _card(rig, "store.assign", {**params, "assignee": None})
    assert back["details"] == [{"name": "assignee", "value": "", "kind": "unassigned"}]


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_the_title_is_the_stored_one_not_the_one_the_app_writes(rig: Rig) -> None:
    await _label(rig)
    await rig.h.login(DISPATCHER)
    row = await rig.order("Stored\u202e name\n\x07" + "x" * 300)
    await _after_a_model_answer(rig)
    change = {"table": "orders", "where": {"id": row}, "set": {"customer": "vip"}}
    card = await _card(rig, "store.update", change)
    title = card["object_title"]
    assert title.startswith("Stored name x")
    assert len(title) == 120
    assert title.isprintable()
    assert card["details"] == [
        {"name": "customer", "value": "vip", "label": "Kunde", "text": "Stammkunde"}
    ]
    # A changed entry behind the same id needs another yes.
    async with rig.pool.connection() as conn:
        await conn.execute(
            f'UPDATE "{schema_name(APP_ID)}".orders SET customer = %s',  # noqa: S608 - test
            ("Someone else",),
        )
    late = (await rig.h.rpc("store.update", change, confirm=card["token"])).json()
    assert late["error"]["reason_codes"] == ["confirmation_invalid"]


@pytest.mark.parametrize("rig", [{"llm": True, "blind": True}], indirect=True)
async def test_an_entry_the_person_may_not_read_has_no_title(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order("Secret customer")
    await rig.h.login(CLERK)
    await _after_a_model_answer(rig)
    params = {"table": "orders", "where": {"id": row}, "set": {"pallets": 4}}
    refusal = await rig.refused("store.update", params)
    assert refusal["confirmation"]["object"] == row
    assert refusal["confirmation"]["object_title"] is None
    assert "Secret" not in json.dumps(refusal)


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_a_foreign_entry_shows_a_driver_nothing(rig: Rig) -> None:
    await rig.h.login(DISPATCHER)
    row = await rig.order("Secret customer")
    await rig.give(row, "u-ben")
    await rig.h.login(DRIVER_A)
    await _after_a_model_answer(rig)
    params = {"table": "orders", "where": {"id": row}, "set": {"accepted_at": f"{TODAY}T07:10:00Z"}}
    refusal = await rig.refused("store.update", params)
    assert refusal["confirmation"]["object_title"] is None
    assert "Secret" not in json.dumps(refusal)


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_the_dialog_of_a_confirmation_uses_the_labels(rig: Rig) -> None:
    await _label(rig)
    await rig.h.login(DISPATCHER)
    row = await rig.order("Musterbau")
    await rig.give(row, "u-anna")
    await rig.h.login(DRIVER_A)
    await _after_a_model_answer(rig)
    at = f"{TODAY}T07:10:00Z"
    params = {"table": "orders", "where": {"id": row}, "set": {"accepted_at": at}}
    card = await _card(rig, "store.update", params)
    assert (card["connection"], card["object_title"]) == ("Fahraufträge", "Musterbau")
    assert card["details"] == [
        {"name": "accepted_at", "value": at, "label": "Angenommen am", "kind": "datetime"}
    ]
    several = await _card(rig, "store.delete", {"table": "orders", "where": {"pallets": 3}})
    # A label could imitate a condition ("id=42, customer"); the name of a column cannot.
    assert several["object"] == "pallets=3"


def test_a_column_above_the_clearance_is_never_part_of_a_title() -> None:
    table = StoreTable.model_validate(
        {
            "name": "orders",
            "columns": [
                {"name": "driver", "type": "text", "personal": True},
                {"name": "margin", "type": "text", "class": "confidential"},
                {"name": "number", "type": "integer"},
                {"name": "customer", "type": "text"},
                {"name": "place", "type": "text"},
                {"name": "goods", "type": "text"},
            ],
        }
    )
    row = {"driver": "D", "margin": "M", "number": 1, "customer": " ", "place": "P", "goods": "G"}
    assert entry_title(table, row, DataClass.INTERNAL) == "P · G"
    assert entry_title(table, {"driver": "D", "margin": "M"}, DataClass.INTERNAL) is None


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_two_people_with_one_name_can_be_told_apart(rig: Rig) -> None:
    """With nothing but what an app may see anyway: a part of the reference."""
    twins = {"u-anna", "u-ben", "u-eve"}  # Eve may not take an entry
    rig.cp.people = [{**p, "name": "Kim Muster"} if p["sub"] in twins else p for p in PEOPLE]
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    listed = (await rig.ok("store.assignees", {"table": "orders"}))["people"]
    names = {p["ref"]: p["name"] for p in listed}
    assert names == {
        ref("u-anna"): f"Kim Muster ({ref('u-anna')[:6]})",
        ref("u-ben"): f"Kim Muster ({ref('u-ben')[:6]})",
        ref("u-dora"): "Dora",
    }
    await _after_a_model_answer(rig)
    for sub in ("u-anna", "u-ben"):
        params = {"table": "orders", "id": row, "assignee": ref(sub)}
        card = await _card(rig, "store.assign", params)
        assert [d["value"] for d in card["details"]] == [names[ref(sub)]]


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_one_name_among_people_who_can_take_the_entry_stays_as_it_is(rig: Rig) -> None:
    rig.cp.people = [{**p, "name": "Kim"} if p["sub"] in {"u-anna", "u-eve"} else p for p in PEOPLE]
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    await _after_a_model_answer(rig)
    card = await _card(
        rig, "store.assign", {"table": "orders", "id": row, "assignee": ref("u-anna")}
    )
    assert [d["value"] for d in card["details"]] == ["Kim"]


async def test_an_entry_can_be_assigned_often_but_not_without_end(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Assignments are never dropped from the trail, so there is an end to them."""
    monkeypatch.setattr("papaia_studio_gateway.store.MAX_ASSIGNMENT_STEPS", 4)
    await rig.h.login(DISPATCHER)
    row = await rig.order()
    for sub in ("u-anna", "u-ben", None, "u-anna"):
        assert (await rig.give(row, sub))["count"] == 1
    params = {"table": "orders", "id": row, "assignee": ref("u-ben")}
    error = await rig.refused("store.assign", params)
    assert error["message_key"] == "gateway.assignment_limit"
    # Nothing of the history is lost, the entry stays with its person ...
    entry = await rig.entry(row)
    assert (len(entry["steps"]), entry["assignee"]["ref"]) == (4, ref("u-anna"))
    # ... who still confirms it, and it can always be taken back.
    assert (await rig.give(row, None))["count"] == 1
    assert (await rig.refused("store.assign", params))["message_key"] == "gateway.assignment_limit"
    other = await rig.order()
    assert (await rig.give(other, "u-ben"))["count"] == 1


def test_the_limit_of_assignments_is_far_above_daily_use() -> None:
    assert MAX_ASSIGNMENT_STEPS >= 500


def test_assigning_an_entry_writes_an_audit_line() -> None:
    """An assignment is a write on the row and leaves a ``papaia.audit/1`` line (ADR-0081)."""
    from papaia_studio_gateway.rpc import _STORE_EFFECTS  # noqa: PLC0415

    assert _STORE_EFFECTS["store.assign"] == "write"
