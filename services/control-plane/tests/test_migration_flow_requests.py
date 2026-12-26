"""Migrations 0033 to 0035 run forward from the last release on a filled database (ADR-0092)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from papaia_studio_control_plane.migrations import downgrade_to, upgrade_head
from papaia_studio_control_plane.settings import Settings

#: Schema revision of the last release (0.2.0).
LAST_RELEASE = "0032"
_ERASURE = text(
    "INSERT INTO me_erasures (id, tenant_id, sub, category, receipt_id, operation_id, deleted,"
    " app_ids, executed_at) VALUES (gen_random_uuid(), 'acme', 'u-anna', :category, :receipt,"
    " 'op', 3, '[]', now())"
)


async def test_the_upgrade_keeps_every_row_and_adds_the_tables(
    flow: Any, settings: Settings
) -> None:
    app_id = (await flow.create_app())["id"]
    await flow.commit(app_id, {"index.html": "<!doctype html>"})
    # No connection is kept: a cached statement does not survive a changed table.
    engine = create_async_engine(settings.database_url.get_secret_value(), poolclass=NullPool)

    async def rows(table: str) -> list[Any]:
        async with engine.connect() as conn:
            found = await conn.execute(text(f"SELECT * FROM {table} ORDER BY 1"))  # noqa: S608
            return [dict(row) for row in found.mappings()]

    async def add(category: str, receipt: str) -> None:
        async with engine.begin() as conn:
            await conn.execute(_ERASURE, {"category": category, "receipt": receipt})

    try:
        await asyncio.to_thread(downgrade_to, settings, LAST_RELEASE)
        await add("favourites", "r-1")
        with pytest.raises(IntegrityError):
            await add("started_processes", "r-2")
        tables = ("apps", "commits", "drafts", "principals", "trail_events", "me_erasures")
        before = {table: await rows(table) for table in tables}
        assert before["apps"] and before["trail_events"] and before["me_erasures"]

        await asyncio.to_thread(upgrade_head, settings)
        after = {table: await rows(table) for table in tables}
        # The level comes with the person's next sign-in (0035).
        assert [person.pop("qualification") for person in after["principals"]] == [None] * len(
            before["principals"]
        )
        # Only a copy has an origin (0038).
        assert [app.pop("origin") for app in after["apps"]] == [None] * len(before["apps"])
        assert after == before
        assert await rows("flow_run_starts") == await rows("flow_enable_requests") == []
        await add("started_processes", "r-2")
        # A second run changes nothing.
        await asyncio.to_thread(upgrade_head, settings)
        assert len(await rows("me_erasures")) == 2
    finally:
        await engine.dispose()
