"""Response header sets (spec section 3).

Every response, including errors, carries the security headers: a 404 page
is still a document that a browser could render inside the shell's iframe.
The values are fixed strings computed at start-up.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "CACHE_IMMUTABLE",
    "CACHE_NO_STORE",
    "CACHE_REVALIDATE",
    "CLEAR_SITE_DATA",
    "DENIED_FEATURES",
    "ERROR_CSP",
    "PERMISSIONS_POLICY",
    "security_headers",
]

# Powerful features an app could otherwise request from the user, and
# features that send data to third parties on their own (attribution and
# ad-auction reporting, deferred fetches, private state tokens). Each is
# disabled for the document and every nested frame. Engines ignore names
# they do not know, so the list may name features only some engines have.
DENIED_FEATURES: Final = (
    "accelerometer",
    "ambient-light-sensor",
    "attribution-reporting",
    "autoplay",
    "bluetooth",
    "browsing-topics",
    "camera",
    "captured-surface-control",
    "clipboard-read",
    "clipboard-write",
    "compute-pressure",
    "deferred-fetch",
    "deferred-fetch-minimal",
    "digital-credentials-get",
    "direct-sockets",
    "display-capture",
    "encrypted-media",
    "fullscreen",
    "gamepad",
    "geolocation",
    "gyroscope",
    "hid",
    "identity-credentials-get",
    "idle-detection",
    "join-ad-interest-group",
    "keyboard-map",
    "local-fonts",
    "magnetometer",
    "microphone",
    "midi",
    "otp-credentials",
    "payment",
    "picture-in-picture",
    "private-state-token-issuance",
    "private-state-token-redemption",
    "publickey-credentials-create",
    "publickey-credentials-get",
    "run-ad-auction",
    "screen-wake-lock",
    "serial",
    "shared-storage",
    "shared-storage-select-url",
    "speaker-selection",
    "storage-access",
    "usb",
    "web-share",
    "window-management",
    "xr-spatial-tracking",
)

PERMISSIONS_POLICY: Final = ", ".join(f"{feature}=()" for feature in DENIED_FEATURES)

#: Immutable static assets: the URL contains the release digest, so the bytes
#: behind a URL never change. ``private`` keeps internal app code out of
#: shared caches.
CACHE_IMMUTABLE: Final = "private, max-age=31536000, immutable"

#: HTML entry documents are revalidated on every load (cheap 304 via ETag) so
#: that a killed release stops loading even when the browser has it cached.
CACHE_REVALIDATE: Final = "private, no-cache"

CACHE_NO_STORE: Final = "no-store"

#: Sent with responses for killed releases: drops cached bundle files (and any
#: storage, should a misconfigured sandbox have allowed it) for the
#: user-content origin.
CLEAR_SITE_DATA: Final = '"cache", "storage"'

#: CSP for error and probe responses: nothing may load or run.
ERROR_CSP: Final = "default-src 'none'; base-uri 'none'; form-action 'none'; sandbox"


def security_headers(
    csp: str, frame_ancestors: str | None = None, *, bundle: bool = False
) -> list[tuple[str, str]]:
    """Headers sent on every response.

    ``frame_ancestors`` is appended to ``csp`` for error responses so that an
    error page can still be shown inside the shell frame but nowhere else.

    The isolation headers apply to every response:

    - ``Cross-Origin-Embedder-Policy: require-corp`` keeps a document from
      embedding anything that has not opted in (all app-host files carry
      ``Cross-Origin-Resource-Policy``), and ``Cross-Origin-Opener-Policy``
      severs any opener relation should a document ever be opened top-level;
    - together, COOP and COEP make app documents cross-origin isolated, which
      also keys their process and memory sharing to their own origin;
    - ``X-DNS-Prefetch-Control: off`` stops engines that honour it from
      resolving host names found in links (a DNS lookup is itself a way out).

    ``bundle`` adds ``Access-Control-Allow-Origin: *`` (ADR-0014): sandboxed
    documents have an opaque origin and load ES modules in CORS mode. Bundle
    files are static, carry no credentials and are public by URL anyway.
    """
    policy = f"{csp}; frame-ancestors {frame_ancestors}" if frame_ancestors else csp
    headers = [
        ("content-security-policy", policy),
        ("permissions-policy", PERMISSIONS_POLICY),
        ("cross-origin-resource-policy", "cross-origin"),
        ("cross-origin-embedder-policy", "require-corp"),
        ("cross-origin-opener-policy", "same-origin"),
        ("x-content-type-options", "nosniff"),
        ("x-dns-prefetch-control", "off"),
        ("x-permitted-cross-domain-policies", "none"),
        ("referrer-policy", "no-referrer"),
    ]
    if bundle:
        headers.append(("access-control-allow-origin", "*"))
    return headers
