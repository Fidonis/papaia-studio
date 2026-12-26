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
first one; a version approved there says nothing about the copy.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.gitstore import GitStoreError
from papaia_studio_control_plane.models import App, Commit, Release, Review

__all__ = ["IMPORT_VIA", "Behind", "commits_behind", "contains_upload"]

#: Commits made from an uploaded file or archive (``services/imports.py``).
IMPORT_VIA = "upload"
#: Copies of copies followed; a longer chain counts as unknown.
MAX_COPIES = 50


@dataclass(frozen=True, slots=True)
class Behind:
    """Commits per app, the app itself first; ``complete`` is false when a copy's origin is gone."""

    commits: tuple[tuple[uuid.UUID, frozenset[str]], ...]
    complete: bool = True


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
    found = [(app.id, frozenset(own.commits))]
    copy, reaches_start = app, own.reaches_start
    while reaches_start and copy.forked_from_app_id is not None and copy.forked_from_commit:
        source = await session.get(App, copy.forked_from_app_id)
        if source is None or source.tenant_id != app.tenant_id or len(found) > MAX_COPIES:
            return Behind(tuple(found), complete=False)
        try:
            earlier = await asyncio.to_thread(
                ctx.git.commits_behind, app.tenant_id, str(source.id), copy.forked_from_commit, []
            )
        except GitStoreError:
            return Behind(tuple(found), complete=False)
        found.append((source.id, frozenset(earlier.commits)))
        copy, reaches_start = source, True
    return Behind(tuple(found))


async def contains_upload(ctx: AppContext, session: AsyncSession, app: App, sha: str) -> bool:
    """Whether ``sha`` contains uploaded work no review approved; an unknown origin counts too."""
    behind = await commits_behind(ctx, session, app, sha)
    if not behind.complete:
        return True
    for app_id, commits in behind.commits:
        uploaded = await session.execute(
            select(Commit.sha).where(
                Commit.tenant_id == app.tenant_id,
                Commit.app_id == app_id,
                Commit.via == IMPORT_VIA,
            )
        )
        if not commits.isdisjoint(uploaded.scalars()):
            return True
    return False
