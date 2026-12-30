"""Kiosk and shift-terminal sessions (S9, ADR-0042).

Shared terminals in production and warehouses must never let the next
person work under the previous person's name. A terminal is registered in
the control plane and enrolled once with a short-lived code; afterwards its
browser carries ``__Host-ty_device`` (``<device id>.<secret>``, HttpOnly,
Secure, SameSite=Strict, 400 days). The control plane stores only a hash of
the secret and verifies it on every sign-in.

On a browser with a valid device cookie:

* every sign-in is interactive (``prompt=login``, ``max_age=0``), optionally
  with ``acr_values`` from ``PAPAIA_STUDIO_KIOSK_ACR_VALUES`` so the IdP asks
  for a badge, NFC card or smart card; the platform never reads badge data;
* the session is a kiosk session with the device's idle time (enforced on the
  server, 30 s to 10 min) and maximum duration; when it ends idle the IdP
  session is ended as well, so the next person cannot continue silently;
* control-plane routes are limited to ``me``, the catalog (only the device's
  apps), launching those apps and reading the tenant branding (name, colour
  and logo; never the administration view of it, ADR-0059); apps cannot export unless the device
  allows it and cannot send anything outside (``kiosk_not_allowed``).

A revoked device ends every session on it through the revocation feed.
"""

from __future__ import annotations

import re
from typing import Any

from papaia_studio_gateway.controlplane import KioskDevice
from papaia_studio_gateway.sessions import KioskInfo

__all__ = [
    "DEVICE_COOKIE",
    "KioskRouteRefusedError",
    "DEVICE_COOKIE_MAX_AGE",
    "ENROL_CODE_PATTERN",
    "device_cookie_value",
    "filter_catalog",
    "kiosk_info",
    "kiosk_gateway_route_allowed",
    "kiosk_route_allowed",
    "parse_device_cookie",
]

DEVICE_COOKIE = "__Host-ty_device"
DEVICE_COOKIE_MAX_AGE = 400 * 24 * 3600
ENROL_CODE_PATTERN = re.compile(r"^[A-Z0-9]{4}-?[A-Z0-9]{4}$")
_DEVICE_ID = re.compile(r"^[0-9a-fA-F-]{36}$")
_SECRET = re.compile(r"^[A-Za-z0-9_-]{32,256}$")
_LAUNCH = re.compile(r"^apps/[^/]{1,200}/launch$")
#: The effective branding and the logo, read-only: the terminal looks like the console.
_BRANDING = frozenset({"branding", "branding/logo"})


def device_cookie_value(device_id: str, secret: str) -> str:
    """Cookie value for an enrolled device."""
    return f"{device_id}.{secret}"


def parse_device_cookie(value: str | None) -> tuple[str, str] | None:
    """``(device_id, secret)`` of a well-formed device cookie, else ``None``."""
    if not value or len(value) > 300:  # noqa: PLR2004
        return None
    device_id, _, secret = value.partition(".")
    if not _DEVICE_ID.fullmatch(device_id) or not _SECRET.fullmatch(secret):
        return None
    return device_id, secret


def kiosk_info(device: KioskDevice) -> KioskInfo:
    """The session-side copy of a verified device's configuration."""
    return KioskInfo(
        device_id=device.device_id,
        device_name=device.name,
        idle_seconds=device.idle_seconds,
        max_session_minutes=device.max_session_minutes,
        allow_export=device.allow_export,
        allowed_app_ids=frozenset(device.allowed_app_ids),
    )


def kiosk_route_allowed(method: str, relative: str) -> bool:
    """Control-plane routes a kiosk session may use (``relative`` below ``/api/v1/``)."""
    path = relative.strip("/")
    if path == "me":
        return method in {"GET", "HEAD"}
    if path == "apps/catalog":
        return method in {"GET", "HEAD"}
    if path in _BRANDING:
        return method in {"GET", "HEAD"}
    return bool(_LAUNCH.fullmatch(path)) and method in {"GET", "HEAD"}


#: The gateway's own routes a kiosk session reaches (below ``/gw/v1/``), deny by default:
#: running the device's apps (calls, frames, attachments, files, speech, the export download),
#: the session and sign-in, the halt question, security events and the device itself.
#: Everything else (OAuth device approval, builder, administration, assistant drafts,
#: hand-overs, personal tasks, Flow) is for a person's own device, never a shared terminal.
_KIOSK_GATEWAY = re.compile(
    r"^/gw/v1/(?:rpc|frames|session|halt|security-events|speech|attachments(?:/[^/]+)?|files(?:/[^/]+)?"
    r"|exports/[^/]+|auth/[a-z-]+|kiosk/[a-z]+|home-screen-[a-z/.{}0-9-]+)$"
)


class KioskRouteRefusedError(Exception):
    """A kiosk session asked for a gateway route outside :data:`_KIOSK_GATEWAY` (answered 403)."""


def kiosk_gateway_route_allowed(path: str) -> bool:
    """Whether a kiosk session may use ``path``; paths outside ``/gw/v1/`` have their own rule."""
    if not path.startswith("/gw/v1/"):
        return True
    return bool(_KIOSK_GATEWAY.fullmatch(path))


def filter_catalog(document: Any, allowed: frozenset[str]) -> Any:
    """Keep only the device's apps in a catalog page (``items[].id``)."""
    if not allowed or not isinstance(document, dict) or not isinstance(document.get("items"), list):
        return document
    items = [i for i in document["items"] if isinstance(i, dict) and str(i.get("id")) in allowed]
    result = {**document, "items": items}
    if "total" in result:
        result["total"] = len(items)
    return result
