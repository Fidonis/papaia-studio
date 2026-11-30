"""Release 0.2 migrations: forward, backward and forward again; models match the schema."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from papaia_studio_control_plane.migrations import alembic_config, downgrade_to, upgrade_head
from papaia_studio_control_plane.models import Base
from papaia_studio_control_plane.settings import Settings

_NEW_TABLES = {
    "subject_revocations",
    "wc_feed_items",
    "wc_objections",
    "reviewer_deputies",
    "kiosk_devices",
    "bundle_imports",
    "wc_digest_subscriptions",
    "wc_digest_mails",
    "tenant_branding",
}


async def _tables(settings: Settings) -> set[str]:
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return {str(r[0]) for r in rows}
    finally:
        await engine.dispose()


async def _diff(settings: Settings) -> list[Any]:
    def compare(conn: Connection) -> list[Any]:
        context = MigrationContext.configure(conn, opts={"compare_type": True})
        return list(compare_metadata(context, Base.metadata))

    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(compare)
    finally:
        await engine.dispose()


async def test_migrations_roundtrip(settings: Settings, tmp_path: Path) -> None:
    """0005-0024 revert to 0004 and apply again without loss of the 0.1 schema."""
    assert await _tables(settings) >= _NEW_TABLES
    await asyncio.to_thread(downgrade_to, settings, "0004")
    tables = await _tables(settings)
    assert not (_NEW_TABLES & tables)
    assert {"apps", "connectors", "subject_requests"} <= tables
    await asyncio.to_thread(upgrade_head, settings)
    assert await _tables(settings) >= _NEW_TABLES


_INSERT_DEPUTY = (
    "INSERT INTO reviewer_deputies (id, tenant_id, principal_sub, deputy_sub, roles,"
    " valid_from, valid_until) VALUES (gen_random_uuid(), 'acme', 'u-a', 'u-b',"
    " '[\"team_reviewer\"]', '2026-11-01T00:00:00Z', :until)"
)


async def test_deputy_periods_are_kept_and_the_limit_moves_to_the_api(
    settings: Settings,
) -> None:
    """0017 kept long entries; 0021 drops the fixed check (the API enforces the setting)."""
    await asyncio.to_thread(downgrade_to, settings, "0016")
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.begin() as conn:
            for until in (datetime(2027, 4, 30, tzinfo=UTC), datetime(2026, 11, 15, tzinfo=UTC)):
                await conn.execute(text(_INSERT_DEPUTY), {"until": until})
        await asyncio.to_thread(command.upgrade, alembic_config(settings), "0020")
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(
                    text(_INSERT_DEPUTY), {"until": datetime(2027, 1, 30, 0, 0, 1, tzinfo=UTC)}
                )
        await asyncio.to_thread(upgrade_head, settings)
        async with engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT to_char(valid_until AT TIME ZONE 'UTC', 'YYYY-MM-DD')"
                    " FROM reviewer_deputies ORDER BY valid_until"
                )
            )
            assert [r[0] for r in rows] == ["2026-11-15", "2027-04-30"]
        # Parental leave up to three years: the database no longer caps the period.
        async with engine.begin() as conn:
            await conn.execute(text(_INSERT_DEPUTY), {"until": datetime(2029, 10, 31, tzinfo=UTC)})
        await asyncio.to_thread(downgrade_to, settings, "0020")
        async with engine.connect() as conn:
            kept = await conn.execute(text("SELECT count(*) FROM reviewer_deputies"))
            assert kept.scalar_one() == 3
        await asyncio.to_thread(upgrade_head, settings)
    finally:
        await engine.dispose()


async def test_models_match_migrations(settings: Settings) -> None:
    """The ORM models and the migrated schema agree (no forgotten column or index)."""
    assert await _diff(settings) == []
