"""``rows: own`` against PostgreSQL (STU-08-A3, spec S-10 no. 2 and 3)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from gateway_testkit import (
    APP_ID,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    release_doc,
    without_llm,
)
from psycopg_pool import AsyncConnectionPool
from test_postgres import database, pool  # noqa: F401 - shared fixtures
from test_store_grants import grants_manifest

from papaia_studio_gateway.store import AppStore, schema_name

pytestmark = pytest.mark.postgres

OWN_ROWS = [
    {
        "who": {"kind": "group", "id": "buchhaltung", "label": "Buchhaltung"},
        "read": True,
        "insert": True,
        "update": True,
        "delete": True,
        "rows": "own",
    },
    {"who": {"kind": "group", "id": "leitung", "label": "Leitung"}, "read": True},
]

ANNA = default_identity(sub="u-anna", groups=frozenset({"buchhaltung"}))
BEN = default_identity(sub="u-ben", groups=frozenset({"buchhaltung"}))
LEAD = default_identity(sub="u-lea", groups=frozenset({"leitung"}))


@pytest.fixture
async def own(pool: AsyncConnectionPool[Any]) -> AsyncIterator[Harness]:  # noqa: F811
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=without_llm(grants_manifest(OWN_ROWS))))
    h = build_harness(cp, store=AppStore(pool))
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _ok(h: Harness, method: str, params: dict[str, Any]) -> Any:
    body = (await h.rpc(method, params)).json()
    assert body["ok"] is True, body
    return body["result"]


async def _titles(h: Harness, where: dict[str, Any] | None = None) -> list[str]:
    params: dict[str, Any] = {"table": "requests"}
    if where is not None:
        params["where"] = where
    rows = (await _ok(h, "store.query", params))["rows"]
    return sorted(r["title"] for r in rows)


async def test_each_person_gets_exactly_their_own_rows(own: Harness) -> None:
    for person, prefix in ((ANNA, "anna"), (BEN, "ben")):
        await own.login(person)
        rows = [{"title": f"{prefix}-1"}, {"title": f"{prefix}-2"}]
        await _ok(own, "store.insert", {"table": "requests", "rows": rows})

    await own.login(ANNA)
    assert await _titles(own) == ["anna-1", "anna-2"]
    # A direct bridge call with the app's own filter cannot widen the rows.
    assert await _titles(own, {"title": {"in": ["anna-1", "ben-1", "ben-2"]}}) == ["anna-1"]
    assert await _titles(own, {"title": {"contains": "ben"}}) == []

    await own.login(BEN)
    assert await _titles(own) == ["ben-1", "ben-2"]
    # Changes reach only own rows, too.
    changed = await _ok(
        own,
        "store.update",
        {"table": "requests", "where": {"title": "anna-1"}, "set": {"count": 1}},
    )
    assert changed == {"count": 0}
    removed = await _ok(
        own, "store.delete", {"table": "requests", "where": {"title": {"contains": "-"}}}
    )
    assert removed == {"count": 2}

    # A group with ``rows: all`` sees every remaining row.
    await own.login(LEAD)
    assert await _titles(own) == ["anna-1", "anna-2"]


async def test_figures_cover_exactly_the_own_rows(own: Harness) -> None:
    """``rows: own`` holds for counts, sums, keys and the mark of missing groups (ADR-0096)."""
    for person, numbers in ((ANNA, [1, 2]), (BEN, [40, 50, 60])):
        await own.login(person)
        rows = [{"title": f"{person.sub}-{n}", "count": n} for n in numbers]
        await _ok(own, "store.insert", {"table": "requests", "rows": rows})
    queries = [
        {"column": "count", "group_by": [{"column": "title"}], "limit": 2},
        {"where": {"title": {"contains": "ben"}}},
    ]

    async def figures() -> list[Any]:
        params = {"table": "requests", "queries": queries}
        results: list[Any] = (await _ok(own, "store.aggregate", params))["results"]
        return results

    await own.login(ANNA)
    mine, bens = await figures()
    assert [g["keys"] for g in mine["groups"]] == [["u-anna-1"], ["u-anna-2"]]
    assert mine["truncated"] is False
    assert mine["total"] == {"rows": 2, "n": 2, "sum": 3, "min": 1, "max": 2}
    assert bens["total"]["rows"] == 0

    await own.login(BEN)
    mine, _ = await figures()
    assert mine["truncated"] is True
    assert mine["total"] == {"rows": 3, "n": 3, "sum": 150, "min": 40, "max": 60}

    await own.login(LEAD)
    every, bens = await figures()
    assert every["total"]["sum"] == 153
    assert bens["total"]["rows"] == 3


async def test_rows_carry_the_owner_and_the_database_enforces_it(
    own: Harness,
    pool: AsyncConnectionPool[Any],  # noqa: F811
) -> None:
    await own.login(ANNA)
    await _ok(own, "store.insert", {"table": "requests", "rows": [{"title": "a"}]})
    schema = schema_name(APP_ID)
    async with pool.connection() as conn:
        result = await conn.execute(
            f'SELECT _owner_sub FROM "{schema}".requests'  # noqa: S608 - test-only identifier
        )
        assert [r[0] for r in await result.fetchall()] == ["u-anna"]
        result = await conn.execute(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = 'requests'",
            (schema,),
        )
        assert await result.fetchone() == (True, True)
        policies = await conn.execute(
            "SELECT policyname FROM pg_policies WHERE schemaname = %s AND tablename = 'requests'",
            (schema,),
        )
        assert [r[0] for r in await policies.fetchall()] == ["papaia_own_rows"]
    # The policy holds for a role that is not a superuser, independent of the
    # gateway's own filter: with another person set, the row is invisible.
    probe = f"rls_probe_{uuid.uuid4().hex[:8]}"
    async with pool.connection() as conn, conn.transaction(force_rollback=True):
        await conn.execute(f"CREATE ROLE {probe} NOLOGIN")
        await conn.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO {probe}')
        await conn.execute(f'GRANT SELECT ON "{schema}".requests TO {probe}')
        await conn.execute(f"SET LOCAL ROLE {probe}")
        counts = []
        for sub in ("u-ben", "u-anna", ""):
            await conn.execute("SELECT set_config('papaia.owner_sub', %s, true)", (sub,))
            result = await conn.execute(f'SELECT count(*) FROM "{schema}".requests')  # noqa: S608
            row = await result.fetchone()
            counts.append(row[0] if row else None)
        assert counts == [0, 1, 1]


async def test_old_tables_get_the_owner_column_and_old_rows_stay_unassigned(
    own: Harness,
    pool: AsyncConnectionPool[Any],  # noqa: F811
) -> None:
    """Rows from before ``_owner_sub`` are visible only to ``rows: all`` grants."""
    schema = schema_name(APP_ID)
    async with pool.connection() as conn:
        await conn.execute(f'CREATE SCHEMA "{schema}"')
        await conn.execute(
            f'CREATE TABLE "{schema}".requests ('  # noqa: S608 - test-only identifier
            "id uuid PRIMARY KEY DEFAULT gen_random_uuid(), _tenant text NOT NULL, "
            "_created_at timestamptz NOT NULL DEFAULT now(), "
            "_updated_at timestamptz NOT NULL DEFAULT now(), _created_by text, "
            "_label text NOT NULL, _readers jsonb NOT NULL DEFAULT '[]'::jsonb, title text)"
        )
        await conn.execute(
            f'INSERT INTO "{schema}".requests (_tenant, _label, title) '  # noqa: S608
            "VALUES (%s, 'internal', 'legacy')",
            (TENANT,),
        )
    await own.login(ANNA)
    assert await _titles(own) == []
    await own.login(LEAD)
    assert await _titles(own) == ["legacy"]
