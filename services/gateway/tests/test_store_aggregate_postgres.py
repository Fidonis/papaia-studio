"""Figures over a whole app table and the order of entry, against PostgreSQL (ADR-0096)."""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import random
from collections import defaultdict
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from gateway_testkit import (
    APP_ID,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
    team_grant,
    without_llm,
)
from psycopg_pool import AsyncConnectionPool
from test_postgres import (  # noqa: F401 - shared fixtures
    BOB,
    HANNA,
    _assert_tainted,
    _ok,
    _seed_salary,
    database,
    pool,
    store_harness,
)

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway import store as store_module
from papaia_studio_gateway.store import AppStore, schema_name

pytestmark = pytest.mark.postgres

#: The list the SDK's mock runs as well (packages/sdk/test/aggregate.test.ts).
SHARED: dict[str, Any] = json.loads(
    (
        Path(__file__).parents[3]
        / "packages"
        / "sdk"
        / "test"
        / "fixtures"
        / "store-aggregate.json"
    ).read_text("utf-8")
)


async def _figures(h: Harness, *queries: dict[str, Any], **more: Any) -> list[dict[str, Any]]:
    params = {"table": "requests", "queries": list(queries), **more}
    results: list[dict[str, Any]] = (await _ok(h, "store.aggregate", params))["results"]
    return results


@pytest.fixture
async def shared_harness(pool: AsyncConnectionPool[Any]) -> AsyncIterator[Harness]:  # noqa: F811
    manifest = without_llm(copy.deepcopy(manifest_dict()))
    columns = [{"name": n, "type": t} for n, t in SHARED["columns"].items()]
    manifest["spec"]["store"]["tables"].append(
        {
            "name": SHARED["table"],
            "class": "internal",
            "columns": columns,
            "grants": [team_grant("purchasing")],
        }
    )
    for permission in manifest["spec"]["permissions"]:
        if permission["kind"] == "store":
            permission["tables"].append(SHARED["table"])
    release = release_doc(manifest=manifest)
    release["approved_scopes"] = [*release["approved_scopes"], f"store:{SHARED['table']}"]
    cp = FakeControlPlane()
    cp.add_release(release)
    h = build_harness(cp, store=AppStore(pool))
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def test_the_gateway_answers_the_shared_cases_like_the_mock(shared_harness: Harness) -> None:
    h = shared_harness
    await _ok(h, "store.insert", {"table": SHARED["table"], "rows": SHARED["rows"]})
    wrong: dict[str, Any] = {}
    for case in SHARED["cases"]:
        body = (await h.rpc("store.aggregate", case["params"])).json()
        if "error" in case:
            right = body["ok"] is False and body["error"]["code"] == case["error"]
        else:
            right = body == {"ok": True, "result": {"results": case["results"]}}
        if not right:
            wrong[case["name"]] = body
    assert wrong == {}


def _entries(count: int) -> list[dict[str, Any]]:
    rng = random.Random(7)  # noqa: S311 - test data
    return [
        {
            "title": f"t{i}",
            "amount": f"{rng.randint(-5000, 99999) / 100:.2f}" if rng.random() > 0.1 else None,
            "count": rng.randint(-20, 500),
            "due": f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
        }
        for i in range(count)
    ]


async def _insert(h: Harness, rows: list[dict[str, Any]]) -> None:
    for start in range(0, len(rows), 1000):
        await _ok(h, "store.insert", {"table": "requests", "rows": rows[start : start + 1000]})


def _expected(rows: list[dict[str, Any]]) -> dict[str, Any]:
    numbers = [Decimal(r["amount"]) for r in rows if r["amount"] is not None]
    return {
        "rows": len(rows),
        "n": len(numbers),
        "sum": str(sum(numbers)),
        "min": str(min(numbers)),
        "max": str(max(numbers)),
    }


async def test_figures_cover_every_entry(store_harness: Harness) -> None:  # noqa: F811
    h = store_harness
    await h.login()
    rows = _entries(2500)
    await _insert(h, rows)

    async def check() -> None:
        by_month: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_month[f"{row['due'][:7]}-01"].append(row)
        months, whole = await _figures(
            h,
            {"column": "amount", "group_by": [{"column": "due", "period": "month"}]},
            {"column": "count"},
        )
        assert months["groups"] == [
            {"keys": [month], **_expected(by_month[month])} for month in sorted(by_month)[::-1]
        ]
        assert months["truncated"] is False
        assert months["total"] == _expected(rows)
        counts = [r["count"] for r in rows]
        assert whole == {
            "groups": [],
            "truncated": False,
            "total": {
                "rows": len(rows),
                "n": len(rows),
                "sum": sum(counts),
                "min": min(counts),
                "max": max(counts),
            },
        }

    await check()
    # Entry 2,501 counts at once.
    outlier = {"title": "outlier", "amount": "1000000.00", "count": 9999, "due": "2027-01-01"}
    await _insert(h, [outlier])
    rows.append(outlier)
    await check()


async def test_hidden_entries_leave_no_trace_in_the_figures(
    store_harness: Harness,  # noqa: F811
) -> None:
    """Above the clearance or behind reader groups: not counted, no key, no truncated mark."""
    h = store_harness
    await _seed_salary(h, 7)
    await h.login(BOB)
    await _insert(h, [{"title": "plain", "count": 1}])
    grouped = {"column": "count", "group_by": [{"column": "title"}], "limit": 1}
    probe = {"where": {"title": "salary"}, "column": "count"}
    seen, probed = await _figures(h, grouped, probe)
    one = {"rows": 1, "n": 1, "sum": 1, "min": 1, "max": 1}
    assert seen == {"groups": [{"keys": ["plain"], **one}], "truncated": False, "total": one}
    assert probed["total"] == {"rows": 0, "n": 0, "sum": None, "min": None, "max": None}
    assert "ifc_rows_withheld" in h.decisions()[-1].reason_codes
    assert (await h.label("u-bob")).readers == frozenset()

    await h.login(HANNA)
    seen, _ = await _figures(h, grouped, probe)
    assert seen["truncated"] is True
    assert seen["total"]["sum"] == 8


@pytest.mark.parametrize("matches", [True, False])
async def test_figures_raise_the_frame_like_a_query(
    store_harness: Harness,  # noqa: F811
    matches: bool,
) -> None:
    """RT-2: also a figure over nothing answers a question about the HR row."""
    h = store_harness
    await _seed_salary(h, 7)
    where = {"title": "salary", "count": {"gt": 0 if matches else 100}}
    await h.login(HANNA)
    assert (await h.label("u-hanna")).data_class is DataClass.PUBLIC
    [result] = await _figures(h, {"where": where})
    assert result["total"]["rows"] == int(matches)
    after_figures = await h.label("u-hanna")
    await _assert_tainted(h)

    hugo = default_identity(sub="u-hugo", groups=frozenset({"hr"}))
    await h.login(hugo)
    await _ok(h, "store.query", {"table": "requests", "where": where})
    assert await h.label("u-hugo") == after_figures


async def test_a_statement_over_the_limit_is_unavailable_and_the_connection_goes_on(
    store_harness: Harness,  # noqa: F811
    pool: AsyncConnectionPool[Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    h = store_harness
    await h.login()
    await _insert(h, [{"title": "x", "count": 1}])

    async def limit() -> Any:
        async with pool.connection() as conn:
            return await (await conn.execute("SHOW statement_timeout")).fetchone()

    usual = await limit()
    monkeypatch.setattr(store_module, "FIGURES_TIMEOUT", 0.2)
    async with pool.connection() as blocker, blocker.transaction():
        await blocker.execute(
            f'LOCK TABLE "{schema_name(APP_ID)}".requests IN ACCESS EXCLUSIVE MODE'
        )
        # More often than the pool has connections: none of them stays broken.
        for _ in range(5):
            params = {"table": "requests", "queries": [{}, {"column": "count"}]}
            response = await h.rpc("store.aggregate", params)
            error = response.json()["error"]
            assert (error["code"], error["retry_after"] > 0) == ("unavailable", True)
    monkeypatch.undo()
    for _ in range(5):
        [result] = await _figures(h, {"column": "count"})
        assert result["total"]["sum"] == 1
        assert await limit() == usual


async def test_the_figures_of_one_person_hold_two_connections(
    store_harness: Harness,  # noqa: F811
    pool: AsyncConnectionPool[Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sessions and sign-in use the same pool."""
    h = store_harness
    await h.login()
    await _insert(h, [{"title": "x", "count": 1}])
    monkeypatch.setattr(store_module, "FIGURES_TIMEOUT", 8.0)
    async with pool.connection() as blocker:
        async with blocker.transaction():
            await blocker.execute(
                f'LOCK TABLE "{schema_name(APP_ID)}".requests IN ACCESS EXCLUSIVE MODE'
            )
            calls = [asyncio.create_task(_figures(h, {"column": "count"})) for _ in range(6)]
            await asyncio.sleep(1)
            waiting = await blocker.execute(
                "SELECT count(*) FROM pg_locks WHERE NOT granted AND relation = %s::regclass",
                (f'"{schema_name(APP_ID)}".requests',),
            )
            assert await waiting.fetchone() == (2,)
        # The others had to wait for their turn and still get their figures.
        for [result] in await asyncio.gather(*calls):
            assert result["total"]["sum"] == 1


async def _newest(h: Harness, limit: int, token: str | None) -> dict[str, Any]:
    params: dict[str, Any] = {"table": "requests", "newest_first": True, "limit": limit}
    if token is not None:
        params["page_token"] = token
    page: dict[str, Any] = await _ok(h, "store.query", params)
    return page


async def test_newest_first_pages_every_entry_once(store_harness: Harness) -> None:  # noqa: F811
    h = store_harness
    await h.login()
    rows = [{"title": f"t{i}", "count": i // 100} for i in range(2500)]
    # Batches share one time of entry, so that ties are paged, too.
    for start in range(0, 2500, 100):
        await _insert(h, rows[start : start + 100])
    seen: list[dict[str, Any]] = []
    token: str | None = None
    while True:
        page = await _newest(h, 170, token)
        seen += page["rows"]
        token = page["next_page_token"]
        if token is None:
            break
        content = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
        ids = [row["id"] for row in page["rows"]]
        assert content == {
            "o": content["o"],
            "f": content["f"],
            "a": ids[-1],
            "b": ids[-8:-1],
        }
        await _insert(h, [{"title": "late", "count": 1000}])
    assert len(seen) == 2500
    assert {r["title"] for r in seen} == {r["title"] for r in rows}
    assert [r["count"] for r in seen] == sorted((r["count"] for r in seen), reverse=True)
    newest = await _newest(h, 1, None)
    assert newest["rows"][0]["title"] == "late"


async def test_newest_first_goes_on_after_the_last_row_was_deleted(
    store_harness: Harness,  # noqa: F811
) -> None:
    h = store_harness
    await h.login()
    for i in range(10):
        await _insert(h, [{"title": f"t{i}"}])
    first = await _newest(h, 4, None)
    assert [r["title"] for r in first["rows"]] == ["t9", "t8", "t7", "t6"]
    await _ok(h, "store.delete", {"table": "requests", "where": {"title": "t6"}})
    second = await _newest(h, 4, first["next_page_token"])
    assert [r["title"] for r in second["rows"]] == ["t5", "t4", "t3", "t2"]
    third = await _newest(h, 4, second["next_page_token"])
    assert [r["title"] for r in third["rows"]] == ["t1", "t0"]
    assert third["next_page_token"] is None


@pytest.mark.parametrize(
    ("gone", "second"),
    [
        (["t18", "t17", "t16"], ["t15", "t14", "t13", "t12", "t11"]),
        (["t19", "t16"], ["t15", "t14", "t13", "t12", "t11"]),
        (["t20", "t19", "t18", "t17", "t16"], ["t15", "t14", "t13", "t12", "t11"]),
    ],
)
async def test_newest_first_leaves_nothing_out_when_several_shown_rows_were_deleted(
    store_harness: Harness,  # noqa: F811
    gone: list[str],
    second: list[str],
) -> None:
    h = store_harness
    await h.login()
    for i in range(1, 21):
        await _insert(h, [{"title": f"t{i}"}])
    first = await _newest(h, 5, None)
    assert [r["title"] for r in first["rows"]] == ["t20", "t19", "t18", "t17", "t16"]
    await _ok(h, "store.delete", {"table": "requests", "where": {"title": {"in": gone}}})
    page = await _newest(h, 5, first["next_page_token"])
    assert [r["title"] for r in page["rows"]] == second


async def test_reading_a_page_and_deleting_it_reaches_every_entry(
    store_harness: Harness,  # noqa: F811
) -> None:
    h = store_harness
    await h.login()
    # A long page: more rows go than a token names.
    await _insert(h, [{"title": f"t{i}"} for i in range(50)])
    seen: list[str] = []
    token: str | None = None
    while True:
        page = await _newest(h, 20, token)
        titles = [r["title"] for r in page["rows"]]
        seen += titles
        token = page["next_page_token"]
        if token is None:
            break
        await _ok(h, "store.delete", {"table": "requests", "where": {"title": {"in": titles}}})
    assert sorted(seen) == sorted(f"t{i}" for i in range(50))


async def test_newest_first_excludes_an_order_and_foreign_tokens(
    store_harness: Harness,  # noqa: F811
) -> None:
    h = store_harness
    await h.login()
    await _insert(h, [{"title": "a"}, {"title": "b"}])
    newest = (await _newest(h, 1, None))["next_page_token"]
    plain = await _ok(h, "store.query", {"table": "requests", "limit": 1})
    for params in (
        {"newest_first": True, "order_by": [{"column": "title"}]},
        {"newest_first": True, "order_by": []},
        {"newest_first": False},
        {"page_token": newest},
        {"newest_first": True, "page_token": plain["next_page_token"]},
    ):
        body = (await h.rpc("store.query", {"table": "requests", **params})).json()
        assert body["error"]["code"] == "invalid_params", params
