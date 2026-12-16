"""Four eyes for tenant branding (ADR-0059, ADR-0030).

A branding change (name, tagline, colour), a logo upload, a logo removal
and a reset are *proposed*: they wait as a :class:`ConfigChange` of the
collection ``branding`` until a platform administrator approves them
through ``POST /config-changes/{id}:approve``. The proposer decides her own
change only while the platform four-eyes setting is off (Fidonis/papaia#808).
A newer proposal supersedes the older
one, so at most one branding change waits at a time.

A proposed logo is not part of the change document (it may be 512 KiB of
binary data); it waits in ``tenant_branding.pending_logo`` and the change
carries its hash. Approval moves it into place only when the hash still
matches.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import ConfigChange, TenantBranding
from papaia_studio_control_plane.services import branding as service
from papaia_studio_control_plane.services import configdocs

__all__ = [
    "ACTIONS",
    "CHANGE_NAME",
    "COLLECTION",
    "apply_change",
    "check_version",
    "discard_change",
    "pending_change",
    "propose",
    "proposed_state",
    "state",
]

COLLECTION = "branding"
CHANGE_NAME = "console"
ACTIONS = ("update", "logo_upload", "logo_delete", "reset")
_FIELDS = ("name", "tagline", "accent", "accent_custom")


def state(row: TenantBranding | None) -> dict[str, Any]:
    """What is set, as the change diff shows it (the logo by type, size and hash)."""
    if row is None:
        return {**dict.fromkeys(_FIELDS), "accent": "gold", "logo": None}
    logo = (
        None
        if row.logo is None
        else {"media_type": row.logo_media_type, "size": len(row.logo), "sha256": row.logo_sha256}
    )
    return {
        "name": row.name,
        "tagline": row.tagline,
        "accent": row.accent,
        "accent_custom": row.accent_custom,
        "logo": logo,
    }


def proposed_state(current: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """The settings after ``spec`` is applied to ``current``."""
    action = spec.get("action")
    if action == "update":
        return {**current, **{k: spec.get(k) for k in _FIELDS}}
    if action == "logo_upload":
        logo = {k: spec.get(k) for k in ("media_type", "size", "sha256")}
        return {**current, "logo": logo}
    if action == "logo_delete":
        return {**current, "logo": None}
    return state(None)


def check_version(row: TenantBranding | None, version: int | None) -> None:
    """409 when the form was loaded from an older version than the one in force."""
    current = row.version if row is not None else 0
    if version is not None and version != current:
        raise conflict(
            "branding_version_conflict",
            "Someone else changed the branding in the meantime. Reload and try again.",
        )


async def pending_change(session: AsyncSession, tenant: str) -> ConfigChange | None:
    """The branding change that waits for a second administrator, if any."""
    return (
        await session.execute(
            select(ConfigChange)
            .where(
                ConfigChange.tenant_id == tenant,
                ConfigChange.collection == COLLECTION,
                ConfigChange.status == "pending",
            )
            .order_by(ConfigChange.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _staging_row(session: AsyncSession, tenant: str) -> TenantBranding:
    """The locked row (created with the defaults); proposing never bumps its version."""
    row = await service.get_branding(session, tenant, for_update=True)
    if row is None:
        row = TenantBranding(tenant_id=tenant, accent="gold", version=0)
        session.add(row)
    return row


async def propose(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    spec: dict[str, Any],
    *,
    logo: tuple[bytes, str] | None = None,
) -> ConfigChange | None:
    """Queue ``spec`` for a second administrator; ``None`` when it changes nothing."""
    current_row = await service.get_branding(session, actor.tenant)
    current = state(current_row)
    proposed = proposed_state(current, spec)
    if proposed == current:
        return None
    diff = configdocs.unified_diff(COLLECTION, CHANGE_NAME, current, proposed)
    row = await _staging_row(session, actor.tenant)
    # A newer proposal supersedes the older one, and with it a waiting logo.
    row.pending_logo = logo[0] if logo is not None else None
    row.pending_logo_media_type = logo[1] if logo is not None else None
    row.pending_logo_sha256 = service.logo_digest(logo[0]) if logo is not None else None
    await session.flush()
    return await configdocs.propose_change(ctx, session, actor, COLLECTION, CHANGE_NAME, spec, diff)


async def apply_change(
    ctx: AppContext, session: AsyncSession, actor: Actor, change: ConfigChange
) -> None:
    """Make an approved change take effect (called by the config-changes approval)."""
    spec = dict(change.spec)
    action = str(spec.get("action"))
    row = await service.row_for_change(session, actor.tenant, None, ctx.clock(), change.proposed_by)
    data: dict[str, Any] = {"action": action, "change_id": str(change.id)}
    if action == "update":
        before = (row.name, row.tagline, row.accent, row.accent_custom)
        after = tuple(spec.get(field) for field in _FIELDS)
        row.name, row.tagline, row.accent_custom = after[0], after[1], after[3]
        row.accent = str(after[2] or "gold")
        data["changed"] = [
            field for field, old, new in zip(_FIELDS, before, after, strict=True) if old != new
        ]
        data["accent"] = row.accent
    elif action == "logo_upload":
        if row.pending_logo is None or row.pending_logo_sha256 != spec.get("sha256"):
            raise conflict(
                "branding_logo_missing",
                "The proposed logo is no longer available. Upload it again.",
            )
        row.logo, row.logo_media_type, row.logo_sha256 = (
            row.pending_logo,
            row.pending_logo_media_type,
            row.pending_logo_sha256,
        )
        data.update(
            {"media_type": row.logo_media_type, "size": len(row.logo), "sha256": row.logo_sha256}
        )
    elif action == "logo_delete":
        row.logo = row.logo_media_type = row.logo_sha256 = None
    else:
        row.name = row.tagline = row.accent_custom = None
        row.accent = "gold"
        row.logo = row.logo_media_type = row.logo_sha256 = None
    row.pending_logo = row.pending_logo_media_type = row.pending_logo_sha256 = None
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.BRANDING_CHANGED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"setting": "branding"},
        data=data,
    )
    await session.flush()


async def discard_change(session: AsyncSession, tenant: str, change: ConfigChange) -> None:
    """A rejected logo proposal drops the waiting logo."""
    if change.collection != COLLECTION or change.spec.get("action") != "logo_upload":
        return
    row = await service.get_branding(session, tenant, for_update=True)
    if row is not None and row.pending_logo_sha256 == change.spec.get("sha256"):
        row.pending_logo = row.pending_logo_media_type = row.pending_logo_sha256 = None
        await session.flush()
