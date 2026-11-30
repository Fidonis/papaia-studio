"""Favourites and recently used apps of one person (ADR-0063).

Privacy rules, in the order they matter:

* **Only the person.** Every function takes the caller's own subject; there
  is no parameter for another person's lists, and no report, export or
  owner view reads this table. Owners never learn who starred or opened
  their app.
* **No usage log.** "Recently used" keeps the last :data:`MAX_RECENT` apps a
  person opened, ordered by a per-person counter. No time, no count; every
  write trims the list, so it never grows into a history.
* **No oracle.** Starring an app the caller cannot open answers 404 like any
  other unknown app, and the lists only ever return apps the caller can open
  *now*: when access ends, the entry disappears from the answer (and the
  row is removed on the next write).
* **Gone with the person and the app.** Rows are deleted when the app is
  deleted (foreign key) and when the person leaves (:func:`forget`).
* **The person decides.** With ``remember_recent`` switched off in the
  personal area (S-23) no launch is recorded at all.
* **Erased stays erased, added again stays added.** A deletion in the
  personal area is journalled (``me_erasures``) and applied again after a
  restore. When the person stars or opens an app again after such a
  deletion, the app leaves the journal entry, so a later restore and
  reapply never removes the new entry.
"""

from __future__ import annotations

import uuid
from typing import Literal

from sqlalchemy import String, delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.errors import ProblemError, not_found
from papaia_studio_control_plane.models import MeErasure, MePreference, PersonalApp
from papaia_studio_control_plane.services.runner import VisibleApp, visible_apps

__all__ = [
    "MAX_FAVOURITES",
    "MAX_RECENT",
    "PersonalLists",
    "add_favourite",
    "clear_recent",
    "counts",
    "forget",
    "lists",
    "note_use",
    "remembers_recent",
    "remove_favourite",
]

#: Upper bound of favourites per person (the 51st star is refused).
MAX_FAVOURITES = 50
#: Length of the "recently used" list.
MAX_RECENT = 8

Kind = Literal["favourite", "recent"]
#: The personal-area category whose erasures list entries of a kind (S-23).
_ERASURE_CATEGORY: dict[str, str] = {"favourite": "favourites", "recent": "recent_apps"}


class PersonalLists:
    """The caller's favourites and recently used apps, newest first, only apps they can open."""

    __slots__ = ("favourites", "recent")

    def __init__(self, favourites: list[VisibleApp], recent: list[VisibleApp]) -> None:
        self.favourites = favourites
        self.recent = recent


async def _rows(session: AsyncSession, actor: Actor, kind: Kind) -> list[PersonalApp]:
    return list(
        (
            await session.execute(
                select(PersonalApp)
                .where(
                    PersonalApp.tenant_id == actor.tenant,
                    PersonalApp.sub == actor.sub,
                    PersonalApp.kind == kind,
                )
                .order_by(PersonalApp.seq.desc())
            )
        ).scalars()
    )


async def _next_seq(session: AsyncSession, actor: Actor) -> int:
    current = (
        await session.execute(
            select(func.max(PersonalApp.seq)).where(
                PersonalApp.tenant_id == actor.tenant, PersonalApp.sub == actor.sub
            )
        )
    ).scalar_one()
    return int(current or 0) + 1


async def lists(session: AsyncSession, actor: Actor) -> PersonalLists:
    """Both lists, limited to apps the caller may open now."""
    openable = {item.app.id: item for item in await visible_apps(session, actor)}
    favourites = [
        openable[row.app_id]
        for row in await _rows(session, actor, "favourite")
        if row.app_id in openable
    ]
    recent = [
        openable[row.app_id]
        for row in await _rows(session, actor, "recent")
        if row.app_id in openable
    ]
    return PersonalLists(favourites, recent[:MAX_RECENT])


async def _openable(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> VisibleApp:
    for item in await visible_apps(session, actor):
        if item.app.id == app_id:
            return item
    raise not_found("app")


async def add_favourite(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> None:
    """Star an app the caller may open (idempotent; 404 for any other app)."""
    await _openable(session, actor, app_id)
    rows = await _rows(session, actor, "favourite")
    if any(row.app_id == app_id for row in rows):
        return
    if len(rows) >= MAX_FAVOURITES:
        raise ProblemError(
            409,
            "too_many_favourites",
            f"At most {MAX_FAVOURITES} favourites; remove one first.",
        )
    session.add(
        PersonalApp(
            tenant_id=actor.tenant,
            sub=actor.sub,
            kind="favourite",
            app_id=app_id,
            seq=await _next_seq(session, actor),
        )
    )
    await _unjournal(session, actor, "favourite", app_id)


async def remove_favourite(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> None:
    """Remove a star (idempotent; also for apps the caller can no longer open)."""
    await session.execute(
        delete(PersonalApp).where(
            PersonalApp.tenant_id == actor.tenant,
            PersonalApp.sub == actor.sub,
            PersonalApp.kind == "favourite",
            PersonalApp.app_id == app_id,
        )
    )


async def remembers_recent(session: AsyncSession, tenant: str, sub: str) -> bool:
    """Whether the person lets Studio keep their recently used apps (default yes)."""
    chosen = (
        await session.execute(
            select(MePreference.remember_recent).where(
                MePreference.tenant_id == tenant, MePreference.sub == sub
            )
        )
    ).scalar_one_or_none()
    return chosen is not False


async def note_use(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> None:
    """Move ``app_id`` to the top of the caller's recent list and trim the list.

    Called when the shell launches an app for the caller, after the launch
    was allowed; so only apps the caller could open ever enter the list.
    Nothing is recorded while the caller switched the list off.
    """
    if not await remembers_recent(session, actor.tenant, actor.sub):
        return
    seq = await _next_seq(session, actor)
    rows = await _rows(session, actor, "recent")
    existing = next((row for row in rows if row.app_id == app_id), None)
    if existing is not None:
        existing.seq = seq
    else:
        session.add(
            PersonalApp(
                tenant_id=actor.tenant, sub=actor.sub, kind="recent", app_id=app_id, seq=seq
            )
        )
        await _unjournal(session, actor, "recent", app_id)
    kept = [app_id] + [row.app_id for row in rows if row.app_id != app_id][: MAX_RECENT - 1]
    stale = [row.id for row in rows if row.app_id not in kept]
    if stale:
        await session.execute(delete(PersonalApp).where(PersonalApp.id.in_(stale)))


async def _unjournal(session: AsyncSession, actor: Actor, kind: Kind, app_id: uuid.UUID) -> None:
    """Take ``app_id`` out of the person's erasure journal of ``kind``: it was added again."""
    entry = literal(str(app_id), String)
    await session.execute(
        update(MeErasure)
        .where(
            MeErasure.tenant_id == actor.tenant,
            MeErasure.sub == actor.sub,
            MeErasure.category == _ERASURE_CATEGORY[kind],
            MeErasure.app_ids.op("?")(entry),
        )
        .values(app_ids=MeErasure.app_ids.op("-", return_type=JSONB)(entry))
    )


async def clear_recent(session: AsyncSession, actor: Actor) -> None:
    """Forget the caller's recently used apps."""
    await session.execute(
        delete(PersonalApp).where(
            PersonalApp.tenant_id == actor.tenant,
            PersonalApp.sub == actor.sub,
            PersonalApp.kind == "recent",
        )
    )


async def forget(session: AsyncSession, tenant: str, sub: str) -> None:
    """Delete both lists of a person (leaver, ADR-0063)."""
    await session.execute(
        delete(PersonalApp).where(PersonalApp.tenant_id == tenant, PersonalApp.sub == sub)
    )


async def counts(session: AsyncSession, actor: Actor) -> tuple[int, int]:
    """Number of the caller's favourites and recent entries, for "My data"."""
    rows = (
        await session.execute(
            select(PersonalApp.kind, func.count())
            .where(PersonalApp.tenant_id == actor.tenant, PersonalApp.sub == actor.sub)
            .group_by(PersonalApp.kind)
        )
    ).all()
    by_kind = {str(kind): int(n) for kind, n in rows}
    return by_kind.get("favourite", 0), by_kind.get("recent", 0)
