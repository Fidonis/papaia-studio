"""What the phone suite needs from the real Python code, as one JSON document on stdout.

The console documents come from the gateway's renderer (the kit frame with this
console build), their policy too, the web app manifests from the control plane
and from the gateway's address (ADR-0115), which must say the same, and the
symbols from the gateway. So the browser meets the bytes a deployment
sends; only the session and the app's data are the suite's own (``server.ts``).
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from papaia_studio_control_plane.services.runner import home_screen, web_app_manifest
from papaia_studio_core.manifest import HomeScreenColor, HomeScreenIcon, load_manifest
from papaia_studio_gateway.console_frame import ConsoleFrame, Display
from papaia_studio_gateway.console_frame import load_manifest as load_assets
from papaia_studio_gateway.home_screen import ICON_SIZES, home_screen_icon
from papaia_studio_gateway.home_screen import web_app_manifest as manifest_of_address
from papaia_studio_gateway.routes_console import _DOCUMENT_HEADERS

DIST = Path(__file__).resolve().parents[3] / "apps" / "console" / "dist"
NONCE = "phone-suite"


def _app(app: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": app["slug"], "name": app["name"], "team": "dispatch"},
            "spec": {"home_screen": app["home_screen"]} if app.get("home_screen") else {},
        }
    )
    manifest = load_manifest(text)
    row: Any = SimpleNamespace(id=app["id"], slug=app["slug"], name=app["name"])
    look = home_screen(app["name"], manifest)
    written = web_app_manifest(row, manifest)
    addressed = manifest_of_address(
        app["id"],
        app["slug"],
        look["name"],
        HomeScreenIcon(look["icon"]),
        HomeScreenColor(look["color"]),
    )
    if addressed != written:
        raise SystemExit(f"the manifests of {app['slug']} differ: {addressed} != {written}")
    return {"look": look, "manifest": written}


def main() -> None:
    """Read the request from stdin, write the answer to stdout."""
    asked = json.load(sys.stdin)
    frame = ConsoleFrame(
        assets=load_assets(DIST / ".vite" / "manifest.json"),
        public_url=asked["origin"],
        app_origin=asked["app_origin"],
    )
    documents = {
        lang: frame.render(
            shown=Display(lang, lang, "system", "pinned"),
            person="Erika Beispiel",
            roles=[],
            csrf="phone-suite-token-of-no-session-at-all",
            path="/a/orders/",
            nonce=NONCE,
        )
        for lang in ("de", "en")
    }
    icons = {
        f"{icon.value}-{color.value}-{size}.png": base64.b64encode(
            home_screen_icon(icon, color, size)
        ).decode("ascii")
        for icon in HomeScreenIcon
        for color in HomeScreenColor
        for size in ICON_SIZES
    }
    json.dump(
        {
            "documents": documents,
            "headers": {**_DOCUMENT_HEADERS, "Content-Security-Policy": frame.policy(NONCE)},
            "icons": icons,
            "apps": {app["id"]: _app(app) for app in asked["apps"]},
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
