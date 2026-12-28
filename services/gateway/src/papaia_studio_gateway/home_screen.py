"""Symbols of apps on a home screen (ADR-0105).

``GET /gw/v1/home-screen-icons/<symbol>-<colour>-<side>.png``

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
"""

from __future__ import annotations

import re
import struct
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Final

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, Response

from papaia_studio_core.manifest import HOME_SCREEN_COLORS, HomeScreenColor, HomeScreenIcon

__all__ = ["ICON_SIZES", "LEVELS", "home_screen_icon", "register_home_screen_routes"]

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


def register_home_screen_routes(app: FastAPI) -> None:
    """Add the route of the symbols."""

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
