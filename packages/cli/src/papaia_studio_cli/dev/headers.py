"""Security headers of the local development runner.

The app origin of ``papaia-studio dev`` sends the same headers as the production
app-host (spec section 3): if an app works here, it does not depend on
anything production forbids, such as network access, storage, inline
scripts or powerful browser features. The CSP directives and the denied
feature list mirror ``papaia_studio_app_host`` (a test compares them when that
package is installed); ``frame-ancestors`` names the local shell origin.

The app documents also get the platform prelude
(:mod:`papaia_studio_core.checks.runtime`) as their first script, exactly like
the app-host serves them, so blocked APIs fail locally the same way.

The shell page gets its own strict policy: it may load only its own scripts,
open the event stream for hot reload and frame the app origin.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "APP_CSP_TEMPLATE",
    "DENIED_FEATURES",
    "PERMISSIONS_POLICY",
    "SANDBOX_TOKENS",
    "app_headers",
    "document_headers",
    "shell_headers",
]

#: Spec section 3 (ADR-0025) without ``frame-ancestors``.
APP_CSP_TEMPLATE: Final = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; "
    "connect-src 'none'; form-action 'none'; frame-src 'none'; child-src 'none'; "
    "worker-src 'none'; object-src 'none'; manifest-src 'none'; base-uri 'none'; "
    "require-trusted-types-for 'script'; trusted-types 'none'"
)

#: Exactly the production sandbox: no ``allow-same-origin``, so the app runs in
#: an opaque origin without cookies, storage or service workers, and no
#: ``allow-popups`` (ADR-0010): external links go through the SDK.
SANDBOX_TOKENS: Final = ("allow-scripts", "allow-forms", "allow-modals")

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


def app_headers(shell_origin: str) -> dict[str, str]:
    """Headers for every response of the app origin, errors included.

    The sandboxed frame has an opaque origin (no ``allow-same-origin``), so the
    browser loads ``<script type="module">`` files in CORS mode with origin
    ``null``. A wildcard ``Access-Control-Allow-Origin`` lets those loads succeed
    without granting anything: the bundle is static, requests carry no
    credentials, and ``connect-src 'none'`` still forbids network calls.
    """
    return {
        "access-control-allow-origin": "*",
        "content-security-policy": f"{APP_CSP_TEMPLATE}; frame-ancestors {shell_origin}",
        "permissions-policy": PERMISSIONS_POLICY,
        "cross-origin-resource-policy": "cross-origin",
        "cross-origin-embedder-policy": "require-corp",
        "cross-origin-opener-policy": "same-origin",
        "x-content-type-options": "nosniff",
        "x-dns-prefetch-control": "off",
        "x-permitted-cross-domain-policies": "none",
        "referrer-policy": "no-referrer",
        "cache-control": "no-store",
    }


def document_headers(shell_origin: str) -> dict[str, str]:
    """Headers for HTML documents: the app headers plus the CSP ``sandbox``.

    Mirrors the app-host, which adds the iframe's sandbox flags to the CSP of
    every document so that a document opened any other way still runs in an
    opaque origin without popups.
    """
    headers = app_headers(shell_origin)
    sandbox = " ".join(SANDBOX_TOKENS)
    headers["content-security-policy"] += f"; sandbox {sandbox}"
    return headers


def shell_headers(app_origin: str) -> dict[str, str]:
    """Headers for every response of the local shell."""
    csp = (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        f"connect-src 'self'; frame-src {app_origin}; child-src {app_origin}; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'"
    )
    return {
        "content-security-policy": csp,
        "permissions-policy": PERMISSIONS_POLICY,
        "x-content-type-options": "nosniff",
        "referrer-policy": "no-referrer",
        "cache-control": "no-store",
        "cross-origin-opener-policy": "same-origin",
    }
