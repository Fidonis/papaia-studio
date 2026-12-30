"""Symbols and web app manifests of apps on a home screen (ADR-0105, ADR-0115).

``GET /gw/v1/home-screen-icons/<symbol>-<colour>-<side>.png``
``GET /gw/v1/home-screen-manifest?app=<id>&slug=<slug>&name=<name>&icon=<symbol>&color=<colour>``

An author chooses a symbol and a colour from fixed lists
(:class:`papaia_studio_core.manifest.HomeScreenSpec`); the picture is drawn
here. The address names no app and the answer is the same for everyone, so the
route needs no session: the operating system reads the pictures without one.
Which app carries which symbol stands only in the app's web app manifest, and
the control plane gives that only to people who may open the app.

The pictures lie in the package as palette images (``home_screen_icons/``,
written by ``scripts/home-screen-icons.mjs``): palette entry ``i`` is the share
``i / (LEVELS - 1)`` of white over the ground. Colouring one means writing
another palette, so no imaging library is needed.

The manifest route is built the same way (ADR-0115): WebKit reads a manifest
without the session, whatever the link says, so a manifest that needs one gives
an iPhone nothing. The console, after the launch has answered, puts everything
the manifest says into its address; the route only checks the values against
the same rules as the app manifest and writes them back as a web app manifest.
It looks nothing up, so it cannot tell anybody whether an app exists, and the
answer to an address is the same for everyone.
"""

from __future__ import annotations

import json
import re
import struct
import uuid
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response

from papaia_studio_core.manifest import (
    HOME_SCREEN_COLORS,
    HOME_SCREEN_NAME_PATTERN,
    SLUG_PATTERN,
    HomeScreenColor,
    HomeScreenIcon,
)

__all__ = [
    "ICON_SIZES",
    "LEVELS",
    "MANIFEST_ICON_SIZES",
    "home_screen_icon",
    "register_home_screen_routes",
    "web_app_manifest",
]

#: 180 is the side Apple's devices ask for, 192 and 512 the ones of the web app manifest.
ICON_SIZES: Final = (180, 192, 512)
#: Palette entries from the ground colour to white.
LEVELS: Final = 64
ICONS_DIR: Final = Path(__file__).resolve().parent / "home_screen_icons"
_NAME = re.compile(r"([a-z0-9-]{1,40})-([a-z]{1,12})-(\d{3})\.png")
#: Length of the PNG signature and the IHDR chunk; the palette follows them.
_PALETTE_AT: Final = 8 + 25
_HEADERS: Final = {
    # Not immutable: a later release may draw a symbol differently.
    "Cache-Control": "public, max-age=86400",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}
#: Sides of the pictures a web app manifest names (what browsers ask for).
MANIFEST_ICON_SIZES: Final = (192, 512)
#: The parameters of a manifest address, each exactly once.
_MANIFEST_PARAMS: Final = frozenset({"app", "slug", "name", "icon", "color"})
#: The app's name stands in for a missing home screen name, so it may be longer
#: than the 30 characters of ``spec.home_screen.name``, but stays one plain line.
_MAX_NAME: Final = 120
_MAX_QUERY: Final = 1024
_NAME_TEXT: Final = re.compile(HOME_SCREEN_NAME_PATTERN)
_SLUG: Final = re.compile(SLUG_PATTERN)
_NOT_FOUND: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _palette(color: str) -> bytes:
    """The PLTE chunk from ``color`` (``#rrggbb``) to white."""
    ground = bytes.fromhex(color.removeprefix("#"))
    top = LEVELS - 1
    data = bytes(
        (part * (top - level) + 255 * level + top // 2) // top
        for level in range(LEVELS)
        for part in ground
    )
    body = b"PLTE" + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


@lru_cache(maxsize=256)
def home_screen_icon(icon: HomeScreenIcon, color: HomeScreenColor, size: int) -> bytes:
    """The PNG of ``icon`` in white on ``color``, ``size`` pixels wide and high."""
    source = (ICONS_DIR / f"{icon.value}-{size}.png").read_bytes()
    (length,) = struct.unpack(">I", source[_PALETTE_AT : _PALETTE_AT + 4])
    if source[_PALETTE_AT + 4 : _PALETTE_AT + 8] != b"PLTE" or length != LEVELS * 3:
        raise ValueError(f"{icon.value}-{size}.png has no palette of {LEVELS} entries")
    rest = source[_PALETTE_AT + 12 + length :]
    return source[:_PALETTE_AT] + _palette(HOME_SCREEN_COLORS[color]) + rest


def web_app_manifest(
    app_id: str, slug: str, name: str, icon: HomeScreenIcon, color: HomeScreenColor
) -> dict[str, Any]:
    """The web app manifest of one app, as the control plane writes it (ADR-0105).

    The ``id`` survives a new slug; the scope ends with a slash, so
    ``/a/orders/`` never covers ``/a/orders-old``.
    """
    own = f"/a/{slug}/"
    ground = HOME_SCREEN_COLORS[color]
    return {
        "id": f"/run/{app_id}",
        "name": name,
        "short_name": name,
        "start_url": own,
        "scope": own,
        "display": "standalone",
        "background_color": ground,
        "theme_color": ground,
        "prefer_related_applications": False,
        "icons": [
            {
                "src": f"/gw/v1/home-screen-icons/{icon.value}-{color.value}-{size}.png",
                "sizes": f"{size}x{size}",
                "type": "image/png",
                "purpose": purpose,
            }
            for purpose in ("any", "maskable")
            for size in MANIFEST_ICON_SIZES
        ],
    }


def _manifest_from_query(request: Request) -> dict[str, Any] | None:
    """The manifest an address describes, or ``None`` for any address that breaks a rule."""
    if len(request.url.query) > _MAX_QUERY:
        return None
    pairs = request.query_params.multi_items()
    values = dict(pairs)
    if len(pairs) != len(values) or set(values) != _MANIFEST_PARAMS:
        return None
    try:
        app_id = str(uuid.UUID(values["app"]))
        icon, color = HomeScreenIcon(values["icon"]), HomeScreenColor(values["color"])
    except ValueError:
        return None
    name, slug = values["name"], values["slug"]
    # One spelling per app: the canonical one the control plane writes.
    if app_id != values["app"] or not _SLUG.fullmatch(slug):
        return None
    if len(name) > _MAX_NAME or not _NAME_TEXT.fullmatch(name):
        return None
    return web_app_manifest(app_id, slug, name, icon, color)


def register_home_screen_routes(app: FastAPI) -> None:
    """Add the routes of the symbols and of the manifests."""

    @app.get("/gw/v1/home-screen-manifest", include_in_schema=False)
    async def manifest(request: Request) -> Response:
        found = _manifest_from_query(request)
        if found is None:
            return PlainTextResponse("not found", status_code=404, headers=_NOT_FOUND)
        body = json.dumps(found, ensure_ascii=False, separators=(",", ":")).encode()
        # The answer is the address written out: the same for everyone, never data.
        return Response(body, media_type="application/manifest+json", headers=_HEADERS)

    @app.get("/gw/v1/home-screen-icons/{name}", include_in_schema=False)
    async def icon(name: str) -> Response:
        match = _NAME.fullmatch(name)
        if match is not None and int(match[3]) in ICON_SIZES:
            try:
                chosen, color = HomeScreenIcon(match[1]), HomeScreenColor(match[2])
            except ValueError:
                pass
            else:
                data = home_screen_icon(chosen, color, int(match[3]))
                return Response(data, media_type="image/png", headers=_HEADERS)
        return PlainTextResponse(
            "not found", status_code=404, headers={"Cache-Control": "no-store"}
        )
