"""Both reverse proxies route the 0.2 browser and IdP paths to the right service (S9, M6).

Kiosk enrolment (`POST /gw/v1/kiosk/enrol`), kiosk sign-in and the IdP's
back-channel logout (`POST /gw/v1/auth/backchannel-logout`) are gateway routes
under `/gw/`; the kiosk enrolment page (`/kiosk/enrol`) is a console route. A
proxy that special-cased one of them to another upstream, or answered it
itself, would break the flow silently, so the routing is pinned here.
"""

from __future__ import annotations

import re

from deploy_helpers import COMPOSE_DIR, DEPLOY_DIR

CADDYFILE = COMPOSE_DIR / "caddy" / "Caddyfile"
# The add-on's studio host: the console's nginx passes these paths on.
NGINX = DEPLOY_DIR.parent / "apps" / "console" / "nginx" / "routes.conf.template"


def _caddy_handles() -> list[str]:
    return re.findall(
        r"^\s*handle\s+(\S+)\s*\{", CADDYFILE.read_text(encoding="utf-8"), re.MULTILINE
    )


def test_caddy_sends_gateway_routes_to_the_gateway() -> None:
    text = CADDYFILE.read_text(encoding="utf-8")
    block = text[text.index("handle /gw/* {") :]
    block = block[: block.index("\n\t}")]
    assert "reverse_proxy gateway:8080" in block
    for handle in _caddy_handles():
        assert not handle.startswith(("/gw/v1/kiosk", "/gw/v1/auth", "/kiosk")), handle


def test_caddy_serves_the_kiosk_page_from_the_console() -> None:
    text = CADDYFILE.read_text(encoding="utf-8")
    assert re.search(r"handle \{\s*reverse_proxy console:8080", text)


def test_nginx_routes_match() -> None:
    text = NGINX.read_text(encoding="utf-8")
    locations = re.findall(r"location\s+(=\s+)?(\S+)\s*\{", text)
    paths = [path for _, path in locations]
    assert "/gw/" in paths
    assert not [p for p in paths if p.startswith(("/gw/v1/kiosk", "/gw/v1/auth", "/kiosk"))]


def test_scim_goes_through_the_gateway() -> None:
    """The control plane is on an internal network; SCIM reaches it via the gateway (M6)."""
    caddy = CADDYFILE.read_text(encoding="utf-8")
    block = caddy[caddy.index("handle /scim/v2/* {") :]
    block = block[: block.index("\n\t}")]
    assert "reverse_proxy gateway:8080" in block
    assert "header_up -X-Papaia-Studio-Principal" in block
    nginx = NGINX.read_text(encoding="utf-8")
    location = nginx[nginx.index("location /scim/v2/ {") :]
    block = location[: location.index("\n    }")]
    assert block.count("proxy_pass $papaia_studio_gateway;") == 1
    console = (NGINX.parent / "console.conf.template").read_text(encoding="utf-8")
    assert "set $papaia_studio_gateway http://${PAPAIA_STUDIO_GATEWAY_UPSTREAM};" in console
    assert "include /etc/papaia-studio/proxy-headers.conf;" in block


def test_the_shell_fallback_policy_names_only_the_shell_for_its_dialogs() -> None:
    """Photo and recording dialogs run in the shell only (ADR-0042, ADR-0090)."""
    text = CADDYFILE.read_text(encoding="utf-8")
    (policy,) = re.findall(r'\?Permissions-Policy "([^"]+)"', text)
    features = dict(item.strip().split("=", 1) for item in policy.split(","))
    assert features.pop("camera") == "(self)"
    assert features.pop("microphone") == "(self)"
    assert set(features.values()) == {"()"}
