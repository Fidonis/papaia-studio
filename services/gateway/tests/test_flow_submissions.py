"""One entry of an app table as one start of a Flow process (ADR-0104).

Against PostgreSQL, with a stand-in for Flow that keeps keys like Flow does:
the first request with a key starts a run, a repeat of the same key and body
gets the first answer, a failed request leaves no key behind.
"""

from __future__ import annotations

import asyncio
import copy
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from test_injection_defence import LLM_EU, LLM_LOCAL, _completion
from test_postgres import database, pool  # noqa: F401 - shared fixtures

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.attachments import AttachmentRecord
from papaia_studio_gateway.ifc import Label
from papaia_studio_gateway.store import AppStore, schema_name
from papaia_studio_gateway.submissions import FlowMark

pytestmark = pytest.mark.postgres

FLOW_API = "http://flow-api.internal:8080"
TOKEN_ENDPOINT = "https://idp.example.com/token"
TARGET = "driver-orders"

DRIVER_A = default_identity(sub="u-anna", groups=frozenset({"drivers"}))
DRIVER_B = default_identity(sub="u-ben", groups=frozenset({"drivers"}))
DISPATCHER = default_identity(sub="u-dora", groups=frozenset({"dispatch"}))

GRANTS = [
    {
        "who": {"kind": "group", "id": "drivers", "label": "Drivers"},
        "read": True,
        "insert": True,
        "update": True,
        "delete": True,
        "rows": "own",
    },
    {"who": {"kind": "group", "id": "dispatch", "label": "Dispatch"}, "read": True},
]


@dataclass
class FlowDouble:
    """Flow's start route with its key handling, and switches for every failure."""

    runs: dict[str, dict[str, Any]] = field(default_factory=dict)
    keys: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    #: ``lost``: starts the run, the answer never arrives; ``down``: no connection;
    #: ``error``: 502 before anything ran; any other value: a code of Flow with 4xx.
    mode: str = "ok"
    requests: int = 0
    status: str = "waiting"
    #: More of Flow's run view, for every run: decided steps, notes, ``payload_view``.
    view: dict[str, Any] = field(default_factory=dict)

    def start(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.mode == "down":
            raise httpx.ConnectError("no route")
        if self.mode == "error":
            return httpx.Response(502)
        if self.mode == "invalid":
            return httpx.Response(
                422,
                json={
                    "code": "FLOW-RUN-INPUT-INVALID",
                    "errors": [{"field": "customer", "rule": "length", "max": 3}],
                },
            )
        if self.mode == "forbidden":
            return httpx.Response(403, json={"code": "FLOW-API-FORBIDDEN"})
        person = claims_of(request.headers["authorization"].removeprefix("Bearer "))["sub"]
        key = (person, request.headers["idempotency-key"])
        # Flow compares the parsed request, not its bytes.
        body = json.dumps(json.loads(request.content), sort_keys=True)
        known = self.keys.get(key)
        if known is None:
            number = str(len(self.runs) + 1)
            self.runs[number] = {"by": person, "input": json.loads(body)["input"]}
            self.keys[key] = (body, number)
        elif known[0] != body:
            return httpx.Response(409, json={"code": "FLOW-API-IDEMPOTENCY-KEY-REUSED"})
        if self.mode == "lost":
            raise httpx.ReadTimeout("answer lost")
        return httpx.Response(201, json={"run_id": self.keys[key][1], "state": "running"})

    def read(self, request: httpx.Request) -> httpx.Response:
        number = request.url.path.rsplit("/", 1)[-1]
        run = self.runs[number]
        return httpx.Response(
            200,
            json={
                "run_id": int(number),
                "workflow": "driver-order",
                "state": self.status,
                "started_by": run["by"],
                **self.view,
            },
        )


def orders_manifest(*, llm: bool = False, offline: bool = False) -> dict[str, Any]:
    manifest = copy.deepcopy(manifest_dict())
    if not llm:
        manifest = without_llm(manifest)
    spec = manifest["spec"]
    spec["store"]["tables"].append(
        {
            "name": "orders",
            "class": "internal",
            "columns": [
                {"name": "customer", "type": "text"},
                {"name": "due", "type": "date"},
                {"name": "pallets", "type": "integer"},
                {"name": "weight", "type": "decimal"},
                {"name": "dangerous", "type": "boolean"},
                {"name": "photo", "type": "attachment"},
            ],
            "grants": GRANTS,
        }
    )
    next(p for p in spec["permissions"] if p["kind"] == "store")["tables"].append("orders")
    spec["permissions"] += [
        {"kind": "egress", "channel": "flow", "targets": [TARGET]},
        {"kind": "media", "capture": ["photo"], "class": "internal"},
    ]
    if offline:
        spec["offline"] = {"tables": ["orders"]}
    return manifest


def control_plane(manifest: dict[str, Any], *, target: bool = True) -> FakeControlPlane:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest))
    cp.bundle["connectors"].append(
        {
            "id": "flow",
            "url": f"{FLOW_API}/mcp",
            "auth_mode": "token_exchange",
            "token_exchange": {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
                "audience": "flow",
            },
            "tools": [],
        }
    )
    if target:
        cp.bundle["egress_targets"] = [
            {
                "channel": "flow",
                "target": TARGET,
                "url": FLOW_API,
                "connector": "flow",
                "workflow": "driver-order",
                "mode": "start",
                "max_class": "internal",
            }
        ]
    return cp


@dataclass
class Rig:
    h: Harness
    flow: FlowDouble
    pool: AsyncConnectionPool[Any]

    async def ok(self, method: str, params: dict[str, Any], **extra: Any) -> dict[str, Any]:
        body = (await self.h.rpc(method, params, **extra)).json()
        assert body["ok"] is True, body
        result: dict[str, Any] = body["result"]
        return result

    async def order(self, *, key: str | None = None, **values: Any) -> dict[str, Any]:
        return await self.ok("store.insert", order(key=key, **values))

    async def marks(self) -> list[dict[str, Any] | None]:
        schema = schema_name(APP_ID)
        async with self.pool.connection() as conn:
            result = await conn.execute(
                f'SELECT _flow FROM "{schema}".orders ORDER BY _created_at'  # noqa: S608 - test
            )
            return [row[0] for row in await result.fetchall()]

    async def rewrite_mark(self, **changes: Any) -> None:
        """Move the only row's mark, as time would."""
        (mark,) = await self.marks()
        assert mark is not None
        schema = schema_name(APP_ID)
        async with self.pool.connection() as conn:
            await conn.execute(
                f'UPDATE "{schema}".orders SET _flow = %s',  # noqa: S608 - test
                (Jsonb(mark | changes),),
            )


FIELDS = {
    "customer": "customer",
    "due_on": "due",
    "pallets": "pallets",
    "weight": "weight",
    "dangerous": "dangerous",
}


def process(**extra: Any) -> dict[str, Any]:
    return {
        "target": TARGET,
        "fields": FIELDS,
        "link": {"field": "order", "screen": "orders"},
    } | extra


def order(*, key: str | None = None, **values: Any) -> dict[str, Any]:
    row = {"customer": "Muster GmbH", "due": "2027-01-04", "pallets": 3, "dangerous": True}
    return {
        "table": "orders",
        "rows": [row | values],
        "process": process(key=key or str(uuid.uuid4())),
    }


async def _rig(
    pool: AsyncConnectionPool[Any],  # noqa: F811
    manifest: dict[str, Any],
    *,
    target: bool = True,
) -> Rig:
    h = build_harness(
        control_plane(manifest, target=target), store=AppStore(pool), egress_enabled=True
    )
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    await h.gateway.state.poll_once()
    return Rig(h, FlowDouble(), pool)


@pytest.fixture
def network() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        for url in (LLM_EU, LLM_LOCAL):
            router.post(url).mock(return_value=httpx.Response(200, json=_completion("Fine")))
        yield router


@pytest.fixture
async def rig(
    pool: AsyncConnectionPool[Any],  # noqa: F811
    network: respx.MockRouter,
    request: pytest.FixtureRequest,
) -> AsyncIterator[Rig]:
    options = dict(getattr(request, "param", {}))
    target = options.pop("target", True)
    rig = await _rig(pool, orders_manifest(**options), target=target)
    network.post(f"{FLOW_API}/api/v1/runs").mock(side_effect=rig.flow.start)
    network.get(url__regex=rf"{FLOW_API}/api/v1/runs/\d+").mock(side_effect=rig.flow.read)
    await rig.h.login(DRIVER_A)
    yield rig
    await rig.h.client.aclose()
    for closer in rig.h.gateway.closers:
        await closer()


async def _entries(rig: Rig, *ids: str) -> list[dict[str, Any]]:
    answer = await rig.ok("flow.entries", {"target": TARGET, "table": "orders", "ids": list(ids)})
    items: list[dict[str, Any]] = answer["items"]
    return items


# ----------------------------------------------------------------- the way it goes


async def test_one_step_saves_the_order_and_starts_the_process(rig: Rig) -> None:
    result = await rig.order(weight="12.50")
    (row_id,) = result["ids"]
    assert result["process"] == {"status": "started", "run_id": "1"}
    # What runs is what was saved, in the types of Flow, with a link instead of a photo.
    assert rig.flow.runs["1"] == {
        "by": "u-anna",
        "input": {
            "customer": "Muster GmbH",
            "due_on": "2027-01-04",
            "pallets": 3,
            "weight": 12.5,
            "dangerous": True,
            "order": f"https://tools.example.com/a/purchase-requests/orders/{row_id}",
        },
    }
    (item,) = await _entries(rig, row_id)
    assert (item["status"], item["run_id"], item["own"]) == ("waiting", "1", True)
    # The saved mark holds no second copy of the order once the run is known.
    (mark,) = await rig.marks()
    assert mark is not None and mark["state"] == "started" and "input" not in mark
    # The app never sees the system column.
    (row,) = (await rig.ok("store.query", {"table": "orders"}))["rows"]
    assert "_flow" not in row
    # Two decisions: the entry and the start, each with its own scope.
    scopes = [d.scope for d in rig.h.decisions() if d.method in {"store.insert", "flow.submit"}]
    assert scopes == ["egress:flow/driver-orders", "store:orders"]


async def test_the_app_cannot_choose_what_runs_in_flow(rig: Rig) -> None:
    """The input comes from the stored row; unknown columns and photos are refused."""
    for fields, message in (({"customer": "salary"}, "salary"), ({"photo": "photo"}, "photo")):
        params = order()
        params["process"]["fields"] = fields
        result = await rig.ok("store.insert", params)
        assert result["process"]["status"] == "open", message
        assert result["process"]["code"] == "invalid_params"
    assert rig.flow.requests == 0
    params = order() | {"rows": [{"customer": "A"}, {"customer": "B"}]}
    assert (await rig.h.rpc("store.insert", params)).json()["error"]["code"] == "invalid_params"


# ------------------------------------------------------------- saved, but not started


@pytest.mark.parametrize(
    ("mode", "code"),
    [("down", "unavailable"), ("invalid", "invalid_params"), ("forbidden", "downstream_denied")],
)
async def test_an_order_flow_did_not_take_is_kept_and_can_be_handed_over_later(
    rig: Rig, mode: str, code: str
) -> None:
    rig.flow.mode = mode
    result = await rig.order()
    (row_id,) = result["ids"]
    assert (result["process"]["status"], result["process"]["code"]) == ("open", code)
    if mode == "invalid":
        assert result["process"]["fields"] == [{"field": "customer", "rule": "length", "max": 3}]
    assert [i["status"] for i in await _entries(rig, row_id)] == ["open"]
    rig.flow.mode = "ok"
    # The corrected entry is what goes to Flow now.
    await rig.ok(
        "store.update", {"table": "orders", "where": {"id": row_id}, "set": {"customer": "Neu"}}
    )
    again = await rig.ok("flow.submit", process(table="orders", id=row_id))
    assert again == {"status": "started", "run_id": "1"}
    assert [r["input"]["customer"] for r in rig.flow.runs.values()] == ["Neu"]


@pytest.mark.parametrize("rig", [{"target": False}], indirect=True)
async def test_without_a_target_the_order_is_saved_and_waits(rig: Rig) -> None:
    """The starter works before anybody enabled a process (ADR-0104)."""
    result = await rig.order()
    (row_id,) = result["ids"]
    assert result["process"]["status"] == "open"
    assert result["process"]["message_key"] == "gateway.flow_target_missing"
    assert [i["status"] for i in await _entries(rig, row_id)] == ["open"]
    assert rig.flow.requests == 0


# ----------------------------------------------------------- started, but answer lost


async def test_a_lost_answer_of_flow_never_starts_a_second_run(rig: Rig) -> None:
    rig.flow.mode = "lost"
    result = await rig.order()
    (row_id,) = result["ids"]
    assert result["process"] == {"status": "unclear", "repeatable": True}
    assert len(rig.flow.runs) == 1
    (item,) = await _entries(rig, row_id)
    assert (item["status"], item["repeatable"]) == ("unclear", True)

    submit = process(table="orders", id=row_id)
    # Right behind the first attempt nothing is sent: it may still be under way.
    before = rig.flow.requests
    assert (await rig.ok("flow.submit", submit))["status"] == "unclear"
    assert rig.flow.requests == before

    await rig.rewrite_mark(at=(datetime.now(UTC) - timedelta(minutes=2)).isoformat())
    # Changing the entry meanwhile does not change what is repeated: Flow would
    # take another input under the same key for another request.
    await rig.ok(
        "store.update", {"table": "orders", "where": {"id": row_id}, "set": {"customer": "Neu"}}
    )
    rig.flow.mode = "ok"
    assert await rig.ok("flow.submit", submit) == {"status": "started", "run_id": "1"}
    assert await rig.ok("flow.submit", submit) == {"status": "started", "run_id": "1"}
    assert [r["input"]["customer"] for r in rig.flow.runs.values()] == ["Muster GmbH"]


async def test_a_refused_repeat_does_not_count_as_not_started(rig: Rig) -> None:
    """Flow checks rights before it looks up the key: a 403 says nothing about the first try."""
    rig.flow.mode = "lost"
    (row_id,) = (await rig.order())["ids"]
    for mode in ("forbidden", "down", "error"):
        await rig.rewrite_mark(at=(datetime.now(UTC) - timedelta(minutes=2)).isoformat())
        rig.flow.mode = mode
        answer = await rig.ok("flow.submit", process(table="orders", id=row_id))
        assert answer == {"status": "unclear", "repeatable": True}, mode
    (mark,) = await rig.marks()
    assert mark is not None and mark["state"] == "sent"


async def test_after_flows_key_expired_nothing_is_repeated(rig: Rig) -> None:
    rig.flow.mode = "lost"
    (row_id,) = (await rig.order())["ids"]
    old = (datetime.now(UTC) - timedelta(hours=23, minutes=1)).isoformat()
    await rig.rewrite_mark(at=old, first_at=old)
    rig.flow.mode = "ok"
    before = rig.flow.requests
    answer = await rig.ok("flow.submit", process(table="orders", id=row_id))
    assert answer == {"status": "unclear", "repeatable": False}
    assert rig.flow.requests == before


async def test_a_lost_answer_of_the_gateway_saves_and_starts_once(rig: Rig) -> None:
    """The form repeats the whole step under its key: one entry, one run."""
    key = str(uuid.uuid4())
    first = await rig.order(key=key)
    second = await rig.order(key=key)
    assert second == first | {"duplicate": True}
    assert len(rig.flow.runs) == 1 and len(await rig.marks()) == 1
    other = await rig.h.rpc("store.insert", order(key=key, customer="Andere"))
    assert other.json()["error"]["code"] == "invalid_params"


async def test_two_attempts_at_the_same_time_start_one_run(rig: Rig) -> None:
    rig.flow.mode = "down"
    (row_id,) = (await rig.order())["ids"]
    rig.flow.mode = "ok"
    submit = process(table="orders", id=row_id)
    answers = await asyncio.gather(*(rig.ok("flow.submit", submit) for _ in range(5)))
    assert {a["status"] for a in answers} <= {"started", "unclear"}
    assert len(rig.flow.runs) == 1


async def test_a_mark_nobody_can_read_starts_nothing(rig: Rig) -> None:
    assert FlowMark.from_json({"state": "new"}) is not None
    (row_id,) = (await rig.order())["ids"]
    await rig.rewrite_mark(state="something")
    answer = await rig.ok("flow.submit", process(table="orders", id=row_id))
    assert answer == {"status": "unclear", "repeatable": False}
    assert len(rig.flow.runs) == 1


# -------------------------------------------------------------------------- offline


@pytest.mark.parametrize("rig", [{"offline": True}], indirect=True)
async def test_an_order_from_the_device_is_stored_and_started_once(rig: Rig) -> None:
    key = str(uuid.uuid4())
    params = order(key=key) | {
        "offline": {
            "entry_id": key,
            "queued_at": datetime.now(UTC).isoformat(),
            "label": "internal",
        }
    }
    first = await rig.ok("store.insert", params)
    assert first["process"]["status"] == "started"
    assert (await rig.ok("store.insert", params))["process"] == first["process"]
    assert len(rig.flow.runs) == 1


@pytest.mark.parametrize("rig", [{"offline": True, "llm": True}], indirect=True)
async def test_an_order_from_the_device_of_an_app_with_a_model_waits_for_the_person(
    rig: Rig,
) -> None:
    """The fresh frame of a replay cannot know that the first one held a model answer."""
    key = str(uuid.uuid4())
    params = order(key=key) | {
        "offline": {
            "entry_id": key,
            "queued_at": datetime.now(UTC).isoformat(),
            "label": "internal",
        }
    }
    result = await rig.ok("store.insert", params)
    assert result["process"]["status"] == "open"
    assert result["process"]["code"] == "confirmation_required"
    assert "token" not in json.dumps(result)
    assert rig.flow.requests == 0


# ----------------------------------------------------------------- after a model answer


async def _model_answer(rig: Rig) -> None:
    await rig.ok("llm.chat", {"model": "default", "messages": [{"role": "user", "content": "x"}]})


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_after_a_model_answer_nothing_is_saved_or_started_before_the_person_confirms(
    rig: Rig,
) -> None:
    await _model_answer(rig)
    params = order()
    error = (await rig.h.rpc("store.insert", params)).json()["error"]
    assert error["code"] == "confirmation_required"
    card = error["confirmation"]
    assert (card["connection"], card["object"]) == ("papaia Flow", TARGET)
    assert {"name": "customer", "value": "Muster GmbH"} in card["details"]
    changed = copy.deepcopy(params)
    changed["rows"][0]["customer"] = "Someone else"
    refused = await rig.h.rpc("store.insert", changed, confirm=card["token"])
    assert refused.json()["error"]["reason_codes"] == ["confirmation_invalid"]
    assert rig.flow.requests == 0
    result = await rig.ok("store.insert", params, confirm=card["token"])
    assert result["process"]["status"] == "started"
    # The refused calls left no entry behind.
    assert len(await rig.marks()) == 1


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_a_stored_model_answer_needs_the_person_in_a_fresh_frame_too(rig: Rig) -> None:
    """A row may hold what a model said in another frame; handing it over later asks again."""
    rig.flow.mode = "down"
    (row_id,) = (await rig.order())["ids"]
    rig.flow.mode = "ok"
    submit = process(table="orders", id=row_id)
    error = (await rig.h.rpc("flow.submit", submit)).json()["error"]
    assert error["code"] == "confirmation_required"
    assert {"name": "customer", "value": "Muster GmbH"} in error["confirmation"]["details"]
    assert rig.flow.runs == {}
    # The "yes" was for what the dialog showed: a row changed behind it asks again.
    async with rig.pool.connection() as conn:
        await conn.execute(
            f"UPDATE \"{schema_name(APP_ID)}\".orders SET customer = 'Other'"  # noqa: S608 - test
        )
    stale = await rig.h.rpc("flow.submit", submit, confirm=error["confirmation"]["token"])
    assert stale.json()["error"]["reason_codes"] == ["confirmation_invalid"]
    assert rig.flow.runs == {}
    error = (await rig.h.rpc("flow.submit", submit)).json()["error"]
    assert {"name": "customer", "value": "Other"} in error["confirmation"]["details"]
    done = await rig.ok("flow.submit", submit, confirm=error["confirmation"]["token"])
    assert done["status"] == "started"
    assert rig.flow.runs["1"]["input"]["customer"] == "Other"


# ---------------------------------------------------------------- drivers and dispatcher


async def _photo(rig: Rig, owner: str) -> str:
    photo = str(uuid.uuid4())
    store = rig.h.gateway.rpc.attachments
    assert store is not None
    await store.put(
        AttachmentRecord(
            id=photo,
            tenant=TENANT,
            app_id=APP_ID,
            release_id="r1",
            owner_sub=owner,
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


async def _reads(rig: Rig, photo: str) -> bool:
    return bool((await rig.h.rpc("media.read", {"attachment_id": photo})).json()["ok"])


async def test_drivers_see_their_own_orders_and_the_dispatcher_all(rig: Rig) -> None:
    ids: dict[str, str] = {}
    photos: dict[str, str] = {}
    for person in (DRIVER_A, DRIVER_B):
        await rig.h.login(person)
        photos[person.sub] = await _photo(rig, person.sub)
        result = await rig.order(customer=person.sub, photo=photos[person.sub])
        (ids[person.sub],) = result["ids"]
    everyone = list(ids.values())

    async def customers() -> list[str]:
        rows = (await rig.ok("store.query", {"table": "orders"}))["rows"]
        return sorted(r["customer"] for r in rows)

    for person, other in ((DRIVER_A, DRIVER_B), (DRIVER_B, DRIVER_A)):
        await rig.h.login(person)
        assert await customers() == [person.sub]
        assert [i["id"] for i in await _entries(rig, *everyone)] == [ids[person.sub]]
        assert await _reads(rig, photos[person.sub])
        # Knowing the id of a photo, or of an order, opens neither.
        assert not await _reads(rig, photos[other.sub])
        stolen = await rig.h.rpc("flow.submit", process(table="orders", id=ids[other.sub]))
        assert stolen.json()["error"]["code"] == "not_found"

    await rig.h.login(DISPATCHER)
    assert await customers() == ["u-anna", "u-ben"]
    items = await _entries(rig, *everyone)
    # Handed over, but what became of it is Flow's to say (ADR-0092).
    assert [(i["status"], i["own"]) for i in items] == [("submitted", False)] * 2
    assert all("decision" not in i for i in items)
    assert all([await _reads(rig, p) for p in photos.values()])
    # The dispatcher only reads: no entry, no start.
    refused = await rig.h.rpc("flow.submit", process(table="orders", id=everyone[0]))
    assert refused.json()["error"]["code"] == "forbidden_or_not_found"
    assert len(rig.flow.runs) == 2


async def test_nobody_gains_a_photo_by_writing_its_id_into_an_own_order(rig: Rig) -> None:
    photo = await _photo(rig, DRIVER_A.sub)
    await rig.order(photo=photo)
    await rig.h.login(DRIVER_B)
    for method, params in (
        ("store.insert", {"table": "orders", "rows": [{"customer": "x", "photo": photo}]}),
        (
            "export.create",
            {
                "format": "pdf",
                "layout": "form",
                "title": "t",
                "sections": [],
                "attachments": [photo],
            },
        ),
    ):
        error = (await rig.h.rpc(method, params)).json()["error"]
        assert error["reason_codes"] == ["attachment_unknown"], method
    (own,) = (await rig.order())["ids"]
    update = {"table": "orders", "where": {"id": own}, "set": {"photo": photo}}
    assert (await rig.h.rpc("store.update", update)).json()["ok"] is False
    assert not await _reads(rig, photo)


async def test_the_state_of_orders_stays_readable_without_flow(rig: Rig) -> None:
    (row_id,) = (await rig.order())["ids"]
    rig.h.control_plane.bundle["egress_targets"] = []
    rig.h.reload_bundle()
    (item,) = await _entries(rig, row_id)
    assert (item["status"], item["run_id"]) == ("unknown", "1")


async def test_a_table_from_before_gets_the_column(
    rig: Rig,
    pool: AsyncConnectionPool[Any],  # noqa: F811
) -> None:
    await rig.order()
    schema = schema_name(APP_ID)
    async with pool.connection() as conn:
        await conn.execute(f'ALTER TABLE "{schema}".orders DROP COLUMN _flow')
    rig.h.gateway.rpc._store = AppStore(pool)  # noqa: SLF001 - a restarted gateway
    rows = (await rig.ok("store.query", {"table": "orders"}))["rows"]
    assert [i["status"] for i in await _entries(rig, rows[0]["id"])] == ["open"]


# ------------------------------------------------- what the person agreed to is what is sent


async def _changed_after_a_model_answer(rig: Rig) -> dict[str, Any]:
    """An entry stored in a clean frame, not started; then changed after a model answer."""
    params = order(key=str(uuid.uuid4()))
    rig.flow.mode = "down"
    (row,) = (await rig.ok("store.insert", params))["ids"]
    rig.flow.mode = "ok"
    await _model_answer(rig)
    change = {"table": "orders", "where": {"id": row}, "set": {"customer": "Said by a model"}}
    refusal = (await rig.h.rpc("store.update", change)).json()["error"]
    await rig.ok("store.update", change, confirm=refusal["confirmation"]["token"])
    return params


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_a_repeated_insert_never_sends_a_changed_entry_without_asking(rig: Rig) -> None:
    params = await _changed_after_a_model_answer(rig)
    # A page that knows nothing of the model answer.
    clean = (await rig.h.open_frame()).json()["frame"]
    answer = await rig.ok("store.insert", params, frame=clean)
    assert answer["duplicate"] is True
    assert (answer["process"]["status"], answer["process"]["code"]) == (
        "open",
        "confirmation_required",
    )
    assert rig.flow.runs == {}
    # The way on is the direct one, whose dialog shows the entry as it is now.
    submit = process(table="orders", id=answer["ids"][0])
    card = (await rig.h.rpc("flow.submit", submit)).json()["error"]["confirmation"]
    assert {"name": "customer", "value": "Said by a model"} in card["details"]
    await rig.ok("flow.submit", submit, confirm=card["token"])
    assert rig.flow.runs["1"]["input"]["customer"] == "Said by a model"


async def _set(rig: Rig, **values: Any) -> None:
    """Somebody else changes the stored entry."""
    names = ", ".join(f"{name} = %s" for name in values)
    async with rig.pool.connection() as conn:
        await conn.execute(
            f'UPDATE "{schema_name(APP_ID)}".orders SET {names}',  # noqa: S608 - test
            list(values.values()),
        )


async def test_without_a_model_a_repeat_does_not_send_what_somebody_else_wrote(rig: Rig) -> None:
    params = order(key=str(uuid.uuid4()), customer="Typed")
    rig.flow.mode = "down"
    await rig.ok("store.insert", params)
    await _set(rig, customer="Changed by somebody")
    rig.flow.mode = "ok"
    answer = await rig.ok("store.insert", params)
    assert answer["duplicate"] is True
    assert (answer["process"]["status"], answer["process"]["code"]) == (
        "open",
        "confirmation_required",
    )
    assert answer["process"]["message_key"] == "gateway.entry_changed"
    assert rig.flow.runs == {}
    # The button hands it over: now, and only now, the person sees what it holds.
    submit = process(table="orders", id=answer["ids"][0])
    error = (await rig.h.rpc("flow.submit", submit)).json()["error"]
    assert (error["code"], error["reason_codes"]) == ("confirmation_required", ["entry_changed"])
    card = error["confirmation"]
    assert card["reason"] == "changed"
    assert {"name": "customer", "value": "Changed by somebody"} in card["details"]
    # A refused start keeps the question open: the entry may change again.
    rig.flow.mode = "down"
    assert (await rig.h.rpc("flow.submit", submit, confirm=card["token"])).json()["ok"] is False
    rig.flow.mode = "ok"
    card = (await rig.h.rpc("flow.submit", submit)).json()["error"]["confirmation"]
    assert (await rig.ok("flow.submit", submit, confirm=card["token"]))["status"] == "started"
    assert [r["input"]["customer"] for r in rig.flow.runs.values()] == ["Changed by somebody"]


async def test_a_repeat_of_an_unchanged_entry_asks_nobody(rig: Rig) -> None:
    """Also when the database writes a value in another way, or another column has changed."""
    params = order(key=str(uuid.uuid4()), weight="12.50")
    params["process"]["fields"] = {"customer": "customer", "weight": "weight", "due_on": "due"}
    rig.flow.mode = "down"
    await rig.ok("store.insert", params)
    await _set(rig, weight="12.5", dangerous=False)
    rig.flow.mode = "ok"
    assert (await rig.ok("store.insert", params))["process"]["status"] == "started"


async def test_a_sent_entry_is_repeated_as_it_was_whatever_changed_since(rig: Rig) -> None:
    params = order(key=str(uuid.uuid4()), customer="Typed")
    rig.flow.mode = "lost"
    await rig.ok("store.insert", params)
    await _set(rig, customer="Changed")
    await rig.rewrite_mark(at=(datetime.now(UTC) - timedelta(minutes=2)).isoformat())
    rig.flow.mode = "ok"
    assert (await rig.ok("store.insert", params))["process"]["status"] == "started"
    assert [r["input"]["customer"] for r in rig.flow.runs.values()] == ["Typed"]


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_a_yes_to_the_typed_values_does_not_send_others(rig: Rig) -> None:
    params = await _changed_after_a_model_answer(rig)
    card = (await rig.h.rpc("store.insert", params)).json()["error"]["confirmation"]
    answer = await rig.ok("store.insert", params, confirm=card["token"])
    assert answer["process"]["code"] == "confirmation_required"
    assert rig.flow.runs == {}


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_the_dialog_names_the_fields_of_the_process_not_the_columns(rig: Rig) -> None:
    await _model_answer(rig)
    params = order(customer="Muster GmbH")
    params["process"]["fields"] = {"approved_amount": "pallets", "customer": "customer"}
    card = (await rig.h.rpc("store.insert", params)).json()["error"]["confirmation"]
    shown = {d["name"]: d["value"] for d in card["details"]}
    assert shown["approved_amount"] == "3"
    assert shown["customer"] == "Muster GmbH"
    assert "pallets" not in shown
    assert shown["order"].startswith("https://tools.example.com/a/")


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_a_yes_counts_in_the_frame_it_was_given_in(rig: Rig) -> None:
    frames = [(await rig.h.open_frame()).json()["frame"] for _ in range(2)]
    rig.flow.mode = "down"
    (row,) = (await rig.ok("store.insert", order(), frame=frames[0]))["ids"]
    rig.flow.mode = "ok"
    submit = process(table="orders", id=row)
    refusal = (await rig.h.rpc("flow.submit", submit, frame=frames[0])).json()["error"]
    token = refusal["confirmation"]["token"]
    other = (await rig.h.rpc("flow.submit", submit, frame=frames[1], confirm=token)).json()
    assert other["error"]["reason_codes"] == ["confirmation_invalid"]
    assert rig.flow.runs == {}


async def test_the_key_of_an_entry_belongs_to_the_person(rig: Rig) -> None:
    params = order(key=str(uuid.uuid4()))
    first = await rig.ok("store.insert", params)
    assert (await rig.ok("store.insert", params))["ids"] == first["ids"]
    await rig.h.login(DRIVER_B)
    other = await rig.ok("store.insert", params)
    assert other["ids"] != first["ids"]
    assert "duplicate" not in other


async def test_a_receipt_from_before_still_finds_the_entry(rig: Rig) -> None:
    """Entries that waited on a device while the gateway was updated are not entered twice."""
    key = uuid.uuid4()
    params = order(key=str(key))
    first = await rig.ok("store.insert", params)
    async with rig.pool.connection() as conn:
        await conn.execute("UPDATE gateway.offline_receipts SET entry_id = %s", (key,))
    assert (await rig.ok("store.insert", params))["ids"] == first["ids"]
    await rig.h.login(DRIVER_B)
    assert (await rig.ok("store.insert", params))["ids"] != first["ids"]


async def test_a_receipt_from_before_counts_after_its_entry_was_deleted(rig: Rig) -> None:
    """Whoever deletes an entry does not want it back when the device sends it once more."""
    keys = [uuid.uuid4(), uuid.uuid4()]
    for index, key in enumerate(keys):
        params = order(key=str(key))
        first = await rig.ok("store.insert", params)
        async with rig.pool.connection() as conn:
            if index == 0:  # written before keys counted per person
                await conn.execute("UPDATE gateway.offline_receipts SET entry_id = %s", (key,))
            await conn.execute(f'DELETE FROM "{schema_name(APP_ID)}".orders')  # noqa: S608
        again = await rig.ok("store.insert", params)
        assert (again["duplicate"], again["ids"]) == (True, first["ids"])
        assert again["process"]["code"] == "not_found"
    assert await rig.marks() == []
    # The same key for another content is a new entry of whoever sends it.
    other = await rig.ok("store.insert", order(key=str(keys[0]), customer="Other"))
    assert "duplicate" not in other


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_the_dialog_counts_the_conditions_it_leaves_out(rig: Rig) -> None:
    await _model_answer(rig)
    where = {
        "customer": {"in": ["x" * 170]},
        "due": "2027-01-04",
        "pallets": 3,
        "weight": {"gt": 1},
    }
    where |= {"dangerous": True}
    card = (await rig.h.rpc("store.delete", {"table": "orders", "where": where})).json()["error"][
        "confirmation"
    ]
    named = sum(f"{name}=" in card["object"] for name in where)
    assert named < len(where)
    assert card["object_more"] == len(where) - named


@pytest.mark.parametrize("rig", [{"llm": True}], indirect=True)
async def test_the_dialog_of_a_hand_over_has_labels_beside_the_names_of_the_process(
    rig: Rig,
) -> None:
    labels = {
        "tables": {
            "orders": {
                "label": "Aufträge",
                "columns": {"customer": "Kunde", "due": "Termin", "dangerous": "Gefahrgut"},
            }
        }
    }
    for key, doc in rig.h.control_plane.releases.items():
        rig.h.control_plane.releases[key] = {**doc, "labels": labels}
    await _model_answer(rig)
    params = order()
    card = (await rig.h.rpc("store.insert", params)).json()["error"]["confirmation"]
    assert (card["object_title"], card["object"]) == ("Aufträge (orders)", TARGET)
    by_name = {d["name"]: d for d in card["details"]}
    assert by_name["customer"] == {"name": "customer", "value": "Muster GmbH", "label": "Kunde"}
    due = next(d for d in card["details"] if d.get("kind") == "date")
    assert (due["value"], due["label"]) == ("2027-01-04", "Termin")
    assert next(d for d in card["details"] if d.get("label") == "Gefahrgut")["kind"] == "yes"
    assert [d["name"] for d in card["details"] if d.get("kind") == "link"] == ["order"]
    # Later, from the stored row: its own title.
    rig.flow.mode = "down"
    done = await rig.ok("store.insert", params, confirm=card["token"])
    submit = process(table="orders", id=done["ids"][0])
    later = (await rig.h.rpc("flow.submit", submit)).json()["error"]["confirmation"]
    assert later["object_title"] == "Muster GmbH"
