"""Restoring an older version keeps the app's data consistent (STU-09, STU-10; spec S-11, S-12).

Data belongs to the app, not to a version. Restoring version 1 after version 2
added a column creates a new release with version 1's manifest: every row
stays, the app sees the columns version 1 declares, and the values of the
newer column stay in the database. Restoring version 2 again shows them
unchanged. Nothing is dropped or rewritten on the way.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from gateway_testkit import (
    APP_ID,
    FakeControlPlane,
    Harness,
    build_harness,
    manifest_dict,
    release_doc,
    without_llm,
)
from psycopg import sql
from psycopg_pool import AsyncConnectionPool
from test_postgres import database, pool  # noqa: F401 - shared fixtures

from papaia_studio_gateway.store import AppStore, schema_name

pytestmark = pytest.mark.postgres


def _plain() -> dict[str, Any]:
    # The store's own mechanics: without model access, so reading the table
    # does not mark the frame and the later update runs (PLT-60, ADR-0082).
    return without_llm(manifest_dict())


def _with_note() -> dict[str, Any]:
    manifest = _plain()
    manifest["spec"]["store"]["tables"][0]["columns"].append({"name": "note", "type": "text"})
    return manifest


@pytest.fixture
async def versions(pool: AsyncConnectionPool[Any]) -> AsyncIterator[Harness]:  # noqa: F811
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=_plain(), release_id="r1"))
    cp.add_release(release_doc(manifest=_with_note(), release_id="r2"))
    # r3 restores r1, r4 restores r2: same manifests, new release ids.
    cp.add_release(release_doc(manifest=_plain(), release_id="r3"))
    cp.add_release(release_doc(manifest=_with_note(), release_id="r4"))
    h = build_harness(cp, store=AppStore(pool))
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _ok(h: Harness, method: str, params: dict[str, Any], version: str) -> Any:
    body = (await h.rpc(method, params, version=version)).json()
    assert body["ok"] is True, body
    return body["result"]


async def _rows(h: Harness, version: str) -> list[dict[str, Any]]:
    result = await _ok(h, "store.query", {"table": "requests"}, version)
    return sorted(result["rows"], key=lambda r: str(r["title"]))


async def test_restore_keeps_rows_and_newer_columns(
    versions: Harness,
    pool: AsyncConnectionPool[Any],  # noqa: F811
) -> None:
    h = versions
    await h.login()
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "a", "count": 1}]}, "r1")
    await _ok(
        h,
        "store.insert",
        {"table": "requests", "rows": [{"title": "b", "count": 2, "note": "keep me"}]},
        "r2",
    )
    before = await _rows(h, "r2")
    assert [(r["title"], r["note"]) for r in before] == [("a", None), ("b", "keep me")]

    # Restore version 1: same rows and ids, the newer column is not visible.
    restored = await _rows(h, "r3")
    assert [r["id"] for r in restored] == [r["id"] for r in before]
    assert [(r["title"], r["count"]) for r in restored] == [("a", 1), ("b", 2)]
    assert all("note" not in r for r in restored)
    # Writing under the restored version works and leaves the hidden column alone.
    await _ok(
        h,
        "store.update",
        {"table": "requests", "where": {"title": "b"}, "set": {"count": 3}},
        "r3",
    )

    # The column is still in the database with its value.
    async with pool.connection() as conn:
        statement = sql.SQL("SELECT note FROM {}.requests WHERE title = %s").format(
            sql.Identifier(schema_name(APP_ID))
        )
        result = await conn.execute(statement, ("b",))
        assert await result.fetchone() == ("keep me",)

    # Restoring version 2 again shows the value unchanged, with the newer count.
    again = await _rows(h, "r4")
    assert [(r["title"], r["count"], r["note"]) for r in again] == [
        ("a", 1, None),
        ("b", 3, "keep me"),
    ]
