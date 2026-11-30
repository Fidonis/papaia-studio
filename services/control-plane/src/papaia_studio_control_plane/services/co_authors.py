"""Co-authors of an app (S-14 Nr. 2, STU-11-A5).

An owner invites a co-author ("Mitautor einladen") by account id, chosen with
the people search. The relation grants nothing: a co-author does not gain
access to drafts, releases or data. What it changes is attribution: every
commit made while the person is listed names them in ``co_author_subs``, so
separation of duties treats them as an author of that version. With four
eyes on they cannot review it; with four eyes off a co-author holding the
reviewer role may approve, flagged ``selbstfreigabe: true`` (E-18).

Every change is a governance-trail event with the co-author pseudonymised.
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, AppCoAuthor, PrincipalRecord
from papaia_studio_control_plane.services.common import owner_subs

__all__ = ["MAX_CO_AUTHORS", "add", "co_author_subs", "listing", "remove"]

#: Upper bound per app; a longer list is a team, not co-authorship.
MAX_CO_AUTHORS = 20


async def co_author_subs(session: AsyncSession, app: App) -> list[str]:
    """Account ids of the app's co-authors, sorted."""
    rows = await session.execute(
        select(AppCoAuthor.sub)
        .where(AppCoAuthor.tenant_id == app.tenant_id, AppCoAuthor.app_id == app.id)
        .order_by(AppCoAuthor.sub)
    )
    return list(rows.scalars())


async def listing(session: AsyncSession, app: App) -> list[tuple[str, str | None]]:
    """``(sub, display name)`` of the co-authors, sorted by account id."""
    rows = await session.execute(
        select(AppCoAuthor.sub, PrincipalRecord.display_name)
        .outerjoin(
            PrincipalRecord,
            (PrincipalRecord.tenant_id == AppCoAuthor.tenant_id)
            & (PrincipalRecord.sub == AppCoAuthor.sub),
        )
        .where(AppCoAuthor.tenant_id == app.tenant_id, AppCoAuthor.app_id == app.id)
        .order_by(AppCoAuthor.sub)
    )
    return [(sub, name) for sub, name in rows.all()]


async def add(
    ctx: AppContext, session: AsyncSession, actor: Actor, app: App, sub: str
) -> str | None:
    """Invite ``sub``; returns the display name. The caller checked ownership."""
    if sub in (await owner_subs(session, app)).values():
        raise unprocessable("co_author_is_owner", "Owners are authors already.")
    record = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == app.tenant_id,
                PrincipalRecord.sub == sub,
                PrincipalRecord.active.is_(True),
                PrincipalRecord.account_type == "personal",
            )
        )
    ).scalar_one_or_none()
    if record is None:
        raise unprocessable("co_author_unknown", "No active person has this account id.")
    current = await co_author_subs(session, app)
    if sub in current:
        raise conflict("co_author_exists", "This person is a co-author already.")
    if len(current) >= MAX_CO_AUTHORS:
        raise unprocessable("co_authors_limit", f"An app has at most {MAX_CO_AUTHORS} co-authors.")
    now = ctx.clock()
    session.add(
        AppCoAuthor(
            tenant_id=app.tenant_id, app_id=app.id, sub=sub, added_by=actor.sub, created_at=now
        )
    )
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.APP_CO_AUTHOR_ADDED,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id)},
        data={"co_author": await ctx.trail.pseudonymize(session, app.tenant_id, sub)},
    )
    await session.flush()
    return record.display_name


async def remove(ctx: AppContext, session: AsyncSession, actor: Actor, app: App, sub: str) -> None:
    """Remove a co-author; earlier commits keep naming them (history is not rewritten)."""
    result = await session.execute(
        delete(AppCoAuthor).where(
            AppCoAuthor.tenant_id == app.tenant_id,
            AppCoAuthor.app_id == app.id,
            AppCoAuthor.sub == sub,
        )
    )
    if not getattr(result, "rowcount", 0):
        raise not_found("co_author")
    await ctx.trail.append(
        session,
        tenant=app.tenant_id,
        event_type=TrailEventType.APP_CO_AUTHOR_REMOVED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"app_id": str(app.id)},
        data={"co_author": await ctx.trail.pseudonymize(session, app.tenant_id, sub)},
    )
