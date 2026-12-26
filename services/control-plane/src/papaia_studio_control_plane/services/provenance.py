"""Whose work is in a version, beyond what a review approved (ADR-0109).

Two questions share one answer: does the version contain an uploaded file
nobody looked at, and who wrote what is reviewed now (separation of duties)?
Both ask for the **commits behind** a version: those since the approved
versions it builds on, and those that brought in a file no approved version
contains. "An approved version came later" is no answer: an older commit is in
the history of the approved version, and its content may have been replaced
before anybody looked. Neither is the history alone: a new draft and a
restored state start commits without the history of their files.

A copy of an app goes on with the app it was copied from, and so on to the
first one; a version approved there says nothing about the copy. What the check needs
of those apps is kept with the copy when it is made (:data:`App.origin`): the
authors as pseudonyms of the trail, and whether an uploaded file is among it.
The copy can then be decided after the original was erased, and holds no
account id of anybody who worked on it.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.gitstore import GitStoreError
from papaia_studio_control_plane.models import App, Commit, Release, Review
from papaia_studio_control_plane.services.principals import identity_links

__all__ = [
    "IMPORT_VIA",
    "Behind",
    "Origin",
    "commits_behind",
    "contains_upload",
    "keep_origins",
    "names_of",
    "origin_at",
]

#: Commits made from an uploaded file or archive (``services/imports.py``).
IMPORT_VIA = "upload"
#: Copies of copies followed where nothing was kept; a longer chain counts as unknown.
MAX_COPIES = 50


@dataclass(frozen=True, slots=True)
class Origin:
    """What a copy brought along; ``complete`` is false when an app before it is gone."""

    authors: frozenset[str] = frozenset()
    uploaded: bool = False
    complete: bool = True

    def to_dict(self) -> dict[str, object]:
        """The stored shape (``App.origin``)."""
        return {"authors": sorted(self.authors), "uploaded": self.uploaded}


@dataclass(frozen=True, slots=True)
class Behind:
    """Commits of the app itself, and what it was copied with if that is still in it."""

    commits: frozenset[str]
    origin: Origin = Origin()


async def _approved(session: AsyncSession, app: App, without: uuid.UUID | None) -> list[str]:
    query = (
        select(Release.commit_sha)
        .join(Review, Review.release_id == Release.id)
        .where(
            Release.tenant_id == app.tenant_id,
            Release.app_id == app.id,
            Review.status == "approved",
        )
        .distinct()
    )
    if without is not None:
        query = query.where(Release.id != without)
    return list((await session.execute(query)).scalars())


async def commits_behind(
    ctx: AppContext, session: AsyncSession, app: App, sha: str, *, without: uuid.UUID | None = None
) -> Behind:
    """The commits whose work is in ``sha`` and in no approved version of ``app``.

    ``without``: a version whose own approvals do not count (the one under review).
    """
    own = await asyncio.to_thread(
        ctx.git.commits_behind,
        app.tenant_id,
        str(app.id),
        sha,
        await _approved(session, app, without),
    )
    if not own.reaches_start:
        return Behind(own.commits)
    return Behind(own.commits, await _origin_of(ctx, session, app, MAX_COPIES))


async def _origin_of(ctx: AppContext, session: AsyncSession, app: App, left: int) -> Origin:
    """What was kept with ``app`` when it was copied; for older copies, read from the original."""
    if app.origin is not None:
        return Origin(
            frozenset(str(a) for a in app.origin.get("authors") or ()),
            bool(app.origin.get("uploaded")),
        )
    if app.forked_from_app_id is None or not app.forked_from_commit:
        return Origin()
    source = await session.get(App, app.forked_from_app_id)
    if source is None or source.tenant_id != app.tenant_id or left <= 0:
        return Origin(complete=False)
    return await origin_at(ctx, session, source, app.forked_from_commit, left=left - 1)


async def origin_at(
    ctx: AppContext, session: AsyncSession, source: App, sha: str, *, left: int = MAX_COPIES
) -> Origin:
    """What a copy of ``source`` at ``sha`` brings along, approved there or not."""
    before = await _origin_of(ctx, session, source, left)
    try:
        found = await asyncio.to_thread(
            ctx.git.commits_behind, source.tenant_id, str(source.id), sha, []
        )
    except GitStoreError:
        return replace(before, complete=False)
    rows = (
        await session.execute(
            select(Commit.sha, Commit.author_sub, Commit.co_author_subs, Commit.via).where(
                Commit.tenant_id == source.tenant_id,
                Commit.app_id == source.id,
                Commit.sha.in_(found.commits),
            )
        )
    ).all()
    subs = {str(s) for _, author, others, _ in rows for s in (author, *others)}
    names = await names_of(ctx, session, source.tenant_id, subs)
    return Origin(
        before.authors.union(*names.values()),
        before.uploaded or any(via == IMPORT_VIA for *_, via in rows),
        # A commit without an index entry has an unknown author.
        before.complete and {sha for sha, *_ in rows} == found.commits,
    )


async def names_of(
    ctx: AppContext, session: AsyncSession, tenant: str, subs: Iterable[str]
) -> dict[str, frozenset[str]]:
    """How each account appears among the authors of an origin: itself, and its person."""
    wanted = set(subs)
    people = await identity_links(session, tenant, wanted)
    return {
        sub: frozenset(
            ctx.trail.pseudonym(tenant, name)
            for name in (sub, *([f"person:{people[sub]}"] if sub in people else []))
        )
        for sub in wanted
    }


async def keep_origins(
    ctx: AppContext, session: AsyncSession, tenant: str, source_id: uuid.UUID
) -> None:
    """Before an app is erased: keep its part with copies made before this was stored."""
    copies = await session.execute(
        select(App).where(
            App.tenant_id == tenant, App.forked_from_app_id == source_id, App.origin.is_(None)
        )
    )
    for copy in copies.scalars():
        origin = await _origin_of(ctx, session, copy, MAX_COPIES)
        if origin.complete:
            copy.origin = origin.to_dict()
    await session.flush()


async def contains_upload(ctx: AppContext, session: AsyncSession, app: App, sha: str) -> bool:
    """Whether ``sha`` contains uploaded work no review approved; an unknown origin counts too."""
    behind = await commits_behind(ctx, session, app, sha)
    if behind.origin.uploaded or not behind.origin.complete:
        return True
    uploaded = await session.execute(
        select(Commit.sha).where(
            Commit.tenant_id == app.tenant_id, Commit.app_id == app.id, Commit.via == IMPORT_VIA
        )
    )
    return not behind.commits.isdisjoint(uploaded.scalars())
