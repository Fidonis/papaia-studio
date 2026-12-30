"""Where Studio apps run: app origin, operating mode and site separation (S-08, E-20).

Generated app code runs only in the browser, in a sandboxed frame on the app
origin. Two operating modes exist (E-20, Ä-58):

- **two origins** (recommended): the app host is on a second registrable
  domain, a different site from the console;
- **single domain** (allowed): without a second domain the app host lives
  below the console's base domain (``apps.<base domain>``), the same site as
  the platform. The app host then drops cookies, and the gateway refuses
  writes from app origins (security §4.1).

:func:`derive_app_origin` gives the origin the platform core assigns to the
add-on's host key ``apps``. It mirrors ``apps/console/usercontent-origin.sh``,
which the console runs at start-up (the console image has no Python); a deploy
test keeps both in step.

:func:`site_relation` decides site separation without the public suffix list
and therefore answers only what holds for every list: hosts that share no more
than their last label are separate sites; names below ``localhost`` (on no
list, so the default rule applies) are compared by their last two labels.
Everything else is :attr:`SiteRelation.UNKNOWN`.
"""

from __future__ import annotations

import ipaddress
import re
from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit

__all__ = [
    "AppOriginError",
    "OriginMode",
    "SiteRelation",
    "derive_app_origin",
    "is_app_origin",
    "origin_mode",
    "site_relation",
]

#: A bare https origin with a lowercase host name and an optional port, as the
#: console script accepts it; plain http only for loopback development hosts.
_HTTPS_ORIGIN: Final = re.compile(r"^https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?$")
_HTTP_LOOPBACK: Final = re.compile(r"^http://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?$")
_DOMAIN: Final = re.compile(r"^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]([a-z0-9-]*[a-z0-9])?$")
_LOCAL_BASE: Final = "papaia.localhost"
_LOCAL_APPS: Final = "papaia-apps.localhost"
_LOCAL_TLD: Final = "localhost"
_MAX_ORIGIN: Final = 300
_MAX_DOMAIN: Final = 253


class AppOriginError(ValueError):
    """The app origin cannot be derived or would share a platform host."""


class OriginMode(StrEnum):
    """Operating mode of the app host (E-20)."""

    TWO_ORIGINS = "two-origins"
    SINGLE_DOMAIN = "single-domain"


class SiteRelation(StrEnum):
    """Whether two hosts are the same site, as far as it can be proven."""

    SAME = "same"
    SEPARATE = "separate"
    UNKNOWN = "unknown"


def _is_origin(value: str) -> bool:
    return bool(_HTTPS_ORIGIN.match(value) or _HTTP_LOOPBACK.match(value))


def _normalise(origin: str) -> str:
    """Drop the default port of the scheme: ``https://a.b:443`` -> ``https://a.b``."""
    if origin.startswith("https://") and origin.endswith(":443"):
        return origin.removesuffix(":443")
    if origin.startswith("http://") and origin.endswith(":80"):
        return origin.removesuffix(":80")
    return origin


def _host(origin: str) -> str:
    rest = origin.split("://", 1)[1]
    if rest.startswith("["):
        return rest.split("]", 1)[0] + "]"
    return rest.split(":", 1)[0]


def _port(origin: str) -> str:
    """``:<port>`` of the origin or an empty string."""
    rest = origin.split("://", 1)[1]
    if rest.startswith("["):
        return rest.split("]", 1)[1]
    return ":" + rest.split(":", 1)[1] if ":" in rest else ""


def _parent(host: str) -> str:
    """The host without its first label (``studio.example.com`` -> ``example.com``)."""
    return host.split(".", 1)[1] if "." in host else host


def _core_origin(public: str, core_app_domain: str) -> str | None:
    """The origin the core gives host key ``apps``, where Studio can tell."""
    https = public.startswith("https://")
    host = _host(public) if https else ""
    port = _port(public) if https else ""
    if core_app_domain:
        if not https:
            raise AppOriginError("the app origin needs the https studio URL of the core")
        return f"https://{core_app_domain}{port}"
    if host == _LOCAL_BASE:
        return f"https://{_LOCAL_APPS}{port}"
    if host.endswith("." + _LOCAL_BASE):
        label = _parent(host).removesuffix(_LOCAL_BASE)
        return f"https://{label}{_LOCAL_APPS}{port}"
    return None


def _checked_origin(value: str, what: str) -> str:
    if not value:
        return ""
    if len(value) > _MAX_ORIGIN or not _is_origin(value):
        raise AppOriginError(f"{what} must be a bare https origin")
    return _normalise(value)


def _fallback_origin(public: str) -> str:
    """Server single domain: ``https://apps.<base domain>`` below the studio host."""
    if not public:
        raise AppOriginError("the app origin needs the studio URL or an explicit app origin")
    if not public.startswith("https://"):
        raise AppOriginError("the app origin must be set for an http studio URL")
    base = _parent(_host(public))
    if base == _host(public) or "." not in base:
        raise AppOriginError("the studio URL names no base domain; set the app origin")
    return f"https://apps.{base}{_port(public)}"


def derive_app_origin(
    public_url: str, usercontent_url: str | None = None, core_app_domain: str | None = None
) -> str:
    """The app origin of an installation, or :class:`AppOriginError`.

    ``public_url`` is the studio URL, ``usercontent_url`` the optional Studio
    setting and ``core_app_domain`` the core's ``INGRESS_APP_DOMAIN``.
    """
    public = _checked_origin((public_url or "").removesuffix("/"), "the studio URL")
    usercontent = _checked_origin(usercontent_url or "", "the app origin")
    core_domain = (core_app_domain or "").lower()
    if core_domain and (len(core_domain) > _MAX_DOMAIN or not _DOMAIN.match(core_domain)):
        raise AppOriginError("the core's app domain must be a domain such as example-apps.com")

    core = _core_origin(public, core_domain)
    if core is not None and usercontent and usercontent != core:
        raise AppOriginError(f"the app origin must be the core's apps URL {core} or empty")
    result = core or usercontent or _fallback_origin(public)

    if result == public:
        raise AppOriginError("the app origin must differ from the studio URL")
    if public.startswith("https://"):
        base = _parent(_host(public))
        if base != _host(public) and _host(result) == base:
            raise AppOriginError(f"the app origin must not be the base domain {base}")
    return result


def _ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def site_relation(host_a: str, host_b: str) -> SiteRelation:
    """Whether ``host_a`` and ``host_b`` are the same site (scheme aside)."""
    a, b = host_a.lower().rstrip("."), host_b.lower().rstrip(".")
    if a == b:
        return SiteRelation.SAME
    if _ip(a) or _ip(b):
        # An address is its own site; a name never shares one with it.
        return SiteRelation.SEPARATE
    labels_a, labels_b = a.split("."), b.split(".")
    if labels_a[-1] == labels_b[-1] == _LOCAL_TLD:
        # Not on the public suffix list: the default rule "*" makes the last
        # two labels the registrable domain.
        return SiteRelation.SAME if labels_a[-2:] == labels_b[-2:] else SiteRelation.SEPARATE
    shared = 0
    for left, right in zip(reversed(labels_a), reversed(labels_b), strict=False):
        if left != right:
            break
        shared += 1
    if shared <= 1:
        # A registrable domain has at least two labels; sharing at most the
        # last one, the registrable domains differ under every suffix list.
        return SiteRelation.SEPARATE
    return SiteRelation.UNKNOWN


def origin_mode(public_url: str, app_origin: str) -> OriginMode:
    """Single domain when the app host lies below the studio host's base domain.

    A base of one label is a top-level domain (``localhost``, ``internal``): by
    the default rule of the public suffix list two names below it are separate
    sites (``studio.localhost`` and ``studio-apps.localhost``). Only an app host
    below the studio host itself shares the site then.
    """
    studio = (urlsplit(public_url).hostname or "").lower()
    app = (urlsplit(app_origin).hostname or "").lower()
    base = _parent(studio)
    site = base if "." in base else studio
    if base != studio and (app == site or app.endswith("." + site)):
        return OriginMode.SINGLE_DOMAIN
    return OriginMode.TWO_ORIGINS


def is_app_origin(origin: str, app_origin: str) -> bool:
    """True when ``origin`` (an ``Origin`` header) is the app host or a host below it.

    Per-app host names (``<app>.apps.<domain>``, S-08 Nr. 1) count as app
    hosts too; scheme and port must match.
    """
    candidate = origin.strip().lower()
    if not candidate or len(candidate) > _MAX_ORIGIN or not _is_origin(candidate):
        return False
    candidate, own = _normalise(candidate), _normalise(app_origin.lower())
    if candidate == own:
        return True
    scheme = own.split("://", 1)[0]
    host, port = _host(own), _port(own)
    return (
        candidate.startswith(scheme + "://")
        and _port(candidate) == port
        and _host(candidate).endswith("." + host)
    )
