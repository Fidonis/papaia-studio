"""How many people an audience reaches, while somebody chooses it (usability review, ADR-0119).

The share dialog and the submit dialog say "reaches about N people" for the
audience under the cursor, and can list the names on demand. The figure comes
from the same place as the audience size of the risk assessment
(:func:`~papaia_studio_control_plane.services.principals.audience_size`): the
principal cache, which holds the groups and platform roles of every account as
the identity provider last asserted them, plus the SCIM team members. It is an
estimate: people who never signed in are not in the cache yet.

**Who sees names.** The count is no more than the owners of the app already
learn from the review (``audience_size``). Names are personal data, so they are
given only to

* holders of a platform role that lists accounts anyway (platform
  administration, helpdesk, qualification administration: the readers of
  ``GET /admin/users``), and
* members of the group or team in question, who see their own colleagues.

Everybody else gets the count and the note that names are not shown. Names of
the whole organisation are never listed (``too_many``), and a list stops at
:data:`NAMES_LIMIT`. Only personal accounts are named; shared and technical
accounts count, as they do in the review, but are not listed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import ColumnElement, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import unprocessable
from papaia_studio_control_plane.models import App, PrincipalRecord, Team, TeamMember
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.principals import is_team_member

__all__ = ["NAMES_LIMIT", "AudienceEstimate", "EstimateKind", "estimate"]

#: Most names in one answer; larger audiences say "and N more".
NAMES_LIMIT = 50

#: Platform roles that list accounts already (``GET /admin/users``).
NAME_READERS = (Role.PLATFORM_ADMIN, Role.HELPDESK, Role.QUALIFICATION_ADMIN)

EstimateKind = Literal["only_me", "persons", "team", "idp_group", "organisation"]
NamesState = Literal["shown", "not_requested", "not_allowed", "too_many"]


@dataclass(frozen=True, slots=True)
class AudienceEstimate:
    """The figure and, where allowed, the names."""

    count: int
    names: tuple[str, ...]
    names_state: NamesState


def _group_keys(ctx: AppContext, principal: str) -> tuple[str, ...] | None:
    """What sign-ins carry for a directory group: its path (with and without ``/``) and id."""
    directory = ctx.groups.current()
    group = next(
        (g for g in (directory.offerable() if directory else ()) if g.id == principal), None
    )
    if group is None:
        return None
    return tuple(sorted({group.id, group.path, group.path.lstrip("/")}))


def _members_of(tenant: str, keys: Sequence[str], team: str | None) -> ColumnElement[bool]:
    """Accounts holding one of ``keys`` as a group, or SCIM members of ``team``."""
    clauses: list[ColumnElement[bool]] = [PrincipalRecord.groups.contains([k]) for k in keys]
    if team is not None:
        members = (
            select(TeamMember.sub)
            .join(Team, Team.id == TeamMember.team_id)
            .where(TeamMember.tenant_id == tenant, Team.name == team)
        )
        clauses.append(PrincipalRecord.sub.in_(members))
    return or_(*clauses) if clauses else false()


async def _count_and_names(
    session: AsyncSession, tenant: str, where: ColumnElement[bool], *, names: bool
) -> tuple[int, tuple[str, ...]]:
    active = (PrincipalRecord.tenant_id == tenant, PrincipalRecord.active.is_(True))
    total = await session.execute(
        select(func.count()).select_from(PrincipalRecord).where(*active, where)
    )
    count = int(total.scalar_one())
    if not names:
        return count, ()
    shown = func.coalesce(PrincipalRecord.display_name, PrincipalRecord.user_name)
    rows = await session.execute(
        select(PrincipalRecord.display_name, PrincipalRecord.user_name)
        .where(*active, where, PrincipalRecord.account_type == "personal")
        .order_by(func.lower(shown))
        .limit(NAMES_LIMIT)
    )
    return count, tuple(str(d or u) for d, u in rows.all() if (d or u))


async def estimate(  # noqa: PLR0913 - the parts of one question
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app: App,
    kind: EstimateKind,
    principal: str | None,
    *,
    with_names: bool,
) -> AudienceEstimate:
    """People ``kind``/``principal`` reaches for ``app``; names only under the rule above."""
    tenant = app.tenant_id
    if kind in {"only_me", "persons"}:
        # One named person: the author knows whom they chose.
        return AudienceEstimate(1, (), "not_requested")
    if kind == "organisation":
        count, _ = await _count_and_names(session, tenant, true(), names=False)
        return AudienceEstimate(count, (), "too_many" if with_names else "not_requested")
    if kind == "team":
        keys: tuple[str, ...] = (app.team, f"/{app.team}")
        member = await is_team_member(session, tenant, app.team, actor.principal)
        team: str | None = app.team
    else:
        if principal is None:
            raise unprocessable("estimate_principal_missing", "Name the group to count.")
        found = _group_keys(ctx, principal)
        if found is None:
            raise unprocessable("share_group_unknown", "This group is not offered for sharing.")
        keys = found
        member = any(k in actor.principal.groups for k in keys)
        team = None
    allowed = member or actor.has_role(*NAME_READERS)
    show = with_names and allowed
    count, names = await _count_and_names(
        session, tenant, _members_of(tenant, keys, team), names=show
    )
    if not with_names:
        state: NamesState = "not_requested"
    elif not allowed:
        state = "not_allowed"
    else:
        state = "shown"
    return AudienceEstimate(count, names, state)
