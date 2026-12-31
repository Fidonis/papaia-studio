"""Sharing by identity provider group with revocation deadlines (spec S-09, S-13; STU-11).

Who may open an app is kept in ``app_shares``, outside the manifest:

* **Recipients** (S-13 no. 1): ``only_me``, named people (``persons``, by
  ``sub``), groups of the platform directory (``idp_group``, by immutable
  group id, never by name) and the whole ``organisation``. Technical groups
  are never accepted.
* **Review** (S-13 no. 3): widening (a person, a group, the organisation)
  starts as ``pending_review`` and takes effect when the next review of the
  app is approved; a version requested while one waits is reviewed even when it
  changes no rights. Restricting (``only_me``) and revoking act at once.
* **Deadline** (S-13 no. 5): revoking sets ``revoked_at``; the very next
  visibility check refuses, and the trail event moves the policy version so
  the gateway clears its cached releases at its next poll (cache at most
  15 s). Access ends well within 60 s; the app's data stays.
* **From the manifest** (S-09): an app without active or revoked rows keeps
  the reach of its manifest. When the first share takes effect, that reach is
  copied into rows once, so the people who could open the app keep doing so;
  from then on the rows alone decide.
* **Lifecycle** (PLT-68): shares *to* a deactivated person stop working
  because deactivated accounts are refused at sign-in; shares *made by* a
  person who left stay in force, and the listing says the owner is no longer
  active.

Every change writes one governance-trail event with the request's
correlation id; people appear in it only as pseudonyms.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, AppShare, PrincipalRecord, Release
from papaia_studio_control_plane.services.common import OwnerRole, get_app, owner_subs
from papaia_studio_control_plane.services.principals import is_team_member
from papaia_studio_core.manifest import (
    GrantSubjectKind,
    Reach,
    ToolPermission,
    manifest_from_mapping,
)
from papaia_studio_core.observability import current_request_id
from papaia_studio_core.principal import Principal

__all__ = [
    "AUDIENCES",
    "AudienceKind",
    "ShareInput",
    "ShareFacts",
    "activate_pending",
    "create_share",
    "has_waiting",
    "in_force_shares",
    "is_shared",
    "list_shares",
    "revoke_share",
    "share_options",
    "share_verdict",
    "suspend",
]

AudienceKind = Literal["only_me", "persons", "idp_group", "organisation"]
AUDIENCES: tuple[AudienceKind, ...] = ("only_me", "persons", "idp_group", "organisation")
_WITH_PRINCIPAL = frozenset({"persons", "idp_group"})
_IN_FORCE = ("active", "revoked")
#: More groups than this and the dialog offers a search field instead of a list (S-13 no. 1).
LIST_LIMIT = 12


@dataclass(frozen=True, slots=True)
class ShareInput:
    """A share request after the API's schema check."""

    audience_kind: AudienceKind
    principal: str | None
    role: Literal["viewer"] = "viewer"


# -- visibility --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ShareFacts:
    """One share in force, as far as visibility needs it."""

    audience_kind: str
    principal: str | None
    state: str
    from_team: bool


async def in_force_shares(
    session: AsyncSession, tenant: str, app_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[ShareFacts]]:
    """Active and revoked shares of several apps in one query (catalog, app lists)."""
    found: dict[uuid.UUID, list[ShareFacts]] = {app_id: [] for app_id in app_ids}
    if not app_ids:
        return found
    rows = await session.execute(
        select(
            AppShare.app_id,
            AppShare.audience_kind,
            AppShare.principal,
            AppShare.state,
            AppShare.from_team,
        ).where(
            AppShare.tenant_id == tenant,
            AppShare.app_id.in_(list(app_ids)),
            AppShare.state.in_(_IN_FORCE),
        )
    )
    for app_id, kind, who, state, from_team in rows.all():
        found[app_id].append(ShareFacts(kind, who, state, bool(from_team)))
    return found


async def share_verdict(
    session: AsyncSession,
    principal: Principal,
    app: App,
    shares: Sequence[ShareFacts] | None = None,
) -> bool | None:
    """Whether the shares open ``app`` to ``principal``; ``None`` while the manifest decides.

    ``shares`` are the app's shares in force when the caller read them
    already (:func:`in_force_shares`); otherwise they are read here. Owners
    are not handled here: every caller lets the owners in first.
    """
    if shares is None:
        shares = (await in_force_shares(session, app.tenant_id, [app.id]))[app.id]
    if not shares:
        return None
    for share in shares:
        if share.state != "active":
            continue
        if share.audience_kind == "organisation":
            return True
        if share.audience_kind == "persons" and share.principal == principal.sub:
            return True
        if share.audience_kind == "idp_group" and share.principal is not None:
            if share.principal in principal.groups:
                return True
            # The row copied from the team reach keeps admitting the team's
            # SCIM members, whether it is bound to a directory id or the name.
            if share.from_team and await is_team_member(
                session, app.tenant_id, app.team, principal
            ):
                return True
    return False


# -- reading -----------------------------------------------------------------------------


async def _ensure_owner(session: AsyncSession, actor: Actor, app: App) -> dict[str, str]:
    owners = await owner_subs(session, app)
    if actor.sub not in owners.values():
        # Apps of others are invisible rather than forbidden (no enumeration).
        raise not_found("app")
    return owners


async def owned_app(session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> App:
    """The app, if ``actor`` owns it; ``404`` otherwise, as for an app they cannot see."""
    app = await get_app(session, actor.tenant, app_id)
    await _ensure_owner(session, actor, app)
    return app


def _text(value: str) -> dict[str, str]:
    return {"de": value, "en": value}


async def _labels(
    ctx: AppContext, session: AsyncSession, tenant: str, rows: list[AppShare]
) -> dict[uuid.UUID, dict[str, str] | None]:
    """Current display names: groups from the directory, people from the principal cache."""
    directory = ctx.groups.current()
    groups = {g.id: dict(g.display_name) for g in directory.groups} if directory else {}
    subs = [r.principal for r in rows if r.audience_kind == "persons" and r.principal]
    names: dict[str, str | None] = {}
    if subs:
        names = dict(
            (
                await session.execute(
                    select(PrincipalRecord.sub, PrincipalRecord.display_name).where(
                        PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub.in_(subs)
                    )
                )
            ).all()
        )
    out: dict[uuid.UUID, dict[str, str] | None] = {}
    for row in rows:
        label: dict[str, str] | None = None
        if row.audience_kind == "idp_group" and row.principal is not None:
            label = groups.get(row.principal)
            if label is None and row.principal_label and row.principal_label != row.principal:
                label = _text(row.principal_label)
        elif row.audience_kind == "persons" and row.principal is not None:
            name = names.get(row.principal)
            label = _text(name) if name else None
        out[row.id] = label
    return out


def share_out(row: AppShare, label: dict[str, str] | None) -> dict[str, Any]:
    """Wire shape of one share."""
    return {
        "id": row.id,
        "audience_kind": row.audience_kind,
        "principal": row.principal,
        "label": label,
        "role": row.role,
        "state": row.state,
        "created_at": row.created_at,
        "revoked_at": row.revoked_at,
    }


async def _rows(session: AsyncSession, app: App) -> list[AppShare]:
    return list(
        (
            await session.execute(
                select(AppShare)
                .where(AppShare.tenant_id == app.tenant_id, AppShare.app_id == app.id)
                .order_by(AppShare.created_at, AppShare.audience_kind, AppShare.principal)
            )
        ).scalars()
    )


async def list_shares(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID
) -> dict[str, Any]:
    """The app's shares for its owners, and whether the accountable owner is still active."""
    app = await get_app(session, actor.tenant, app_id)
    owners = await _ensure_owner(session, actor, app)
    rows = await _rows(session, app)
    labels = await _labels(ctx, session, app.tenant_id, rows)
    accountable = owners.get(OwnerRole.ACCOUNTABLE)
    active = True
    if accountable is not None:
        record = (
            await session.execute(
                select(PrincipalRecord.active).where(
                    PrincipalRecord.tenant_id == app.tenant_id, PrincipalRecord.sub == accountable
                )
            )
        ).scalar_one_or_none()
        active = record is not False
    return {
        "owner_active": active,
        "shares": [share_out(r, labels[r.id]) for r in rows],
        "list_decides": any(r.state in _IN_FORCE for r in rows),
        "from_release": await _reach_in_force(ctx, session, app, rows),
        "after_review": await _reach_after_review(ctx, session, app, rows),
    }


async def _reach_in_force(
    ctx: AppContext, session: AsyncSession, app: App, rows: Sequence[AppShare]
) -> list[dict[str, Any]]:
    """Who opens the app through the reach of its live version; empty once the list decides."""
    if app.current_release_id is None or any(r.state in _IN_FORCE for r in rows):
        return []
    return await _reach_rows(ctx, session, app, await session.get(Release, app.current_release_id))


async def _reach_after_review(
    ctx: AppContext, session: AsyncSession, app: App, rows: Sequence[AppShare]
) -> list[dict[str, Any]]:
    """Who will open the app once the version in review is approved; empty once the list decides."""
    if any(r.state in _IN_FORCE for r in rows):
        return []
    waiting = (
        await session.execute(
            select(Release)
            .where(
                Release.tenant_id == app.tenant_id,
                Release.app_id == app.id,
                Release.status == "pending_review",
            )
            .order_by(Release.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return await _reach_rows(ctx, session, app, waiting)


async def _reach_rows(
    ctx: AppContext, session: AsyncSession, app: App, release: Release | None
) -> list[dict[str, Any]]:
    """The reach of ``release`` with display names, as the share list shows it."""
    reaches = _manifest_audience(ctx, app, release)
    subs = [r.principal for r in reaches if r.kind == "persons" and r.principal]
    names: dict[str, str | None] = {}
    if subs:
        found = await session.execute(
            select(PrincipalRecord.sub, PrincipalRecord.display_name).where(
                PrincipalRecord.tenant_id == app.tenant_id, PrincipalRecord.sub.in_(subs)
            )
        )
        names = {sub: name for sub, name in found.all()}
    out: list[dict[str, Any]] = []
    for reach in reaches:
        label = names.get(reach.principal or "") if reach.kind == "persons" else reach.label
        out.append(
            {
                "audience_kind": reach.kind,
                "principal": reach.principal,
                "label": _text(label) if label else None,
            }
        )
    return out


async def is_shared(session: AsyncSession, app: App, *, waiting: bool = False) -> bool:
    """Whether a share in force opens the app to others (``waiting``: or will after a review)."""
    states = ("active", "pending_review") if waiting else ("active",)
    return (
        await session.execute(
            select(AppShare.id)
            .where(
                AppShare.tenant_id == app.tenant_id,
                AppShare.app_id == app.id,
                AppShare.state.in_(states),
                AppShare.audience_kind != "only_me",
            )
            .limit(1)
        )
    ).first() is not None


async def has_waiting(session: AsyncSession, app: App) -> bool:
    """Whether a share of the app waits for the next review."""
    return (
        await session.execute(
            select(AppShare.id)
            .where(
                AppShare.tenant_id == app.tenant_id,
                AppShare.app_id == app.id,
                AppShare.state == "pending_review",
            )
            .limit(1)
        )
    ).first() is not None


async def share_options(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID
) -> dict[str, Any]:
    """What the share dialog offers: groups by display name and the texts' inputs (S-13 no. 4)."""
    app = await get_app(session, actor.tenant, app_id)
    await _ensure_owner(session, actor, app)
    directory = ctx.groups.current()
    groups = []
    if directory is not None:
        mine = actor.principal.groups
        offered = list(directory.offerable())
        offered.sort(key=lambda g: (g.id not in mine, g.display_name["de"].casefold(), g.id))
        groups = [
            {"id": g.id, "path": g.path, "label": dict(g.display_name), "mine": g.id in mine}
            for g in offered
        ]
    connections: list[str] = []
    tables: list[dict[str, Any]] = []
    release = await session.get(Release, app.current_release_id) if app.current_release_id else None
    if release is not None and release.tenant_id == app.tenant_id:
        manifest = manifest_from_mapping(release.manifest)
        connections = sorted(
            {str(p.connector) for p in manifest.spec.permissions if isinstance(p, ToolPermission)}
        )
        for table in manifest.spec.store.tables:
            readers: list[dict[str, Any]] = []
            writers: list[dict[str, Any]] = []
            for grant in table.grants:
                subject = {
                    "owner": grant.who.kind is GrantSubjectKind.OWNER,
                    #: Everybody who may open the app (ADR-0093): named by the console.
                    "audience": grant.who.kind is GrantSubjectKind.AUDIENCE,
                    "label": grant.who.label or grant.who.id,
                }
                if grant.read:
                    readers.append(subject)
                if grant.insert or grant.update or grant.delete:
                    writers.append(subject)
            if not table.grants:
                readers = writers = [{"owner": True, "audience": False, "label": None}]
            tables.append({"table": table.name, "readers": readers, "writers": writers})
    return {
        "directory": ctx.groups.state,
        "audiences": list(AUDIENCES),
        "groups": groups,
        "list_limit": LIST_LIMIT,
        "connections": connections,
        "tables": tables,
    }


# -- writing -----------------------------------------------------------------------------


async def _trail(
    ctx: AppContext,
    session: AsyncSession,
    event: TrailEventType,
    row: AppShare,
    actor_sub: str | None,
    now: datetime,
    **extra: Any,
) -> None:
    principal = row.principal
    if row.audience_kind == "persons" and principal is not None:
        principal = await ctx.trail.pseudonymize(session, row.tenant_id, principal)
    await ctx.trail.append(
        session,
        tenant=row.tenant_id,
        event_type=event,
        actor_sub=actor_sub,
        now=now,
        subject={"app_id": str(row.app_id), "share_id": str(row.id)},
        data={
            "audience_kind": row.audience_kind,
            "principal": principal,
            "role": row.role,
            "state": row.state,
            "correlation_id": current_request_id(),
            **extra,
        },
    )


async def _checked_principal(
    ctx: AppContext, session: AsyncSession, tenant: str, body: ShareInput
) -> str | None:
    """The principal's display name at sharing time; raises 422 for a wrong or unknown one."""
    if (body.audience_kind in _WITH_PRINCIPAL) != (body.principal is not None):
        raise unprocessable(
            "share_principal_invalid",
            "Name a person or group for these recipients, and nobody for the others.",
        )
    if body.audience_kind == "idp_group":
        directory = ctx.groups.current()
        group = next(
            (g for g in (directory.offerable() if directory else ()) if g.id == body.principal),
            None,
        )
        if group is None:
            raise unprocessable("share_group_unknown", "This group is not offered for sharing.")
        return str(group.display_name["de"])
    if body.audience_kind == "persons":
        record = (
            await session.execute(
                select(PrincipalRecord).where(
                    PrincipalRecord.tenant_id == tenant,
                    PrincipalRecord.sub == body.principal,
                    PrincipalRecord.active.is_(True),
                    PrincipalRecord.account_type == "personal",
                )
            )
        ).scalar_one_or_none()
        if record is None:
            raise unprocessable("share_person_unknown", "No active person has this account id.")
        return record.display_name
    return None


@dataclass(frozen=True, slots=True)
class _Reach:
    kind: str
    principal: str | None
    label: str | None = None
    from_team: bool = False


def _manifest_audience(ctx: AppContext, app: App, release: Release | None) -> list[_Reach]:
    """The reach of ``release``'s manifest as share rows (S-09)."""
    if release is None:
        return []
    visibility = manifest_from_mapping(release.manifest).spec.visibility
    if visibility.reach is Reach.ORG:
        return [_Reach("organisation", None)]
    if visibility.reach is Reach.PRIVATE:
        return []
    if visibility.reach is Reach.TESTGROUP:
        return [_Reach("persons", str(sub)) for sub in sorted(set(visibility.users))]
    directory = ctx.groups.current()
    by_path = {g.path.lstrip("/"): g for g in directory.groups} if directory else {}
    rows: dict[str, _Reach] = {}
    for name in sorted({app.team, *visibility.groups}):
        group = by_path.get(str(name).lstrip("/"))
        # A directory group binds to its id; otherwise to the name the
        # manifest used, which is what sign-ins carry.
        principal, label = (
            (group.id, str(group.display_name["de"])) if group else (str(name), str(name))
        )
        team = name == app.team or (principal in rows and rows[principal].from_team)
        rows[principal] = _Reach("idp_group", principal, label, team)
    return list(rows.values())


async def _adopt_manifest_reach(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release | None,
    actor_sub: str | None,
    now: datetime,
) -> None:
    """Copy the manifest reach into rows once, before the first share takes effect."""
    in_force = (
        await session.execute(
            select(AppShare.id)
            .where(
                AppShare.tenant_id == app.tenant_id,
                AppShare.app_id == app.id,
                AppShare.state.in_(_IN_FORCE),
            )
            .limit(1)
        )
    ).first()
    if in_force is not None:
        return
    open_rows = {
        (r.audience_kind, r.principal): r for r in await _rows(session, app) if r.state != "revoked"
    }
    for reach in _manifest_audience(ctx, app, release):
        waiting = open_rows.get((reach.kind, reach.principal))
        if waiting is not None:
            # Shared by hand already: it takes the team's place, SCIM members included.
            waiting.from_team = waiting.from_team or reach.from_team
            continue
        row = AppShare(
            tenant_id=app.tenant_id,
            app_id=app.id,
            audience_kind=reach.kind,
            principal=reach.principal,
            principal_label=reach.label,
            from_team=reach.from_team,
            from_manifest=True,
            role="viewer",
            state="active",
            created_by=actor_sub or "",
            created_at=now,
            activated_at=now,
        )
        session.add(row)
        await session.flush()
        await _trail(
            ctx, session, TrailEventType.SHARE_CREATED, row, actor_sub, now, from_manifest=True
        )


async def _revoke(
    ctx: AppContext, session: AsyncSession, row: AppShare, actor_sub: str | None, now: datetime
) -> None:
    row.state = "revoked"
    row.revoked_at = now
    row.revoked_by = actor_sub
    await session.flush()
    await _trail(ctx, session, TrailEventType.SHARE_REVOKED, row, actor_sub, now)


async def create_share(
    ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID, body: ShareInput
) -> dict[str, Any]:
    """Share the app; widening waits for review, ``only_me`` restricts at once."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    label = await _checked_principal(ctx, session, app.tenant_id, body)
    now = ctx.clock()
    rows = await _rows(session, app)
    if any(
        r.state != "revoked"
        and r.audience_kind == body.audience_kind
        and r.principal == body.principal
        for r in rows
    ):
        raise conflict("share_exists", "The app is already shared with these recipients.")
    restrict = body.audience_kind == "only_me"
    if restrict:
        current = (
            await session.get(Release, app.current_release_id) if app.current_release_id else None
        )
        await _adopt_manifest_reach(ctx, session, app, current, actor.sub, now)
        for row in await _rows(session, app):
            if row.state != "revoked":
                await _revoke(ctx, session, row, actor.sub, now)
    row = AppShare(
        tenant_id=app.tenant_id,
        app_id=app.id,
        audience_kind=body.audience_kind,
        principal=body.principal,
        principal_label=label,
        role=body.role,
        state="active" if restrict else "pending_review",
        created_by=actor.sub,
        created_at=now,
        activated_at=now if restrict else None,
    )
    session.add(row)
    await session.flush()
    await _trail(ctx, session, TrailEventType.SHARE_CREATED, row, actor.sub, now)
    labels = await _labels(ctx, session, app.tenant_id, [row])
    return share_out(row, labels[row.id])


async def revoke_share(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    share_id: uuid.UUID,
) -> dict[str, Any]:
    """End a share at once (no review); the app and its data stay."""
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    await _ensure_owner(session, actor, app)
    row = (
        await session.execute(
            select(AppShare).where(
                AppShare.tenant_id == app.tenant_id,
                AppShare.app_id == app.id,
                AppShare.id == share_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("share")
    if row.state == "revoked":
        raise conflict("share_revoked", "This share has already been revoked.")
    await _revoke(ctx, session, row, actor.sub, ctx.clock())
    labels = await _labels(ctx, session, app.tenant_id, [row])
    return share_out(row, labels[row.id])


async def suspend(session: AsyncSession, app: App) -> int:
    """Let every share in force wait for a review again; returns how many.

    For a version turned back to its owners: the shares decide who opens the
    app, so they must not outlive it. The caller writes the trail event.
    """
    active = [
        r for r in await _rows(session, app) if r.state == "active" and r.audience_kind != "only_me"
    ]
    for row in active:
        row.state = "pending_review"
        row.activated_at = None
    await session.flush()
    return len(active)


async def activate_pending(
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    actor_sub: str | None,
    now: datetime,
) -> list[AppShare]:
    """Put the app's waiting shares in force after an approved review; returns them."""
    pending = [r for r in await _rows(session, app) if r.state == "pending_review"]
    if not pending:
        return []
    await _adopt_manifest_reach(ctx, session, app, release, actor_sub, now)
    for row in await _rows(session, app):
        # A widening share ends "only me".
        if row.audience_kind == "only_me" and row.state == "active":
            await _revoke(ctx, session, row, actor_sub, now)
    for row in pending:
        row.state = "active"
        row.activated_at = now
        await session.flush()
        await _trail(ctx, session, TrailEventType.SHARE_ACTIVATED, row, actor_sub, now)
    return pending
