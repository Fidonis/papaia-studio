"""Symbols of apps on a home screen (ADR-0105)."""

from __future__ import annotations

import struct
import zlib

import pytest
from gateway_testkit import Harness

from papaia_studio_core.manifest import HOME_SCREEN_COLORS, HomeScreenColor, HomeScreenIcon
from papaia_studio_gateway.home_screen import ICON_SIZES, home_screen_icon
from papaia_studio_gateway.kiosk import kiosk_route_allowed

PATH = "/gw/v1/home-screen-icons/"


def _decode(data: bytes) -> tuple[int, int, list[bytes], bytes]:
    """Width, height, palette and pixel indices; every checksum is verified."""
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    at, chunks = 8, {}
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind, body = data[at + 4 : at + 8], data[at + 8 : at + 8 + length]
        (checksum,) = struct.unpack(">I", data[at + 8 + length : at + 12 + length])
        assert zlib.crc32(kind + body) == checksum
        chunks[kind] = body
        at += 12 + length
    width, height, depth, colour_type = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    assert (depth, colour_type) == (8, 3)
    palette = [chunks[b"PLTE"][i : i + 3] for i in range(0, len(chunks[b"PLTE"]), 3)]
    raw = zlib.decompress(chunks[b"IDAT"])
    rows = [raw[y * (width + 1) : (y + 1) * (width + 1)] for y in range(height)]
    assert {row[0] for row in rows} == {0}
    return width, height, palette, b"".join(row[1:] for row in rows)


@pytest.mark.parametrize("icon", list(HomeScreenIcon))
@pytest.mark.parametrize("size", ICON_SIZES)
def test_every_symbol_is_drawn_inside_the_safe_zone(icon: HomeScreenIcon, size: int) -> None:
    width, height, palette, pixels = _decode(home_screen_icon(icon, HomeScreenColor.RED, size))
    assert (width, height) == (size, size)
    assert palette[0] == bytes.fromhex(HOME_SCREEN_COLORS[HomeScreenColor.RED][1:])
    assert palette[-1] == b"\xff\xff\xff"
    drawn = [(i % size, i // size) for i, level in enumerate(pixels) if level]
    assert drawn
    # The circle of 80 % that no device cuts away (maskable icons).
    middle = (size - 1) / 2
    assert max((x - middle) ** 2 + (y - middle) ** 2 for x, y in drawn) <= (0.4 * size) ** 2


def test_white_is_readable_on_every_colour() -> None:
    def light(part: int) -> float:
        share = part / 255
        return share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4

    assert set(HOME_SCREEN_COLORS) == set(HomeScreenColor)
    for value in HOME_SCREEN_COLORS.values():
        red, green, blue = (light(part) for part in bytes.fromhex(value[1:]))
        assert 1.05 / (0.2126 * red + 0.7152 * green + 0.0722 * blue + 0.05) >= 4.5, value


async def test_the_pictures_need_no_session_and_name_no_app(harness: Harness) -> None:
    response = await harness.client.get(PATH + "truck-teal-192.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "public, max-age=86400"
    for name in (
        "truck-teal-193.png",
        "truck-gold-192.png",
        "eye-teal-192.png",
        "..%2f..%2fapp-teal-192.png",
        "truck-teal-192.svg",
    ):
        assert (await harness.client.get(PATH + name)).status_code == 404, name


def test_a_shared_terminal_has_no_home_screen() -> None:
    assert not kiosk_route_allowed("GET", "apps/orders/manifest.webmanifest")
