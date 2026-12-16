"""``/api/v1/branding`` and ``/api/v1/admin/branding``: tenant branding of the console (ADR-0059).

Everyone who is signed in reads the effective branding and the logo (the
console shell and kiosk terminals show them). Only platform administrators
change it: a change, logo upload, logo removal or reset is proposed (202)
and takes effect when a platform administrator approves it through
``/config-changes`` (ADR-0030), a second one while the platform four-eyes
setting is on (Fidonis/papaia#808). Proposal,
approval, rejection and the change itself are on the governance trail.
The rules are in :mod:`papaia_studio_control_plane.services.branding` and
:mod:`papaia_studio_control_plane.services.branding_changes`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, File, Response, UploadFile
from pydantic import Field

from papaia_studio_control_plane.api.schemas import Input, Output
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found
from papaia_studio_control_plane.models import ConfigChange, TenantBranding
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import branding as service
from papaia_studio_control_plane.services import branding_changes as changes
from papaia_studio_control_plane.services.reporting import display_names

router = APIRouter(prefix="/branding", tags=["branding"])
admin_router = APIRouter(prefix="/admin/branding", tags=["branding"])

_LOGO_MEDIA_TYPES = ("image/png", "image/jpeg", "image/webp", "image/svg+xml")
#: An SVG logo is a document of its own: no script, no fetches, sandboxed.
_SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


class BrandingOut(Output):
    """The branding the console shows, defaults filled in."""

    name: str
    tagline: str = Field(description="Empty: no second line under the name.")
    accent: Literal["gold", "blue", "custom"]
    accent_color: str = Field(description="Fill of primary buttons in the light theme, #rrggbb.")
    accent_text: str = Field(description="Text colour on the fill: white or ink, at least 4.5:1.")
    logo_url: str | None = Field(description="Relative URL of the logo; changes with its content.")


class BrandingSettingsOut(Output):
    """What an administrator set (``None``: the default applies)."""

    name: str | None
    tagline: str | None
    accent: Literal["gold", "blue", "custom"]
    accent_custom: str | None
    logo_media_type: str | None
    logo_size: int | None
    version: int
    updated_at: datetime | None


class BrandingPendingOut(Output):
    """A branding change that waits for a second platform administrator."""

    change_id: uuid.UUID
    action: Literal["update", "logo_upload", "logo_delete", "reset"]
    name: str | None = Field(description="Name after approval (None: the product name).")
    tagline: str | None
    accent: Literal["gold", "blue", "custom"]
    accent_custom: str | None
    logo_media_type: str | None = Field(description="Type of the logo after approval.")
    logo_size: int | None
    logo_url: str | None = Field(
        description="The proposed logo (administrators only) or the one that stays."
    )
    diff: str
    proposed_by: str = Field(description="Display name of the proposer.")
    proposed_at: datetime
    is_own: bool = Field(
        description="The caller proposed it; someone else decides while four eyes are on."
    )


class BrandingAdminOut(Output):
    """Settings, the effective branding, a waiting change and the limits for the form."""

    settings: BrandingSettingsOut
    effective: BrandingOut
    pending: BrandingPendingOut | None
    default_name: str
    default_tagline: str
    max_name_length: int
    max_tagline_length: int
    max_logo_bytes: int


class BrandingIn(Input):
    """Name, tagline and accent colour (the logo has its own routes)."""

    name: str | None = Field(default=None, max_length=200)
    tagline: str | None = Field(
        default=None, max_length=200, description="None: default line; empty: no second line."
    )
    accent: Literal["gold", "blue", "custom"] = "gold"
    accent_custom: str | None = Field(default=None, max_length=16)
    version: int | None = Field(
        default=None, description="Version the change is based on; a stale one is refused (409)."
    )


def _effective_out(row: TenantBranding | None) -> BrandingOut:
    value = service.effective(row)
    return BrandingOut(
        name=value.name,
        tagline=value.tagline,
        accent=value.accent,
        accent_color=value.accent_color,
        accent_text=value.accent_text,
        logo_url=None
        if value.logo_sha256 is None
        else f"/api/v1/branding/logo?v={value.logo_sha256[:16]}",
    )


async def _pending_out(
    session: SessionDep, actor: Actor, row: TenantBranding | None, change: ConfigChange | None
) -> BrandingPendingOut | None:
    if change is None:
        return None
    spec: dict[str, Any] = dict(change.spec)
    after = changes.proposed_state(changes.state(row), spec)
    logo = after["logo"]
    if spec.get("action") == "logo_upload":
        logo_url: str | None = f"/api/v1/admin/branding/pending-logo?v={str(logo['sha256'])[:16]}"
    else:
        logo_url = None if logo is None else _effective_out(row).logo_url
    names = await display_names(session, actor.tenant, [change.proposed_by])
    return BrandingPendingOut(
        change_id=change.id,
        action=spec.get("action", "update"),
        name=after["name"],
        tagline=after["tagline"],
        accent=after["accent"],
        accent_custom=after["accent_custom"],
        logo_media_type=None if logo is None else logo["media_type"],
        logo_size=None if logo is None else logo["size"],
        logo_url=logo_url,
        diff=change.diff,
        proposed_by=names.get(change.proposed_by, change.proposed_by),
        proposed_at=change.created_at,
        is_own=change.proposed_by == actor.sub,
    )


async def _admin_out(session: SessionDep, actor: Actor) -> BrandingAdminOut:
    row = await service.get_branding(session, actor.tenant)
    pending = await _pending_out(
        session, actor, row, await changes.pending_change(session, actor.tenant)
    )
    settings = BrandingSettingsOut(
        name=row.name if row is not None else None,
        tagline=row.tagline if row is not None else None,
        accent=cast("service.Accent", row.accent) if row is not None else "gold",
        accent_custom=row.accent_custom if row is not None else None,
        logo_media_type=row.logo_media_type if row is not None and row.logo is not None else None,
        logo_size=len(row.logo) if row is not None and row.logo is not None else None,
        version=row.version if row is not None else 0,
        updated_at=row.updated_at if row is not None else None,
    )
    return BrandingAdminOut(
        settings=settings,
        effective=_effective_out(row),
        pending=pending,
        default_name=service.DEFAULT_NAME,
        default_tagline=service.DEFAULT_TAGLINE,
        max_name_length=service.MAX_NAME_LENGTH,
        max_tagline_length=service.MAX_TAGLINE_LENGTH,
        max_logo_bytes=service.MAX_LOGO_BYTES,
    )


# -- read (every signed-in person) -------------------------------------------------------------


@router.get("", response_model=BrandingOut, summary="Effective branding of the console")
async def get_branding(session: SessionDep, actor: ActorDep) -> BrandingOut:
    """Name, tagline, accent colour and logo URL, with defaults filled in."""
    return _effective_out(await service.get_branding(session, actor.tenant))


@router.get(
    "/logo",
    response_class=Response,
    summary="The tenant's logo",
    responses={200: {"content": {media: {} for media in _LOGO_MEDIA_TYPES}}},
)
async def get_logo(session: SessionDep, actor: ActorDep) -> Response:
    """The uploaded logo with its detected type; an SVG is sandboxed by its own CSP."""
    row = await service.get_branding(session, actor.tenant)
    if row is None or row.logo is None or row.logo_media_type is None:
        raise not_found("logo")
    return _logo_response(row.logo, row.logo_media_type)


def _logo_response(data: bytes, media_type: str) -> Response:
    headers = {
        "Cache-Control": "private, max-age=86400",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    }
    if media_type == "image/svg+xml":
        headers["Content-Security-Policy"] = _SVG_CSP
    return Response(content=data, media_type=media_type, headers=headers)


# -- administration (four eyes) ---------------------------------------------------------------


async def _propose(
    ctx: ContextDep,
    session: SessionDep,
    actor: Actor,
    response: Response,
    spec: dict[str, Any],
    *,
    logo: tuple[bytes, str] | None = None,
) -> BrandingAdminOut:
    change = await changes.propose(ctx, session, actor, spec, logo=logo)
    response.status_code = 200 if change is None else 202
    return await _admin_out(session, actor)


@admin_router.get("", response_model=BrandingAdminOut, summary="Branding settings")
async def get_admin_branding(session: SessionDep, actor: ActorDep) -> BrandingAdminOut:
    """What is set, what is shown, what waits for approval and the limits."""
    actor.require_role(Role.PLATFORM_ADMIN)
    return await _admin_out(session, actor)


@admin_router.get(
    "/pending-logo",
    response_class=Response,
    summary="The proposed logo",
    responses={200: {"content": {media: {} for media in _LOGO_MEDIA_TYPES}}},
)
async def get_pending_logo(session: SessionDep, actor: ActorDep) -> Response:
    """The logo that waits for approval, so the second administrator sees what they approve."""
    actor.require_role(Role.PLATFORM_ADMIN)
    row = await service.get_branding(session, actor.tenant)
    if row is None or row.pending_logo is None or row.pending_logo_media_type is None:
        raise not_found("logo")
    return _logo_response(row.pending_logo, row.pending_logo_media_type)


@admin_router.put(
    "",
    response_model=BrandingAdminOut,
    status_code=202,
    responses={200: {"model": BrandingAdminOut, "description": "Nothing to change."}},
    summary="Propose name, tagline and colour",
)
async def put_admin_branding(
    body: BrandingIn, ctx: ContextDep, session: SessionDep, actor: ActorDep, response: Response
) -> BrandingAdminOut:
    """Validated like the papaia manager; a custom colour must allow AA button text."""
    actor.require_role(Role.PLATFORM_ADMIN)
    name = service.validate_text(body.name, field="name", limit=service.MAX_NAME_LENGTH)
    tagline = service.validate_text(body.tagline, field="tagline", limit=service.MAX_TAGLINE_LENGTH)
    custom, _fill, _text = service.resolve_accent(body.accent, body.accent_custom)
    changes.check_version(await service.get_branding(session, actor.tenant), body.version)
    spec = {
        "action": "update",
        "name": name or None,
        "tagline": tagline,
        "accent": body.accent,
        "accent_custom": custom,
    }
    return await _propose(ctx, session, actor, response, spec)


@admin_router.put(
    "/logo",
    response_model=BrandingAdminOut,
    status_code=202,
    responses={
        200: {"model": BrandingAdminOut, "description": "The same logo is already in place."}
    },
    summary="Propose a logo",
)
async def put_logo(
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    response: Response,
    file: Annotated[UploadFile, File(description="PNG, JPEG, WebP or SVG, at most 512 KB.")],
) -> BrandingAdminOut:
    """The type is detected from the content; an unsafe SVG is refused."""
    actor.require_role(Role.PLATFORM_ADMIN)
    data = await file.read(service.MAX_LOGO_BYTES + 1)
    media_type = service.validate_logo(data)
    spec = {
        "action": "logo_upload",
        "media_type": media_type,
        "size": len(data),
        "sha256": service.logo_digest(data),
    }
    return await _propose(ctx, session, actor, response, spec, logo=(data, media_type))


@admin_router.delete(
    "/logo",
    response_model=BrandingAdminOut,
    status_code=202,
    responses={200: {"model": BrandingAdminOut, "description": "There is no logo."}},
    summary="Propose removing the logo",
)
async def delete_logo(
    ctx: ContextDep, session: SessionDep, actor: ActorDep, response: Response
) -> BrandingAdminOut:
    """After approval the console falls back to the product mark."""
    actor.require_role(Role.PLATFORM_ADMIN)
    return await _propose(ctx, session, actor, response, {"action": "logo_delete"})


@admin_router.post(
    ":reset",
    response_model=BrandingAdminOut,
    status_code=202,
    responses={
        200: {"model": BrandingAdminOut, "description": "The defaults are in place already."}
    },
    summary="Propose going back to the defaults",
)
async def reset_branding(
    ctx: ContextDep, session: SessionDep, actor: ActorDep, response: Response
) -> BrandingAdminOut:
    """After approval name, tagline, colour and logo return to the product defaults."""
    actor.require_role(Role.PLATFORM_ADMIN)
    return await _propose(ctx, session, actor, response, {"action": "reset"})
