"""Entries of app tables assigned to a person and not confirmed yet (ADR-0104).

They are the task "assigned entry" in "Meine Aufgaben": computed per request
from the rows themselves, so there is no second record of who works on what.
The entry leaves the list with its first confirmation, when it is taken back
or given to somebody else, and when the person can no longer open the app.

Only the row's id and the time of the assignment are read. The control plane
may read app stores for search and erasure already (:mod:`.subjects`); a store
it cannot read, or a table the gateway has not created yet, gives no task.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.models import App, Release
from papaia_studio_control_plane.services.apps import visible_release
from papaia_studio_control_plane.services.common import owner_subs
from papaia_studio_control_plane.services.subjects import (
    ASSIGNEE_COLUMN,
    ROW_KEY_COLUMN,
    TRAIL_COLUMN,
    existing_columns,
    store_schema_name,
    store_table,
)
from papaia_studio_core.manifest import StoreTable, manifest_from_mapping

__all__ = ["AssignedEntry", "unconfirmed"]

_LOG = logging.getLogger(__name__)
#: Apps people work with; a stopped app gives no task.
_STATES = ("released", "in_review", "frozen")
#: Entries per table that are listed one by one.
MAX_PER_TABLE = 100


@dataclass(frozen=True, slots=True)
class AssignedEntry:
    """One entry that waits for the person's first confirmation; no content."""

    app: App
    table: str
    row_id: str
    assigned_at: datetime | None
    #: Screen of the app that lists the person's entries, when the app names it.
    screen: str | None


async def unconfirmed(session: AsyncSession, actor: Actor) -> list[AssignedEntry]:
    """Entries assigned to the caller without any confirmation, in apps they may open."""
    rows = (
        await session.execute(
            select(App, Release)
            .join(Release, Release.id == App.current_release_id)
            .where(
                App.tenant_id == actor.tenant,
                App.state.in_(_STATES),
                func.jsonb_path_exists(
                    cast(Release.manifest, JSONB),
                    cast("$.spec.store.tables[*].assignment ? (@ != null)", JSONPATH),
                ),
            )
            .order_by(App.id)
        )
    ).all()
    found: list[AssignedEntry] = []
    for app, release in rows:
        if (
            await visible_release(session, actor, app) is None
            and actor.sub not in (await owner_subs(session, app)).values()
        ):
            continue
        for table in manifest_from_mapping(release.manifest).spec.store.tables:
            if table.assignment is not None:
                found += await _of_table(session, actor, app, table, table.assignment.confirm)
    return found


async def _of_table(
    session: AsyncSession, actor: Actor, app: App, table: StoreTable, confirm: Sequence[str]
) -> list[AssignedEntry]:
    schema = store_schema_name(uuid.UUID(str(app.id)))
    existing = await existing_columns(session, schema, table.name)
    if existing is None or not {ASSIGNEE_COLUMN, TRAIL_COLUMN, "_tenant", *confirm} <= existing:
        return []
    store = store_table(
        schema, table.name, [ASSIGNEE_COLUMN, TRAIL_COLUMN, "_tenant", "_created_at", *confirm]
    )
    query = (
        select(
            cast(store.c[ROW_KEY_COLUMN], Text),
            func.jsonb_path_query_array(
                cast(store.c[TRAIL_COLUMN], JSONB),
                cast('$[*] ? (@.kind == "assigned").at', JSONPATH),
            ),
        )
        .where(
            store.c["_tenant"] == actor.tenant,
            store.c[ASSIGNEE_COLUMN] == actor.sub,
            *(store.c[name].is_(None) for name in confirm),
        )
        .order_by(store.c["_created_at"].desc())
        .limit(MAX_PER_TABLE)
    )
    try:
        async with session.begin_nested():
            rows = (await session.execute(query)).all()
    except DBAPIError:
        _LOG.warning("assigned entries of app %s cannot be read", app.id)
        return []
    screen = table.assignment.screen if table.assignment is not None else None
    return [
        AssignedEntry(
            app, table.name, str(key), datetime.fromisoformat(times[-1]) if times else None, screen
        )
        for key, times in rows
    ]
