"""Kiosk and shift-terminal devices (S9, ADR-0042).

Shared terminals must never let the next person work under the previous
person's name. Administrators register a device (allowed apps, idle and
session limits, export on or off) and hand out a one-time enrolment code
(ten minutes). The gateway exchanges the code once for a device secret,
which only the gateway's cookie holds; the control plane keeps hashes only.
Revoking a device writes a ``kiosk_device_revoked`` feed entry so every
kiosk session on it ends within one poll (M6).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from papaia_studio_control_plane.auth import TENANT_PATTERN
from papaia_studio_control_plane.context import (
    ActorDep,
    AppContext,
    ContextDep,
    SessionDep,
    internal_caller,
)
from papaia_studio_control_plane.errors import conflict, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import App, KioskDevice
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import revocations
from papaia_studio_control_plane.services.policies import active_preset

__all__ = ["admin_router", "internal_router"]

admin_router = APIRouter(prefix="/admin/kiosk-devices", tags=["admin"])
internal_router = APIRouter(
    prefix="/internal/v1", tags=["internal"], dependencies=[Depends(internal_caller)]
)
_CODE_TTL = timedelta(minutes=10)
#: No 0/O/1/I so codes read aloud at a terminal are unambiguous.
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class KioskDeviceIn(BaseModel):
    """A device registration."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=120)]
    location: Annotated[str, Field(max_length=200)] = ""
    allowed_app_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    idle_seconds: Annotated[int, Field(ge=30, le=600)] = 120
    max_session_minutes: Annotated[int, Field(ge=5, le=720)] = 480
    allow_export: bool = False


class KioskDevicePatch(BaseModel):
    """Fields to change."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    location: Annotated[str, Field(max_length=200)] | None = None
    allowed_app_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
    idle_seconds: Annotated[int, Field(ge=30, le=600)] | None = None
    max_session_minutes: Annotated[int, Field(ge=5, le=720)] | None = None
    allow_export: bool | None = None


class KioskDeviceOut(BaseModel):
    """A device (never its secret or code)."""

    id: uuid.UUID
    name: str
    location: str
    allowed_app_ids: list[uuid.UUID]
    idle_seconds: int
    max_session_minutes: int
    allow_export: bool
    enrolled: bool
    enrolment_pending: bool
    created_at: datetime
    revoked_at: datetime | None


class EnrolmentCodeOut(BaseModel):
    """A one-time code, shown once."""

    code: str
    expires_at: datetime


def _out(row: KioskDevice, now: datetime) -> KioskDeviceOut:
    return KioskDeviceOut(
        id=row.id,
        name=row.name,
        location=row.location,
        allowed_app_ids=[uuid.UUID(str(a)) for a in row.allowed_app_ids or []],
        idle_seconds=row.idle_seconds,
        max_session_minutes=row.max_session_minutes,
        allow_export=row.allow_export,
        enrolled=row.secret_hash is not None,
        enrolment_pending=row.enrolment_expires_at is not None and row.enrolment_expires_at > now,
        created_at=row.created_at,
        revoked_at=row.revoked_at,
    )


async def _check(
    ctx: AppContext, session: SessionDep, tenant: str, idle: int, apps: list[uuid.UUID]
) -> None:
    preset = await active_preset(ctx, session, tenant)
    if idle > preset.kiosk_max_idle_seconds:
        raise unprocessable(
            "kiosk_idle_too_long",
            f"Kiosk devices sign out after at most {preset.kiosk_max_idle_seconds} seconds.",
        )
    if apps:
        found = set(
            (
                await session.execute(
                    select(App.id).where(App.tenant_id == tenant, App.id.in_(apps))
                )
            ).scalars()
        )
        if found != set(apps):
            raise unprocessable("app_unknown", "Every allowed app must exist in this tenant.")


async def _device(session: SessionDep, tenant: str, device_id: uuid.UUID) -> KioskDevice:
    row = (
        await session.execute(
            select(KioskDevice)
            .where(KioskDevice.tenant_id == tenant, KioskDevice.id == device_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("kiosk device")
    return row


async def _trail(
    ctx: AppContext, session: SessionDep, row: KioskDevice, sub: str | None, event: TrailEventType
) -> None:
    await ctx.trail.append(
        session,
        tenant=row.tenant_id,
        event_type=event,
        actor_sub=sub,
        now=ctx.clock(),
        subject={"device_id": str(row.id)},
        data={"name": row.name},
    )


@admin_router.get("", response_model=list[KioskDeviceOut])
async def list_devices(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[KioskDeviceOut]:
    """All devices of the tenant."""
    actor.require_role(Role.PLATFORM_ADMIN)
    rows = (
        await session.execute(
            select(KioskDevice)
            .where(KioskDevice.tenant_id == actor.tenant)
            .order_by(KioskDevice.created_at)
        )
    ).scalars()
    return [_out(r, ctx.clock()) for r in rows]


class KioskAppChoiceOut(BaseModel):
    """An app an administrator can allow on a kiosk device (UI-13)."""

    id: uuid.UUID
    name: str
    slug: str
    released: bool = Field(description="The app has a released version a device can start")


@admin_router.get("/app-choices", response_model=list[KioskAppChoiceOut])
async def list_app_choices(session: SessionDep, actor: ActorDep) -> list[KioskAppChoiceOut]:
    """Names of the tenant's apps for the device form's app picker (UI-13).

    Platform administrators register devices but are not inventory readers,
    so they get names and slugs only: no owners, data classes or reach.
    Archived apps are left out; apps without a release are marked.
    """
    actor.require_role(Role.PLATFORM_ADMIN)
    rows = (
        await session.execute(
            select(App.id, App.name, App.slug, App.current_release_id)
            .where(App.tenant_id == actor.tenant, App.state != "archived")
            .order_by(App.name, App.slug)
            .limit(500)
        )
    ).all()
    return [
        KioskAppChoiceOut(
            id=r.id, name=r.name, slug=r.slug, released=r.current_release_id is not None
        )
        for r in rows
    ]


@admin_router.post("", response_model=KioskDeviceOut, status_code=status.HTTP_201_CREATED)
async def create_device(
    body: KioskDeviceIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> KioskDeviceOut:
    """Register a device."""
    actor.require_role(Role.PLATFORM_ADMIN)
    await _check(ctx, session, actor.tenant, body.idle_seconds, body.allowed_app_ids)
    row = KioskDevice(
        tenant_id=actor.tenant,
        name=body.name,
        location=body.location,
        allowed_app_ids=[str(a) for a in body.allowed_app_ids],
        idle_seconds=body.idle_seconds,
        max_session_minutes=body.max_session_minutes,
        allow_export=body.allow_export,
        created_by=actor.sub,
        created_at=ctx.clock(),
    )
    session.add(row)
    await session.flush()
    await _trail(ctx, session, row, actor.sub, TrailEventType.KIOSK_DEVICE_CREATED)
    return _out(row, ctx.clock())


@admin_router.patch("/{device_id}", response_model=KioskDeviceOut)
async def change_device(
    device_id: uuid.UUID,
    body: KioskDevicePatch,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> KioskDeviceOut:
    """Change a device's settings; the person signed in on it must sign in again.

    The gateway keeps the device settings of a kiosk session (allowed apps,
    export, idle time) for the whole session. Without an end, removing export
    or an app from a terminal would not apply to whoever is signed in until
    their session ran out (RT-13, third review round). The change therefore
    writes the same feed entry as a revocation (reason ``changed``), which
    ends the device's sessions within one gateway poll; the device itself
    stays enrolled.
    """
    actor.require_role(Role.PLATFORM_ADMIN)
    row = await _device(session, actor.tenant, device_id)
    if row.revoked_at is not None:
        raise conflict("device_revoked", "This device is revoked.")
    values = body.model_dump(exclude_unset=True)
    idle = values.get("idle_seconds", row.idle_seconds)
    apps = values.get("allowed_app_ids")
    await _check(ctx, session, actor.tenant, idle, apps or [])
    for key, value in values.items():
        if key == "allowed_app_ids":
            value = [str(a) for a in value or []]  # noqa: PLW2901 - stored as text
        setattr(row, key, value)
    if values:
        await revocations.record(
            ctx,
            session,
            actor.tenant,
            f"kiosk:{row.id}",
            "kiosk_device_revoked",
            reason="changed",
            created_by=actor.sub,
            device_id=row.id,
        )
    await _trail(ctx, session, row, actor.sub, TrailEventType.KIOSK_DEVICE_CHANGED)
    return _out(row, ctx.clock())


@admin_router.post("/{device_id}:revoke", response_model=KioskDeviceOut)
async def revoke_device(
    device_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> KioskDeviceOut:
    """Revoke a device; its kiosk sessions end within one gateway poll."""
    actor.require_role(Role.PLATFORM_ADMIN)
    row = await _device(session, actor.tenant, device_id)
    if row.revoked_at is None:
        row.revoked_at = ctx.clock()
        row.secret_hash = None
        row.enrolment_code_hash = None
        row.enrolment_expires_at = None
        await revocations.record(
            ctx,
            session,
            actor.tenant,
            f"kiosk:{row.id}",
            "kiosk_device_revoked",
            reason="admin",
            created_by=actor.sub,
            device_id=row.id,
        )
        await _trail(ctx, session, row, actor.sub, TrailEventType.KIOSK_DEVICE_REVOKED)
    return _out(row, ctx.clock())


@admin_router.post("/{device_id}:enrolment-code", response_model=EnrolmentCodeOut)
async def enrolment_code(
    device_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> EnrolmentCodeOut:
    """A one-time enrolment code (ten minutes); a new code replaces the device secret."""
    actor.require_role(Role.PLATFORM_ADMIN)
    row = await _device(session, actor.tenant, device_id)
    if row.revoked_at is not None:
        raise conflict("device_revoked", "This device is revoked.")
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    code = f"{raw[:4]}-{raw[4:]}"
    expires = ctx.clock() + _CODE_TTL
    row.enrolment_code_hash = _hash(f"{row.tenant_id}:{code}")
    row.enrolment_expires_at = expires
    await _trail(ctx, session, row, actor.sub, TrailEventType.KIOSK_ENROLMENT_ISSUED)
    return EnrolmentCodeOut(code=code, expires_at=expires)


class VerifyIn(BaseModel):
    """Either an enrolment code (exchanged once) or a device id with its secret."""

    model_config = ConfigDict(extra="forbid")

    tenant: Annotated[str, Field(pattern=TENANT_PATTERN)]
    enrolment_code: Annotated[str, Field(pattern=r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")] | None = None
    device_id: uuid.UUID | None = None
    secret: Annotated[str, Field(min_length=32, max_length=128)] | None = None


class DeviceConfigOut(BaseModel):
    """Configuration the gateway applies to kiosk sessions on the device."""

    device_id: uuid.UUID
    name: str
    #: Shown with the name on the signed-out start page (UI-12).
    location: str = ""
    allowed_app_ids: list[uuid.UUID]
    idle_seconds: int
    max_session_minutes: int
    allow_export: bool
    #: Only on enrolment: the new device secret for the gateway's cookie.
    secret: str | None = None


@internal_router.post("/kiosk-devices:verify", response_model=DeviceConfigOut)
async def verify_device(body: VerifyIn, ctx: ContextDep, session: SessionDep) -> DeviceConfigOut:
    """Exchange an enrolment code once, or check a device secret (404 otherwise)."""
    now = ctx.clock()
    secret: str | None = None
    if body.enrolment_code is not None:
        code_hash = _hash(f"{body.tenant}:{body.enrolment_code}")
        row = (
            await session.execute(
                select(KioskDevice)
                .where(
                    KioskDevice.tenant_id == body.tenant,
                    KioskDevice.enrolment_code_hash == code_hash,
                    KioskDevice.revoked_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.enrolment_expires_at is None or row.enrolment_expires_at <= now:
            raise not_found("kiosk device")
        secret = secrets.token_urlsafe(32)
        row.secret_hash = _hash(secret)
        row.enrolment_code_hash = None
        row.enrolment_expires_at = None
        await _trail(ctx, session, row, None, TrailEventType.KIOSK_DEVICE_ENROLLED)
    elif body.device_id is not None and body.secret is not None:
        row = (
            await session.execute(
                select(KioskDevice).where(
                    KioskDevice.tenant_id == body.tenant,
                    KioskDevice.id == body.device_id,
                    KioskDevice.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if (
            row is None
            or row.secret_hash is None
            or not hmac.compare_digest(row.secret_hash, _hash(body.secret))
        ):
            raise not_found("kiosk device")
    else:
        raise unprocessable(
            "verify_input", "Give an enrolment code, or a device id with its secret."
        )
    return DeviceConfigOut(
        device_id=row.id,
        name=row.name,
        location=row.location or "",
        allowed_app_ids=[uuid.UUID(str(a)) for a in row.allowed_app_ids or []],
        idle_seconds=row.idle_seconds,
        max_session_minutes=row.max_session_minutes,
        allow_export=row.allow_export,
        secret=secret,
    )
