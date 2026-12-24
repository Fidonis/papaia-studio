"""``store.aggregate``, ``newest_first`` and ranges without a database (ADR-0096).

What the statement looks like, what is refused before the storage is used and
how the dispatcher treats the call. The figures themselves are checked against
PostgreSQL in ``test_store_aggregate_postgres.py``.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

import pytest
from gateway_testkit import (
    FakeControlPlane,
    Harness,
    build_harness,
    manifest_dict,
    release_doc,
    without_llm,
)
from psycopg import sql

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import StoreTable
from papaia_studio_gateway import store as store_module
from papaia_studio_gateway.ifc import MODEL_OUTPUT, Label
from papaia_studio_gateway.rpc import _READ_METHODS
from papaia_studio_gateway.store import (
    AppStore,
    FigureQuery,
    Grouping,
    LabelledFigures,
    RowAccess,
    StoreBusyError,
    StoreParamError,
    compile_figures,
    compile_where,
    decode_page_token,
    encode_page_token,
    page_after,
    page_before,
)
from papaia_studio_gateway.volume import VolumeSettings

TABLE = StoreTable.model_validate(
    {
        "name": "sales",
        "class": "internal",
        "columns": [
            {"name": "region", "type": "text"},
            {"name": "price", "type": "decimal"},
            {"name": "sold", "type": "datetime"},
            {"name": "extra", "type": "json"},
        ],
    }
)
ACCESS = RowAccess(DataClass.PERSONAL, frozenset({"hr"}), "u-anna")


def _compile(query: FigureQuery) -> tuple[str, list[Any]]:
    statement, params = compile_figures(
        sql.Identifier("app_x", "sales"),
        TABLE,
        query,
        tenant="t",
        time_zone="Europe/Berlin",
        access=ACCESS,
    )
    return statement.as_string(None), params


def test_values_are_parameters_and_the_access_rule_is_in_the_statement() -> None:
    text, params = _compile(
        FigureQuery(
            where={"region": "x'; DROP TABLE sales; --"},
            column="price",
            group_by=(Grouping("sold", "month"), Grouping("region")),
            limit=7,
        )
    )
    assert "DROP TABLE" not in text
    assert "Berlin" not in text and "month" not in text
    assert "_owner_sub = %s" in text and "_label = ANY(%s::text[])" in text
    assert text.count("%s") == len(params)
    # In the order of the statement: period, zone, tenant, filter, person, label, limit + 1.
    assert params[:5] == ["month", "Europe/Berlin", "t", "x'; DROP TABLE sales; --", "u-anna"]
    assert params[-1] == 8


@pytest.mark.parametrize(
    "query",
    [
        FigureQuery(column="nope"),
        FigureQuery(column='price" FROM pg_roles --'),
        FigureQuery(column="_owner_sub"),
        FigureQuery(column="region"),
        FigureQuery(group_by=(Grouping("_created_at", "day"),)),
        FigureQuery(group_by=(Grouping("id"),)),
        FigureQuery(group_by=(Grouping("extra"),)),
        FigureQuery(group_by=(Grouping("region", "month"),)),
        FigureQuery(group_by=(Grouping("sold", "month'); --"),)),
        FigureQuery(group_by=(Grouping("region"),) * 3),
        FigureQuery(limit=1001),
        FigureQuery(where={"nope": 1}),
    ],
)
def test_nothing_outside_the_manifest_becomes_sql(query: FigureQuery) -> None:
    with pytest.raises(StoreParamError):
        _compile(query)


def test_a_condition_holds_one_lower_and_one_upper_bound() -> None:
    params: list[Any] = []
    text = compile_where(TABLE, {"price": {"gte": 1, "lt": 2}}, params).as_string(None)
    assert text == '("price" >= %s AND "price" < %s)'
    assert [int(p) for p in params] == [1, 2]
    for condition in (
        {"gt": 1, "gte": 1},
        {"lt": 1, "lte": 1},
        {"gte": 1, "ne": 1},
        {"gte": 1, "lt": 2, "lte": 2},
        {"gte": 1, "lt": None},
        {},
    ):
        with pytest.raises(StoreParamError):
            compile_where(TABLE, {"price": condition}, [])


def test_a_newest_first_token_holds_an_id_and_no_time() -> None:
    last = str(uuid.uuid4())
    token = encode_page_token(100, "sales", None, "newest_first", after=last)
    content = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    assert set(content) == {"o", "f", "a"}
    assert content["o"] == 100 and content["a"] == last
    assert page_after(token, "sales", None, "newest_first") == uuid.UUID(last)
    assert page_before(token, "sales", None, "newest_first") == []
    ids = [str(uuid.uuid4()) for _ in range(8)]
    longest = encode_page_token(10**6, "sales", None, "newest_first", after=last, before=ids[:7])
    assert page_before(longest, "sales", None, "newest_first") == [uuid.UUID(i) for i in ids[:7]]
    assert len(longest) <= 1024
    malformed: list[Any] = [ids, ["x"], [1]]
    for wrong in malformed:
        forged = encode_page_token(1, "sales", None, "newest_first", after=last, before=wrong)
        with pytest.raises(StoreParamError):
            page_before(forged, "sales", None, "newest_first")
    # It belongs to its order: neither the default order nor another filter takes it.
    for where, order in ((None, None), (None, []), ({"region": "x"}, "newest_first")):
        with pytest.raises(StoreParamError):
            decode_page_token(token, "sales", where, order)


def test_the_time_zones_are_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    reads: list[int] = []

    def available() -> set[str]:
        reads.append(1)
        return {"Europe/Berlin"}

    monkeypatch.setattr("zoneinfo.available_timezones", available)
    store_module._zones.cache_clear()
    try:
        assert store_module._known_zone("Europe/Berlin")
        assert store_module._known_zone("UTC")
        assert not store_module._known_zone("Europe/Nowhere")
        assert len(reads) == 1
    finally:
        store_module._zones.cache_clear()


async def test_calculations_wait_for_a_place_per_person_and_in_total() -> None:
    slots = store_module._FigureSlots()
    running: list[str] = []
    most: dict[str, int] = defaultdict(int)
    go = asyncio.Event()

    async def calculate(person: str) -> None:
        async with slots.take(person):
            running.append(person)
            most[person] = max(most[person], running.count(person))
            most["all"] = max(most["all"], len(running))
            await go.wait()
            await asyncio.sleep(0)
            running.remove(person)

    calls = [asyncio.create_task(calculate("anna")) for _ in range(6)]
    await asyncio.sleep(0.01)
    # One person with a full dashboard leaves room for somebody else.
    assert running == ["anna", "anna"]
    calls += [asyncio.create_task(calculate(p)) for p in ("ben", "carla")]
    await asyncio.sleep(0.01)
    assert running == ["anna", "anna", "ben"]
    go.set()
    await asyncio.gather(*calls)
    assert most["anna"] == 2 and most["all"] == 3
    assert slots._people == {}


async def test_waiting_too_long_or_too_often_is_busy_and_frees_the_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store_module, "FIGURES_TIMEOUT", 0.05)
    slots = store_module._FigureSlots()
    async with slots.take("anna"), slots.take("anna"):
        with pytest.raises(StoreBusyError):
            async with slots.take("anna"):
                raise AssertionError("no place was free")
        monkeypatch.setattr(store_module, "FIGURE_CALLS_PER_PERSON", 2)
        with pytest.raises(StoreBusyError):
            async with slots.take("anna"):
                raise AssertionError("too many calls")
        async with slots.take("ben"):
            pass
    assert slots._people == {}
    async with slots.take("anna"):
        pass


class FakeStore(AppStore):
    """Answers ``aggregate`` with fixed groups; the rest is not used here."""

    def __init__(self) -> None:
        self.asked: list[dict[str, Any]] = []
        self.busy = False
        self.groups = 3

    async def ensure_release(self, **_: Any) -> None:
        return None

    async def aggregate(self, **asked: Any) -> LabelledFigures:
        self.asked.append(asked)
        if self.busy:
            raise StoreBusyError("too long")
        figures = {"rows": 9, "n": 0, "sum": None, "min": None, "max": None}
        groups = [{"keys": [i], **figures} for i in range(self.groups)]
        result = {"groups": groups, "truncated": False, "total": figures}
        return LabelledFigures([result], Label(DataClass.INTERNAL), 2)


async def _harness(manifest: dict[str, Any], store: FakeStore, **options: Any) -> Harness:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest))
    h = build_harness(cp, store=store, **options)
    await h.gateway.state.poll_once()
    await h.login()
    return h


@pytest.fixture
async def fake() -> AsyncIterator[tuple[Harness, FakeStore]]:
    store = FakeStore()
    h = await _harness(without_llm(manifest_dict()), store)
    yield h, store
    await h.client.aclose()


ASK: dict[str, Any] = {"table": "requests", "queries": [{"group_by": [{"column": "title"}]}]}


async def test_the_call_reads_and_is_recorded_like_a_query(
    fake: tuple[Harness, FakeStore],
) -> None:
    h, store = fake
    body = (await h.rpc("store.aggregate", ASK)).json()
    assert body["ok"] is True, body
    assert store.asked[0]["queries"] == [FigureQuery(group_by=(Grouping("title"),), limit=200)]
    assert store.asked[0]["time_zone"] == "UTC"
    assert store.asked[0]["person"].count("/") == 1
    assert (await h.label()).data_class is DataClass.INTERNAL
    record = h.decisions()[-1]
    assert record.scope == "store:requests"
    assert "ifc_rows_withheld" in record.reason_codes
    assert "store.aggregate" in _READ_METHODS


async def test_too_long_is_unavailable_with_a_time_to_wait(
    fake: tuple[Harness, FakeStore],
) -> None:
    h, store = fake
    store.busy = True
    response = await h.rpc("store.aggregate", ASK)
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "unavailable"
    assert error["retry_after"] > 0


@pytest.mark.parametrize("groups", [0, 6])
async def test_groups_count_against_the_volume_budget(groups: int) -> None:
    """Figures without a grouping count as one, or single entries could be read for free."""
    store = FakeStore()
    store.groups = groups
    h = await _harness(
        without_llm(manifest_dict()), store, volume=VolumeSettings(user_daily_rows=5)
    )
    try:
        for _ in range(1 if groups else 5):
            assert (await h.rpc("store.aggregate", ASK)).json()["ok"] is True
        error = (await h.rpc("store.aggregate", ASK)).json()["error"]
        assert error["code"] == "quota_exceeded"
        assert len(store.asked) == (1 if groups else 5)
    finally:
        await h.client.aclose()


async def test_figures_of_an_app_with_model_access_count_as_model_output() -> None:
    h = await _harness(copy.deepcopy(manifest_dict()), FakeStore())
    try:
        assert (await h.rpc("store.aggregate", ASK)).json()["ok"] is True
        assert MODEL_OUTPUT.flows_to(await h.label())
    finally:
        await h.client.aclose()
