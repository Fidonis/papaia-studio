"""Versioned policies (presets) with four-eyes activation.

A preset change is *proposed* by one ``platform_admin`` and *activated* by a
second, different natural person (compared by identity key, so a second
account of the proposer does not count) while the platform four-eyes setting
is on; while it is off, the proposer may decide herself, flagged
``selbstfreigabe: true`` (Fidonis/papaia#808). Every version is kept; activating a
version supersedes the previous active one. Until a tenant activates a
version, the built-in preset named in ``PAPAIA_STUDIO_CP_DEFAULT_PRESET`` applies.

Proposals are validated with :func:`papaia_studio_core.presets.parse_preset`, which
enforces the floors no preset can lower, so an invalid or too lax preset is
rejected at proposal time and never reaches a reviewer.

Codetermination (RT-10, third review round): while the active preset has a
works council, a proposal that changes any ``works_council`` setting
(switching it off, the feed mode, the period, moving a purpose between
categories) is activated by a member of the works council (role
``works_council``), not by a second administrator. Two administrators alone
could otherwise switch codetermination off. The works council is notified when
such a proposal is made, and the trail records that its consent is needed.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.db import advisory_xact_lock
from papaia_studio_control_plane.errors import conflict, forbidden, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import PolicyVersion, PrincipalRecord
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import four_eyes
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_core.presets import Preset, PresetError, load_preset, parse_preset

__all__ = [
    "active_preset",
    "active_preset_version",
    "approve",
    "bootstrap_activate",
    "needs_works_council",
    "propose",
    "reject",
]

PRESET_KIND = "preset"


async def active_preset_version(session: AsyncSession, tenant: str) -> PolicyVersion | None:
    """The active preset version row of a tenant, if any."""
    return (
        await session.execute(
            select(PolicyVersion).where(
                PolicyVersion.tenant_id == tenant,
                PolicyVersion.kind == PRESET_KIND,
                PolicyVersion.status == "active",
            )
        )
    ).scalar_one_or_none()


async def active_preset(ctx: AppContext, session: AsyncSession, tenant: str) -> Preset:
    """Effective preset of a tenant."""
    row = await active_preset_version(session, tenant)
    if row is None:
        return load_preset(ctx.settings.default_preset)
    return parse_preset(row.content)


def needs_works_council(active: Preset, proposed: Preset) -> bool:
    """``True`` when the works council must consent to ``proposed`` (RT-10)."""
    return active.works_council.enabled and active.works_council != proposed.works_council


async def _identity_key(session: AsyncSession, tenant: str, sub: str) -> str:
    person = (
        await session.execute(
            select(PrincipalRecord.person_id).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()
    return f"person:{person}" if person else f"sub:{sub}"


async def propose(
    ctx: AppContext, session: AsyncSession, actor: Actor, content: str
) -> PolicyVersion:
    """Propose a new preset version."""
    actor.require_role(Role.PLATFORM_ADMIN)
    try:
        preset = parse_preset(content)
    except PresetError as exc:
        raise unprocessable("invalid_preset", str(exc)[:2000]) from exc
    now = ctx.clock()
    await advisory_xact_lock(session, "policy", actor.tenant)
    latest = (
        await session.execute(
            select(func.max(PolicyVersion.version)).where(
                PolicyVersion.tenant_id == actor.tenant, PolicyVersion.kind == PRESET_KIND
            )
        )
    ).scalar_one()
    consent = needs_works_council(await active_preset(ctx, session, actor.tenant), preset)
    row = PolicyVersion(
        tenant_id=actor.tenant,
        kind=PRESET_KIND,
        version=(latest or 0) + 1,
        name=preset.name,
        content=content,
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        status="proposed",
        proposed_by=actor.sub,
    )
    session.add(row)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.POLICY_PROPOSED,
        actor_sub=actor.sub,
        now=now,
        subject={"policy_id": str(row.id), "kind": PRESET_KIND},
        data={
            "version": row.version,
            "name": row.name,
            "content_hash": row.content_hash,
            "works_council_consent_required": consent,
        },
    )
    if consent:
        await notify_role(
            session,
            actor.tenant,
            Role.WORKS_COUNCIL,
            "policy.works_council_consent_required",
            data={"policy_id": str(row.id), "version": row.version},
        )
    return row


async def bootstrap_activate(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    content: str,
    *,
    size_profile: str,
    works_council_present: bool,
) -> PolicyVersion:
    """Activate a preset as the only administrator, once (ADR-0055).

    The caller (``PUT /admin/profile`` with ``activate_now``) has checked that
    no preset version was ever activated, that exactly one platform
    administrator is known, that the preset asks for one administrator and that
    no codetermination setting of an active works council changes. The version
    is stored with ``proposed_by == decided_by`` so it is recognisable in every
    later listing, the trail records ``profile.bootstrap_activated``, and the
    platform administrators and the works council are notified so that the
    next administrator sees how the profile came about.
    """
    actor.require_role(Role.PLATFORM_ADMIN)
    try:
        preset = parse_preset(content)
    except PresetError as exc:  # pragma: no cover - built-in presets always parse
        raise unprocessable("invalid_preset", str(exc)[:2000]) from exc
    now = ctx.clock()
    await advisory_xact_lock(session, "policy", actor.tenant)
    latest = (
        await session.execute(
            select(func.max(PolicyVersion.version)).where(
                PolicyVersion.tenant_id == actor.tenant, PolicyVersion.kind == PRESET_KIND
            )
        )
    ).scalar_one()
    row = PolicyVersion(
        tenant_id=actor.tenant,
        kind=PRESET_KIND,
        version=(latest or 0) + 1,
        name=preset.name,
        content=content,
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        status="active",
        proposed_by=actor.sub,
        decided_by=actor.sub,
        decided_at=now,
        decision_reason="bootstrap: first activation by the only platform administrator",
    )
    session.add(row)
    await session.flush()
    data = {
        "version": row.version,
        "name": row.name,
        "content_hash": row.content_hash,
        "size_profile": size_profile,
        "works_council_present": works_council_present,
        "platform_admins": 1,
    }
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.PROFILE_BOOTSTRAP_ACTIVATED,
        actor_sub=actor.sub,
        now=now,
        subject={"policy_id": str(row.id), "kind": PRESET_KIND},
        data=data,
    )
    for role in (Role.PLATFORM_ADMIN, Role.WORKS_COUNCIL):
        await notify_role(
            session,
            actor.tenant,
            role,
            "policy.bootstrap_activated",
            data={"policy_id": str(row.id), "version": row.version, "name": row.name},
        )
    return row


async def _pending(session: AsyncSession, actor: Actor, policy_id: uuid.UUID) -> PolicyVersion:
    row = (
        await session.execute(
            select(PolicyVersion)
            .where(PolicyVersion.tenant_id == actor.tenant, PolicyVersion.id == policy_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("policy version")
    if row.status != "proposed":
        raise conflict("policy_not_pending", "Only proposed versions can be decided.")
    return row


async def _second_person(
    ctx: AppContext, session: AsyncSession, actor: Actor, row: PolicyVersion
) -> Mapping[str, bool]:
    """Trail detail of the decision; the proposer only while four eyes are off."""
    proposer = await _identity_key(session, actor.tenant, row.proposed_by)
    return four_eyes.decide_own(
        ctx.settings,
        own=row.proposed_by == actor.sub or proposer == actor.principal.identity_key,
        detail="A second person must decide on this change.",
    )


async def approve(
    ctx: AppContext, session: AsyncSession, actor: Actor, policy_id: uuid.UUID
) -> PolicyVersion:
    """Activate a proposed version (second person, or the proposer while four eyes are off).

    The decider is a platform administrator, or a member of the works council
    when the proposal changes codetermination settings (RT-10); that role
    check holds whatever the four-eyes setting says.
    """
    actor.require_role(Role.PLATFORM_ADMIN, Role.WORKS_COUNCIL)
    await advisory_xact_lock(session, "policy", actor.tenant)
    row = await _pending(session, actor, policy_id)
    flag = await _second_person(ctx, session, actor, row)
    consent = needs_works_council(
        await active_preset(ctx, session, actor.tenant), parse_preset(row.content)
    )
    if consent and not actor.has_role(Role.WORKS_COUNCIL):
        raise forbidden(
            "works_council_approval_required",
            "This change affects codetermination; a member of the works council activates it.",
        )
    if not consent:
        actor.require_role(Role.PLATFORM_ADMIN)
    now = ctx.clock()
    await session.execute(
        update(PolicyVersion)
        .where(
            PolicyVersion.tenant_id == actor.tenant,
            PolicyVersion.kind == row.kind,
            PolicyVersion.status == "active",
        )
        .values(status="superseded")
    )
    row.status = "active"
    row.decided_by = actor.sub
    row.decided_at = now
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.POLICY_ACTIVATED,
        actor_sub=actor.sub,
        now=now,
        subject={"policy_id": str(row.id), "kind": row.kind},
        data={
            "version": row.version,
            "content_hash": row.content_hash,
            "works_council_consent": consent,
            **flag,
        },
    )
    return row


async def reject(
    ctx: AppContext, session: AsyncSession, actor: Actor, policy_id: uuid.UUID, reason: str
) -> PolicyVersion:
    """Reject a proposed version (another platform admin, the proposer while four eyes are off)."""
    actor.require_role(Role.PLATFORM_ADMIN)
    row = await _pending(session, actor, policy_id)
    flag = await _second_person(ctx, session, actor, row)
    now = ctx.clock()
    row.status = "rejected"
    row.decided_by = actor.sub
    row.decided_at = now
    row.decision_reason = reason
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.POLICY_REJECTED,
        actor_sub=actor.sub,
        now=now,
        subject={"policy_id": str(row.id), "kind": row.kind},
        data={"version": row.version, **flag},
    )
    return row
