"""Choosing an app's deputy from the author's own team (ADR-0060).

A shared app needs a deputy (spec 6.4). The author picks one by name in the
share dialog instead of typing an identity provider's account id, and the
picker is built so that it cannot be used as a staff directory:

* **Who may ask.** Only the app's accountable person, only for an app that is
  shared or about to be (its draft or its live release has a reach other than
  ``private``), and only while that person is a member of the team the
  draft's manifest names. Everyone else gets the same 404 as for an app they
  cannot see.
* **Who is listed.** Active personal accounts of exactly that team, never the
  requester or another account of the same person, and only people who could
  publish the app at its live reach and data class (the same check the
  owner change applies). People without a display name are left out: the
  author could not tell who they are, and the account id is not shown.
* **What is returned.** The display name and an opaque handle: an HMAC over
  purpose, tenant, app, requester and the person's account id. The handle
  means nothing outside this app and this requester; the server maps it back
  by recomputing it for the eligible members, so choosing a deputy can never
  name anyone outside the list. No account id, e-mail, user name, department,
  group or qualification leaves the server.
* **How much.** At most :data:`MAX_RESULTS` names per answer, a plain
  substring match on the display name (no wildcards), and
  ``ctx.people_lookups`` limits a caller to a few dozen lookups a minute.

The same list, with handles of their own (purpose ``app-accountable``), lets
the accountable person hand the app over to a colleague by name instead of an
account id (:func:`accountable_candidates`, :func:`choose_accountable`). A
private app may be handed over too; everything else above holds unchanged.

Setting the deputy goes through :func:`papaia_studio_control_plane.services.apps.set_owners`,
which re-checks qualification and writes the owner change to the governance
trail with pseudonymised people.
"""

from __future__ import annotations

import asyncio
import hmac
import uuid
from dataclasses import dataclass, field

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, forbidden, not_found, unprocessable
from papaia_studio_control_plane.models import App, PrincipalRecord, Team, TeamMember
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_control_plane.services.common import OwnerRole, get_app, owner_subs
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.principals import is_team_member, principal_from_cache
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import Reach
from papaia_studio_core.qualification import (
    AuthorAction,
    AuthorActionKind,
    authorize_author_action,
)

__all__ = [
    "MAX_RESULTS",
    "DeputyCandidates",
    "accountable_candidates",
    "choose_accountable",
    "choose_deputy",
    "deputy_candidates",
    "owner_names",
]

#: Names per answer; a longer team is narrowed by typing part of a name.
MAX_RESULTS = 20
#: Longest search text.
MAX_QUERY = 60
#: Team members examined per request (a team larger than this is not a team).
_SCAN_LIMIT = 2_000
_PURPOSE = "app-deputy"
_ACCOUNTABLE_PURPOSE = "app-accountable"


@dataclass(frozen=True, slots=True)
class Candidate:
    """One person the requester may choose."""

    handle: str
    display_name: str
    current: bool


@dataclass(slots=True)
class DeputyCandidates:
    """Answer of :func:`deputy_candidates`."""

    team: str
    team_display_name: str
    current: str | None
    items: list[Candidate] = field(default_factory=list)
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class _Scope:
    app: App
    team: str
    reach: Reach
    data_class: DataClass
    deputy_sub: str | None


def _rate_limited() -> ProblemError:
    return ProblemError(
        429,
        "rate_limited",
        "Too many lookups in a short time. Please wait a moment.",
        headers={"Retry-After": "60"},
    )


async def _scope(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    *,
    handover: bool = False,
) -> _Scope:
    """The app, its team and the bar a deputy must clear; refuses everyone else.

    ``handover``: the list names the next accountable person, which a private
    app may have as well.
    """
    if not ctx.people_lookups.hit(f"{actor.tenant}\x1f{actor.sub}"):
        raise _rate_limited()
    app = await get_app(session, actor.tenant, app_id)
    owners = await owner_subs(session, app)
    if owners.get(OwnerRole.ACCOUNTABLE) != actor.sub:
        # Deputies and readers are not told the app exists here (no enumeration).
        raise not_found("app")
    draft = await app_service.get_draft(session, app, app_service.DEFAULT_DRAFT)
    files = await asyncio.to_thread(ctx.git.files_at, app.tenant_id, str(app.id), draft.head_sha)
    manifest = app_service._manifest_of(files)  # noqa: SLF001 - same package
    if manifest is None:
        raise unprocessable("invalid_manifest", "The manifest is missing or invalid.")
    live = Reach(app.reach)
    wanted = manifest.spec.visibility.reach
    if not handover and wanted is Reach.PRIVATE and live is Reach.PRIVATE:
        raise unprocessable("deputy_not_needed", "A private app needs no deputy.")
    team = manifest.metadata.team
    if not await is_team_member(session, actor.tenant, team, actor.principal):
        raise forbidden("team_membership_required", "Only team members can choose a deputy.")
    # The same bar as the owner change itself (``set_owners``): what publishing
    # the app at its live reach and class needs. Qualification the identity
    # provider asserts at sign-in is not stored for other people, so a
    # stricter bar from the draft would hide everyone who has no stored
    # evidence; the release request checks the author's own level anyway.
    data_class = parse_data_class(app.data_class) if app.data_class else DataClass.PUBLIC
    return _Scope(
        app=app,
        team=team,
        reach=live,
        data_class=data_class,
        deputy_sub=owners.get(OwnerRole.DEPUTY),
    )


def _handle(ctx: AppContext, actor: Actor, scope: _Scope, sub: str, purpose: str = _PURPOSE) -> str:
    return ctx.signer.opaque_handle(purpose, actor.tenant, str(scope.app.id), actor.sub, sub)


async def _members(session: AsyncSession, actor: Actor, team: str) -> list[tuple[str, str]]:
    """``(sub, display name)`` of the team's other active, named personal accounts."""
    scim_members = (
        select(TeamMember.sub)
        .join(Team, Team.id == TeamMember.team_id)
        .where(TeamMember.tenant_id == actor.tenant, Team.name == team)
    )
    rows = await session.execute(
        select(PrincipalRecord.sub, PrincipalRecord.display_name, PrincipalRecord.person_id)
        .where(
            PrincipalRecord.tenant_id == actor.tenant,
            PrincipalRecord.active.is_(True),
            PrincipalRecord.account_type == "personal",
            PrincipalRecord.sub != actor.sub,
            or_(PrincipalRecord.groups.contains([team]), PrincipalRecord.sub.in_(scim_members)),
        )
        .order_by(PrincipalRecord.display_name, PrincipalRecord.sub)
        .limit(_SCAN_LIMIT)
    )
    own_person = actor.principal.person_id
    return [
        (sub, name.strip())
        for sub, name, person in rows.all()
        if name and name.strip() and not (own_person and person == own_person)
    ]


async def _eligible(
    ctx: AppContext, session: AsyncSession, actor: Actor, scope: _Scope, sub: str
) -> bool:
    """Whether ``sub`` could publish the app at its reach and class (the owner rule)."""
    principal = await principal_from_cache(session, ctx.signer, actor.tenant, sub)
    if principal is None:
        return False
    preset = await active_preset(ctx, session, actor.tenant)
    decision = authorize_author_action(
        principal,
        AuthorAction(
            AuthorActionKind.REQUEST_PUBLISH, data_class=scope.data_class, reach=scope.reach
        ),
        preset.author_context(ctx.clock()),
    )
    return decision.allow


async def _display_name(session: AsyncSession, tenant: str, sub: str | None) -> str | None:
    if sub is None:
        return None
    name = (
        await session.execute(
            select(PrincipalRecord.display_name).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()
    return name.strip() if name and name.strip() else None


async def _team_display_name(session: AsyncSession, tenant: str, team: str) -> str:
    name = (
        await session.execute(
            select(Team.display_name).where(Team.tenant_id == tenant, Team.name == team)
        )
    ).scalar_one_or_none()
    return name or team


async def deputy_candidates(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    query: str = "",
) -> DeputyCandidates:
    """Team members the accountable person may choose as deputy (see module docstring)."""
    scope = await _scope(ctx, session, actor, app_id)
    return await _listed(ctx, session, actor, scope, query, _PURPOSE)


async def accountable_candidates(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    query: str = "",
) -> DeputyCandidates:
    """Team members the accountable person may hand the app over to (``current``: the deputy)."""
    scope = await _scope(ctx, session, actor, app_id, handover=True)
    return await _listed(ctx, session, actor, scope, query, _ACCOUNTABLE_PURPOSE)


async def _listed(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    scope: _Scope,
    query: str,
    purpose: str,
) -> DeputyCandidates:
    needle = query.strip().casefold()[:MAX_QUERY]
    result = DeputyCandidates(
        team=scope.team,
        team_display_name=await _team_display_name(session, actor.tenant, scope.team),
        current=await _display_name(session, actor.tenant, scope.deputy_sub),
    )
    for sub, name in await _members(session, actor, scope.team):
        if needle and needle not in name.casefold():
            continue
        if not await _eligible(ctx, session, actor, scope, sub):
            continue
        if len(result.items) == MAX_RESULTS:
            result.truncated = True
            break
        result.items.append(
            Candidate(
                handle=_handle(ctx, actor, scope, sub, purpose),
                display_name=name,
                current=sub == scope.deputy_sub,
            )
        )
    return result


async def choose_deputy(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    handle: str,
) -> str:
    """Make the person behind ``handle`` the app's deputy; returns their display name.

    The handle is resolved only against the eligible members of the team, so
    a handle from another app, another requester or a forged one answers
    ``422 deputy_unknown`` and changes nothing.
    """
    scope = await _scope(ctx, session, actor, app_id)
    for sub, name in await _members(session, actor, scope.team):
        if not hmac.compare_digest(_handle(ctx, actor, scope, sub), handle):
            continue
        if not await _eligible(ctx, session, actor, scope, sub):
            break
        await app_service.set_owners(
            ctx, session, actor, scope.app.id, actor.sub, sub, via="team_picker"
        )
        return name
    raise unprocessable(
        "deputy_unknown", "This person cannot be chosen as deputy (any more). Choose again."
    )


async def choose_accountable(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    handle: str,
) -> str:
    """Hand the app over to the person behind ``handle``; returns their display name.

    The deputy stays unless the new accountable person was the deputy. Like
    :func:`choose_deputy`, a handle that is not on this requester's list for
    this app answers ``422 owner_unknown`` and changes nothing.
    """
    scope = await _scope(ctx, session, actor, app_id, handover=True)
    for sub, name in await _members(session, actor, scope.team):
        if not hmac.compare_digest(_handle(ctx, actor, scope, sub, _ACCOUNTABLE_PURPOSE), handle):
            continue
        if not await _eligible(ctx, session, actor, scope, sub):
            break
        deputy = None if scope.deputy_sub == sub else scope.deputy_sub
        await app_service.set_owners(
            ctx, session, actor, scope.app.id, sub, deputy, via="team_picker"
        )
        return name
    raise unprocessable(
        "owner_unknown", "This person cannot take over the app (any more). Choose again."
    )


async def owner_names(
    session: AsyncSession, tenant: str, owners: dict[str, str]
) -> dict[str, str | None]:
    """Display names of ``owners`` (``{role: sub}``), for people who may see the owners."""
    return {
        "accountable_name": await _display_name(session, tenant, owners.get(OwnerRole.ACCOUNTABLE)),
        "deputy_name": await _display_name(session, tenant, owners.get(OwnerRole.DEPUTY)),
    }
