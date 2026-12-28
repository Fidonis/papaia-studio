"""What an emergency stop can be aimed at, by name (spec 6.5).

Whoever holds only the ``killswitch`` role may read neither the inventory nor
the account list nor the catalog, and must not have to: in an incident nobody
has the id of an app at hand. This lookup gives that role names and ids of what
exists and nothing else: no address, no definition, no right, no state. People
are found only among the owners of apps, because an ``owner`` switch stops
nothing for anybody else; the account list stays closed.

The level ``scope`` takes a pattern and ``tenant`` the own tenant, so neither
has a list.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import ColumnElement, Select, and_, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    Connector,
    DataView,
    PrincipalRecord,
    Release,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_core.platform_services import parse_origin

__all__ = ["LIMIT", "ListedLevel", "Target", "find"]

type ListedLevel = Literal["app", "release", "owner", "connector", "source", "view"]

#: Matches per answer; the rest is reached by typing more of the name.
LIMIT = 20


@dataclass(frozen=True, slots=True)
class Target:
    """One possible target: ``id`` is what the switch stores, ``name`` what people call it."""

    id: str
    name: str
    #: Short name of the app, to tell apps of the same name apart (app and release).
    slug: str | None = None
    release_number: int | None = None


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _app_words(q: str, *, numbered: bool) -> ColumnElement[bool]:
    """Every word in the name or short name; a number also names a version (``KPI 3``)."""
    parts: list[ColumnElement[bool]] = []
    for word in q.split():
        found = [
            App.name.icontains(word, autoescape=True),
            App.slug.icontains(word, autoescape=True),
        ]
        if numbered and word.isascii() and word.isdigit() and len(word) < 10:  # noqa: PLR2004 - int4
            found.append(Release.number == int(word))
        parts.append(or_(*found))
    return and_(*parts) if parts else App.state != "archived"


def _apps(tenant: str, q: str) -> Select[*tuple[Any, ...]]:
    # An archived app no longer runs; it is found by its id only.
    wanted = _uuid(q)
    return (
        select(App.id, App.name, App.slug)
        .where(
            App.tenant_id == tenant,
            or_(
                and_(App.state != "archived", _app_words(q, numbered=False)),
                App.id == wanted if wanted else false(),
            ),
        )
        .order_by(func.lower(App.name), App.slug)
    )


def _releases(tenant: str, q: str) -> Select[*tuple[Any, ...]]:
    wanted = _uuid(q)
    return (
        select(Release.id, App.name, App.slug, Release.number)
        .join(App, and_(App.id == Release.app_id, App.tenant_id == Release.tenant_id))
        .where(
            Release.tenant_id == tenant,
            or_(
                and_(App.state != "archived", _app_words(q, numbered=True)),
                Release.id == wanted if wanted else false(),
            ),
        )
        # What people have open comes first, then the history of each app.
        .order_by(
            (Release.id == func.coalesce(App.current_release_id, App.id)).desc(),
            func.lower(App.name),
            App.slug,
            Release.number.desc(),
        )
    )


def _owners(tenant: str, q: str) -> Select[*tuple[Any, ...]]:
    name = func.coalesce(PrincipalRecord.display_name, AppOwner.sub)
    words = [PrincipalRecord.display_name.icontains(w, autoescape=True) for w in q.split()]
    query = (
        select(AppOwner.sub, name.label("name"))
        .distinct()
        .join(
            PrincipalRecord,
            and_(
                PrincipalRecord.tenant_id == AppOwner.tenant_id,
                PrincipalRecord.sub == AppOwner.sub,
            ),
            isouter=True,
        )
        .where(AppOwner.tenant_id == tenant)
        .order_by("name", AppOwner.sub)
    )
    return query.where(or_(and_(*words), AppOwner.sub == q)) if words else query


def _named(
    model: type[Connector] | type[DataView], tenant: str, q: str
) -> Select[*tuple[Any, ...]]:
    words = [model.name.icontains(w, autoescape=True) for w in q.split()]
    return (
        select(model.name, model.name.label("title"))
        .where(model.tenant_id == tenant, *words)
        .order_by(model.name)
    )


async def _sources(session: AsyncSession, tenant: str, q: str) -> list[Target]:
    """Add-ons and their entries that a connection comes from; an offer alone reaches nothing."""
    origins = await session.execute(
        select(Connector.origin)
        .distinct()
        .where(Connector.tenant_id == tenant, Connector.origin.is_not(None))
    )
    names: dict[str, str] = {}
    for (origin,) in origins:
        parsed = parse_origin(origin)
        if parsed is not None:
            provider, entry, _version = parsed
            names[f"platform:{provider}"] = provider
            names[f"platform:{provider}/{entry}"] = f"{provider}/{entry}"
    words = q.lower().split()
    return [Target(i, n) for i, n in sorted(names.items()) if all(w in i.lower() for w in words)]


async def find(
    session: AsyncSession, actor: Actor, level: ListedLevel, q: str
) -> tuple[list[Target], bool]:
    """At most :data:`LIMIT` targets of ``level`` matching ``q``, and whether there are more."""
    actor.require_role(Role.KILLSWITCH)
    tenant, q = actor.tenant, q.strip()
    if level == "source":
        found = await _sources(session, tenant, q)
        return found[:LIMIT], len(found) > LIMIT
    query = (
        _apps(tenant, q)
        if level == "app"
        else _releases(tenant, q)
        if level == "release"
        else _owners(tenant, q)
        if level == "owner"
        else _named(Connector if level == "connector" else DataView, tenant, q)
    )
    rows = (await session.execute(query.limit(LIMIT + 1))).all()
    return [Target(str(row[0]), *row[1:]) for row in rows[:LIMIT]], len(rows) > LIMIT
