"""Tenant branding: name, tagline, logo and accent colour of the console (ADR-0059).

Platform administrators replace the product name and the "by Fidonis GmbH"
line, upload a logo and choose the action colour. The rules follow the
papaia manager's branding settings, so both products behave alike:

* ``name``: at most 40 characters; blank means the product name.
* ``tagline``: at most 60 characters; ``None`` means the default line,
  an empty string hides the second line.
* logo: at most 512 KiB, PNG, JPEG, WebP or SVG recognised by its leading
  bytes (never by the file name or the declared type). An SVG with scripts,
  foreign objects, event handlers, ``javascript:`` URLs, entity declarations
  or frames is refused. The console only ever shows it through ``<img>``.
* accent: the presets ``gold`` (default) and ``blue``, or a custom hex colour.
  A custom colour must carry button text at WCAG AA (4.5:1) with either white
  or ink text; the better of the two is chosen and returned as
  ``accent_text``.

Branding is presentation only: it never changes a policy, so it does not bump
the tenant's policy version. Every change is on the governance trail.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.errors import conflict, unprocessable
from papaia_studio_control_plane.models import TenantBranding

__all__ = [
    "ACCENT_PRESETS",
    "DEFAULT_NAME",
    "DEFAULT_TAGLINE",
    "INK",
    "MAX_LOGO_BYTES",
    "MAX_NAME_LENGTH",
    "MAX_TAGLINE_LENGTH",
    "WHITE",
    "Accent",
    "Effective",
    "accent_text_for",
    "contrast_ratio",
    "detect_logo_type",
    "effective",
    "get_branding",
    "logo_digest",
    "normalise_hex",
    "resolve_accent",
    "row_for_change",
    "validate_logo",
    "validate_text",
]

DEFAULT_NAME = "papaia Studio"
DEFAULT_TAGLINE = "by Fidonis GmbH"
MAX_NAME_LENGTH = 40
MAX_TAGLINE_LENGTH = 60
MAX_LOGO_BYTES = 512 * 1024
#: Minimum contrast of button text on the accent fill (WCAG 2.2 AA, normal text).
MIN_CONTRAST = 4.5

WHITE = "#ffffff"
INK = "#07070a"

Accent = Literal["gold", "blue", "custom"]

#: Fill and text colour of the presets in the light theme; they match the
#: ``--color-primary`` and ``--color-on-primary`` tokens of the console.
ACCENT_PRESETS: dict[str, tuple[str, str]] = {
    "gold": ("#94691c", WHITE),
    "blue": ("#0a2f4d", WHITE),
}

_HEX = re.compile(r"#?([0-9a-fA-F]{6})")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]")
_SVG_FORBIDDEN = re.compile(
    rb"<\s*script|<\s*foreignObject|\son[a-z]+\s*=|javascript:|<\s*!ENTITY|<\s*iframe",
    re.IGNORECASE,
)
_SVG_SNIFF_BYTES = 4096


@dataclass(frozen=True, slots=True)
class Effective:
    """What the console shows."""

    name: str
    tagline: str
    accent: Accent
    accent_color: str
    accent_text: str
    logo_sha256: str | None


# -- validation --------------------------------------------------------------------------------


def validate_text(value: str | None, *, field: str, limit: int) -> str | None:
    """Strip control characters and outer white space; refuse what is too long."""
    if value is None:
        return None
    cleaned = _CONTROL_CHARS.sub("", value).strip()
    if len(cleaned) > limit:
        raise unprocessable(
            "branding_text_too_long",
            f"The {field} may have at most {limit} characters.",
            field=field,
            limit=limit,
        )
    return cleaned


def normalise_hex(value: str) -> str:
    """``#rrggbb`` in lower case, or 422."""
    match = _HEX.fullmatch(value.strip())
    if match is None:
        raise unprocessable(
            "branding_accent_invalid", "The accent colour must be a hex colour like #1b5e8c."
        )
    return f"#{match.group(1).lower()}"


def _luminance(hex_colour: str) -> float:
    channels = []
    for i in (1, 3, 5):
        c = int(hex_colour[i : i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)  # noqa: PLR2004
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first: str, second: str) -> float:
    """WCAG 2.2 contrast ratio of two ``#rrggbb`` colours."""
    a, b = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def accent_text_for(colour: str) -> str | None:
    """White or ink, whichever reads better on ``colour``; ``None`` below 4.5:1 for both."""
    white = contrast_ratio(colour, WHITE)
    ink = contrast_ratio(colour, INK)
    best, ratio = (WHITE, white) if white >= ink else (INK, ink)
    return best if ratio >= MIN_CONTRAST else None


def detect_logo_type(data: bytes) -> str | None:
    """Media type from the leading bytes, or ``None`` for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":  # noqa: PLR2004
        return "image/webp"
    head = data[:_SVG_SNIFF_BYTES].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if (head.startswith((b"<svg", b"<?xml"))) and b"<svg" in head:
        return "image/svg+xml"
    return None


def validate_logo(data: bytes) -> str:
    """Media type of an acceptable logo, or 422."""
    if not data:
        raise unprocessable("branding_logo_empty", "The file is empty.")
    if len(data) > MAX_LOGO_BYTES:
        raise unprocessable(
            "branding_logo_too_large",
            f"The logo may be at most {MAX_LOGO_BYTES // 1024} KB.",
            limit=MAX_LOGO_BYTES,
        )
    media_type = detect_logo_type(data)
    if media_type is None:
        raise unprocessable(
            "branding_logo_type", "Only PNG, JPEG, WebP and SVG images can be used as a logo."
        )
    if media_type == "image/svg+xml" and _SVG_FORBIDDEN.search(data):
        raise unprocessable(
            "branding_logo_unsafe",
            "The SVG contains scripts, embedded content or event handlers and cannot be used.",
        )
    return media_type


def resolve_accent(accent: Accent, custom: str | None) -> tuple[str | None, str, str]:
    """``(stored custom colour, fill, text)`` for a requested accent, or 422."""
    if accent != "custom":
        fill, text = ACCENT_PRESETS[accent]
        return None, fill, text
    if custom is None:
        raise unprocessable("branding_accent_invalid", "Choose a custom colour.")
    colour = normalise_hex(custom)
    on_colour = accent_text_for(colour)
    if on_colour is None:
        raise unprocessable(
            "branding_accent_contrast",
            "Neither white nor black text reaches a contrast of 4.5:1 on this colour. "
            "Choose a lighter or darker shade.",
            white=round(contrast_ratio(colour, WHITE), 2),
            ink=round(contrast_ratio(colour, INK), 2),
        )
    return colour, colour, on_colour


# -- storage -----------------------------------------------------------------------------------


async def get_branding(
    session: AsyncSession, tenant: str, *, for_update: bool = False
) -> TenantBranding | None:
    """The tenant's branding row (``None`` until something was changed)."""
    query = select(TenantBranding).where(TenantBranding.tenant_id == tenant)
    if for_update:
        query = query.with_for_update()
    return (await session.execute(query)).scalar_one_or_none()


async def row_for_change(
    session: AsyncSession, tenant: str, version: int | None, now: datetime, sub: str
) -> TenantBranding:
    """The locked row to change (created on first use); 409 when ``version`` is stale."""
    row = await get_branding(session, tenant, for_update=True)
    current = row.version if row is not None else 0
    if version is not None and version != current:
        raise conflict(
            "branding_version_conflict",
            "Someone else changed the branding in the meantime. Reload and try again.",
        )
    if row is None:
        row = TenantBranding(tenant_id=tenant, accent="gold", version=0)
        session.add(row)
    row.version = current + 1
    row.updated_at = now
    row.updated_by = sub
    return row


def effective(row: TenantBranding | None) -> Effective:
    """The branding the console shows, with defaults filled in."""
    if row is None:
        fill, text = ACCENT_PRESETS["gold"]
        return Effective(DEFAULT_NAME, DEFAULT_TAGLINE, "gold", fill, text, None)
    # The table constraint admits only the three values.
    accent = cast("Accent", row.accent)
    if accent == "custom" and row.accent_custom is not None:
        fill = row.accent_custom
        text = accent_text_for(fill) or INK
    else:
        accent = "gold" if accent == "custom" else accent
        fill, text = ACCENT_PRESETS[accent]
    return Effective(
        name=row.name or DEFAULT_NAME,
        tagline=DEFAULT_TAGLINE if row.tagline is None else row.tagline,
        accent=accent,
        accent_color=fill,
        accent_text=text,
        logo_sha256=row.logo_sha256 if row.logo is not None else None,
    )


def logo_digest(data: bytes) -> str:
    """Content hash of a logo; part of its URL, so a new logo is never served from cache."""
    return hashlib.sha256(data).hexdigest()
