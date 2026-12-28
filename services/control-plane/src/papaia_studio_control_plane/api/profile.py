"""Organisation size profile (M9, ADR-0037).

Choosing a profile *proposes* the mapped built-in preset through the existing
policy approval, so it is approved like any preset change (by a second
administrator while the platform four-eyes setting is on); nothing about the
rules changes before that.

One exception (ADR-0055, UI-07): while no preset version was ever activated
and exactly one platform administrator is known, that person may activate a
profile whose preset itself asks for only one administrator (``small``,
``professional``) once, with ``activate_now``. It is the console equivalent of
the operator's install-time ``PAPAIA_STUDIO_PRESET``, never applies to a later
change, never changes codetermination settings of an active works council
(RT-10), and is written to the trail as ``profile.bootstrap_activated`` and
announced to the platform administrators and the works council. The profile itself
(``size_profile``, ``works_council_present``) is stored in the tenant
settings at once because it only controls what the console shows and which
preset is proposed. Hidden areas hide navigation only; the server keeps
enforcing everything.
"""

from __future__ import annotations

import uuid
from typing import Literal

import yaml
from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, or_, select

from papaia_studio_control_plane.api.schemas import UiProfileOut
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.db import advisory_xact_lock
from papaia_studio_control_plane.errors import conflict
from papaia_studio_control_plane.models import PolicyVersion, PrincipalRecord, WcFeedItem
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import configdocs, policies
from papaia_studio_control_plane.services.tenant_settings import (
    SETTINGS_COLLECTION,
    SETTINGS_NAME,
    load_tenant_settings,
)
from papaia_studio_control_plane.services.works_council import waits_for_nobody
from papaia_studio_core.presets import PROFILE_PRESETS, Preset, load_preset, preset_for_profile

__all__ = ["UiProfileOut", "router", "ui_profile"]

router = APIRouter(prefix="/admin", tags=["admin"])
SizeProfile = Literal["small", "professional", "midsize", "large"]


class ProfileOptionOut(BaseModel):
    """What one choice (profile and works council) would bring, read from its preset."""

    size_profile: SizeProfile
    works_council_present: bool
    preset_name: str
    hidden_areas: list[str]
    role_minimums: dict[str, int]
    max_tier: str
    post_review: bool
    works_council_features: bool
    #: ``True`` when the caller may activate this choice alone right now (ADR-0055).
    bootstrap_allowed: bool


class ProfileOut(BaseModel):
    """The profile, the preset in force and whether the required roles are staffed."""

    size_profile: SizeProfile | None
    works_council_present: bool
    preset_name: str
    pending_policy_id: uuid.UUID | None
    hidden_areas: list[str]
    role_minimums: dict[str, int]
    role_counts: dict[str, int]
    unmet: list[str]
    #: No preset version was ever activated and exactly one platform administrator is known.
    bootstrap_available: bool
    #: Every choice with the data of its preset, so the console never hard-codes them.
    options: list[ProfileOptionOut]


class ProfileIn(BaseModel):
    """The profile to choose."""

    model_config = ConfigDict(extra="forbid")

    size_profile: SizeProfile
    works_council_present: bool = False
    #: Activate at once as the only administrator (first activation only, ADR-0055).
    activate_now: bool = False


async def _pending_policy(session: SessionDep, tenant: str) -> uuid.UUID | None:
    return (
        await session.execute(
            select(PolicyVersion.id)
            .where(
                PolicyVersion.tenant_id == tenant,
                PolicyVersion.kind == "preset",
                PolicyVersion.status == "proposed",
            )
            .order_by(PolicyVersion.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _minimums(preset: Preset) -> dict[str, int]:
    return {str(k): int(v) for k, v in dict(preset.role_minimums).items()}


async def _role_counts(session: SessionDep, tenant: str) -> dict[str, int]:
    rows = (
        await session.execute(
            select(PrincipalRecord.roles).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.active.is_(True)
            )
        )
    ).scalars()
    counts: dict[str, int] = {}
    for roles in rows:
        for role in roles or []:
            counts[role] = counts.get(role, 0) + 1
    return counts


async def _ever_activated(session: SessionDep, tenant: str) -> bool:
    """Whether any preset version of the tenant was ever activated."""
    found = (
        await session.execute(
            select(PolicyVersion.id)
            .where(
                PolicyVersion.tenant_id == tenant,
                PolicyVersion.kind == policies.PRESET_KIND,
                PolicyVersion.status.in_(("active", "superseded")),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return found is not None


async def _bootstrap_available(session: SessionDep, tenant: str, counts: dict[str, int]) -> bool:
    if counts.get(Role.PLATFORM_ADMIN.value, 0) != 1:
        return False
    return not await _ever_activated(session, tenant)


def bootstrap_allows(active: Preset, target: Preset) -> bool:
    """Whether a first activation by the only administrator may switch to ``target``.

    Only presets that themselves ask for a single administrator qualify, and
    never a change of codetermination settings while a works council is
    active (that needs the works council, RT-10).
    """
    if int(dict(target.role_minimums).get("platform_admin", 0)) > 1:
        return False
    if target.name == active.name:
        return False
    return not policies.needs_works_council(active, target)


async def _out(ctx: AppContext, session: SessionDep, actor: Actor) -> ProfileOut:
    settings = await load_tenant_settings(session, actor.tenant)
    preset = await policies.active_preset(ctx, session, actor.tenant)
    minimums = _minimums(preset)
    all_counts = await _role_counts(session, actor.tenant)
    # Every role somebody holds, not only those with a minimum: the page names them all,
    # and a missing number would read as "nobody".
    counts = {role: all_counts.get(role, 0) for role in {*minimums, *(r.value for r in Role)}}
    bootstrap = await _bootstrap_available(session, actor.tenant, all_counts)
    options = []
    for size in PROFILE_PRESETS:
        for council in (False, True):
            target = load_preset(preset_for_profile(size, council))
            options.append(
                ProfileOptionOut(
                    size_profile=size,
                    works_council_present=council,
                    preset_name=target.name,
                    hidden_areas=sorted(target.ui_hidden_areas),
                    role_minimums=_minimums(target),
                    max_tier=target.max_tier.value,
                    post_review=target.post_review.enabled,
                    works_council_features=target.works_council.enabled,
                    bootstrap_allowed=bootstrap and bootstrap_allows(preset, target),
                )
            )
    return ProfileOut(
        size_profile=settings.size_profile,
        works_council_present=settings.works_council_present,
        preset_name=preset.name,
        pending_policy_id=await _pending_policy(session, actor.tenant),
        hidden_areas=sorted(preset.ui_hidden_areas),
        role_minimums=minimums,
        role_counts=counts,
        unmet=sorted(r for r, n in minimums.items() if counts[r] < n),
        bootstrap_available=bootstrap,
        options=options,
    )


@router.get("/profile", response_model=ProfileOut)
async def get_profile(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> ProfileOut:
    """Current profile, preset and role staffing (platform administrators)."""
    actor.require_role(Role.PLATFORM_ADMIN)
    return await _out(ctx, session, actor)


@router.put("/profile", response_model=ProfileOut)
async def put_profile(
    body: ProfileIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ProfileOut:
    """Choose a profile; proposes its preset when it differs (202), else 200.

    With ``activate_now`` the only administrator activates the preset at once
    (200), allowed only for the first activation (ADR-0055); otherwise 409
    ``profile_bootstrap_not_allowed`` and nothing is stored.
    """
    actor.require_role(Role.PLATFORM_ADMIN)
    name = preset_for_profile(body.size_profile, body.works_council_present)
    target = load_preset(name)
    if body.activate_now:
        # Serialise with proposals and approvals so two first activations cannot race.
        await advisory_xact_lock(session, "policy", actor.tenant)
        active = await policies.active_preset(ctx, session, actor.tenant)
        counts = await _role_counts(session, actor.tenant)
        if not (
            await _bootstrap_available(session, actor.tenant, counts)
            and bootstrap_allows(active, target)
        ):
            raise conflict(
                "profile_bootstrap_not_allowed",
                "Only the first activation by the only platform administrator, to a profile "
                "that asks for one administrator, can skip the approval.",
            )
    settings = await load_tenant_settings(session, actor.tenant)
    updated = settings.model_copy(
        update={
            "size_profile": body.size_profile,
            "works_council_present": body.works_council_present,
        }
    )
    if updated != settings:
        await configdocs.store_document(
            ctx,
            session,
            actor.tenant,
            SETTINGS_COLLECTION,
            SETTINGS_NAME,
            updated.model_dump(mode="json", exclude_none=True),
            actor.sub,
        )
    active = await policies.active_preset(ctx, session, actor.tenant)
    if active.name != name:
        content = yaml.safe_dump(target.model_dump(mode="json"), sort_keys=True, allow_unicode=True)
        if body.activate_now:
            await policies.bootstrap_activate(
                ctx,
                session,
                actor,
                content,
                size_profile=body.size_profile,
                works_council_present=body.works_council_present,
            )
        else:
            await policies.propose(ctx, session, actor, content)
            response.status_code = status.HTTP_202_ACCEPTED
    return await _out(ctx, session, actor)


async def ui_profile(ctx: AppContext, session: SessionDep, tenant: str) -> UiProfileOut:
    """The caller's console profile (``GET /me``)."""
    settings = await load_tenant_settings(session, tenant)
    preset = await policies.active_preset(ctx, session, tenant)
    return UiProfileOut(
        size_profile=settings.size_profile,
        hidden_areas=sorted(preset.ui_hidden_areas),
        works_council_features=preset.works_council.enabled,
        works_council_pending=await _wc_pending(session, tenant),
        module_audit_view=ctx.settings.mode != "suite",
    )


async def _wc_pending(session: SessionDep, tenant: str) -> int:
    """Feed items that still hold a release or wait for the works council (UI-10)."""
    count = await session.scalar(
        select(func.count())
        .select_from(WcFeedItem)
        .where(
            WcFeedItem.tenant_id == tenant,
            or_(
                WcFeedItem.status == "objected",
                and_(WcFeedItem.status.in_(("open", "awaiting_decision")), ~waits_for_nobody()),
            ),
        )
    )
    return int(count or 0)
