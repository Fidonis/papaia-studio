"""The shell origin's security headers (console nginx and the Compose proxy).

The console image renders ``security-headers.conf.template`` with ``envsubst``
restricted to one variable (``apps/console/docker-entrypoint.sh``). These
tests render it the same way and check the result directive by directive, so
a weakened policy fails here and not only in the nightly smoke test.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from deploy_helpers import COMPOSE_DIR, DEPLOY_DIR

NGINX_DIR = DEPLOY_DIR.parent / "apps" / "console" / "nginx"
ENTRYPOINT = DEPLOY_DIR.parent / "apps" / "console" / "docker-entrypoint.sh"
USERCONTENT = "https://apps.example.com"
_PLACEHOLDER = re.compile(r"\$\{([A-Z0-9_]+)\}")
_ORDER = [
    "PAPAIA_STUDIO_USERCONTENT_URL",
    "PAPAIA_STUDIO_GATEWAY_UPSTREAM",
    "PAPAIA_STUDIO_RESOLVER",
]
_ADD_HEADER = re.compile(r'^\s*add_header\s+(\S+)\s+"([^"]*)"\s*(always)?\s*;\s*$')


def _render(path: Path) -> str:
    """``envsubst '${PAPAIA_STUDIO_USERCONTENT_URL}'``: only that variable is replaced."""
    text = path.read_text(encoding="utf-8")
    return text.replace("${PAPAIA_STUDIO_USERCONTENT_URL}", USERCONTENT)


def _headers() -> dict[str, tuple[str, bool]]:
    headers: dict[str, tuple[str, bool]] = {}
    for line in _render(NGINX_DIR / "security-headers.conf.template").splitlines():
        if line.strip().startswith("#") or not line.strip():
            continue
        match = _ADD_HEADER.match(line)
        assert match is not None, f"unexpected line: {line!r}"
        name = match.group(1).lower()
        assert name not in headers, f"duplicate header {name}"
        headers[name] = (match.group(2), match.group(3) == "always")
    return headers


def _csp_directives(policy: str) -> dict[str, list[str]]:
    directives: dict[str, list[str]] = {}
    for part in policy.split(";"):
        tokens = part.split()
        if tokens:
            assert tokens[0] not in directives, f"duplicate directive {tokens[0]}"
            directives[tokens[0]] = tokens[1:]
    return directives


def test_templates_use_only_the_validated_variables() -> None:
    """Anything else would stay unrendered (envsubst gets an explicit list per file)."""
    script = ENTRYPOINT.read_text(encoding="utf-8")
    allowed = {
        "security-headers.conf.template": {"PAPAIA_STUDIO_USERCONTENT_URL"},
        "console.conf.template": {
            "PAPAIA_STUDIO_USERCONTENT_URL",
            "PAPAIA_STUDIO_GATEWAY_UPSTREAM",
            "PAPAIA_STUDIO_RESOLVER",
        },
    }
    for name, names in allowed.items():
        text = (NGINX_DIR / name).read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        assert set(_PLACEHOLDER.findall(code)) <= names, name
        listed = " ".join(f"${{{n}}}" for n in sorted(names, key=_ORDER.index))
        assert f"envsubst '{listed}'" in script, name
    # Both upstream names are checked before they reach a template.
    assert "must be service:port" in script


def test_every_header_is_sent_on_every_status() -> None:
    headers = _headers()
    assert headers
    assert all(always for _, always in headers.values()), headers


def test_shell_csp_is_strict() -> None:
    policy, _ = _headers()["content-security-policy"]
    directives = _csp_directives(policy)
    assert directives["default-src"] == ["'none'"]
    assert directives["script-src"] == ["'self'"]
    # The per-response nonce for CodeMirror's style element, never 'unsafe-inline'.
    assert directives["style-src"] == ["'self'", "'nonce-$request_id'"]
    assert directives["connect-src"] == ["'self'"]
    # Frames: only the user-content origin, and nothing may frame the shell.
    assert directives["frame-src"] == [USERCONTENT]
    assert directives["child-src"] == [USERCONTENT]
    assert directives["frame-ancestors"] == ["'none'"]
    for directive in ("object-src", "base-uri"):
        assert directives[directive] == ["'none'"], directive
    # Only the shell's own service worker (C2); never blob: or another origin.
    assert directives["worker-src"] == ["'self'"]
    assert directives["form-action"] == ["'self'"]
    for directive, sources in directives.items():
        for weak in ("'unsafe-inline'", "'unsafe-eval'", "'wasm-unsafe-eval'", "*", "blob:"):
            assert weak not in sources, (directive, weak)
        if directive != "img-src":
            assert "data:" not in sources, directive


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("x-frame-options", "DENY"),
        ("x-content-type-options", "nosniff"),
        ("referrer-policy", "no-referrer"),
        ("cross-origin-opener-policy", "same-origin"),
        ("cross-origin-resource-policy", "same-origin"),
    ],
)
def test_isolation_headers(name: str, value: str) -> None:
    assert _headers()[name][0] == value


def test_permissions_policy_denies_device_access() -> None:
    policy, _ = _headers()["permissions-policy"]
    features = dict(item.strip().split("=", 1) for item in policy.split(","))
    for feature in ("geolocation", "usb", "payment", "display-capture"):
        assert features.get(feature) == "()", feature
    # The photo dialog (S6) and the recording dialog (ADR-0090) of the shell
    # itself; no frame, no other origin.
    assert features.get("camera") == "(self)"
    assert features.get("microphone") == "(self)"


def test_the_app_frame_never_gets_camera_or_microphone() -> None:
    """The shell may use both, the app iframe neither (S6, ADR-0042, ADR-0090).

    Full screen and the wake lock of the display view stay with the shell too
    (ADR-0089).
    """
    frame_ts = NGINX_DIR.parent / "src" / "features" / "runner" / "frame.ts"
    frame = frame_ts.read_text(encoding="utf-8")
    allow = re.search(r"export const APP_ALLOW = \[(.*?)\]", frame, flags=re.DOTALL)
    assert allow is not None
    for feature in ("camera", "microphone", "fullscreen", "screen-wake-lock"):
        assert f'"{feature}"' in allow.group(1), feature
    assert ".map((feature) => `${feature} 'none'`)" in frame
    sandbox = re.search(r'export const APP_SANDBOX = "([^"]+)"', frame)
    assert sandbox is not None
    assert "allow-same-origin" not in sandbox.group(1)


def _locations() -> dict[str, str]:
    text = (NGINX_DIR / "console.conf.template").read_text(encoding="utf-8")
    blocks = re.findall(r"location\s+([^{]+)\{(.*?)\n\s*\}", text, flags=re.DOTALL)
    return {selector.strip(): body for selector, body in blocks}


def test_every_static_location_includes_the_headers() -> None:
    """nginx does not inherit ``add_header`` into a block that sets its own."""
    blocks = _locations()
    assert len(blocks) >= 5
    for selector, body in blocks.items():
        if selector in {"= /healthz", "/"}:
            continue
        assert "include /tmp/papaia-studio/security-headers.conf;" in body, selector
    # The gateway sets the headers of its own answers, the documents' policy above all.
    assert "add_header" not in blocks["/"]
    assert "security-headers.conf" not in blocks["/"]


def test_compose_proxy_fallback_keeps_frames_on_the_usercontent_origin() -> None:
    """Caddy's default CSP (only when the console sends none) names the same frame origin."""
    caddyfile = (COMPOSE_DIR / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    match = re.search(r'\?Content-Security-Policy "([^"]+)"', caddyfile)
    assert match is not None
    directives = _csp_directives(match.group(1))
    assert directives["frame-src"] == ["{$PAPAIA_STUDIO_USERCONTENT_URL}"]
    assert directives["child-src"] == ["{$PAPAIA_STUDIO_USERCONTENT_URL}"]
    assert directives["frame-ancestors"] == ["'none'"]
    assert directives["object-src"] == ["'none'"]
    assert "'unsafe-inline'" not in directives["script-src"]
    assert 'X-Frame-Options "DENY"' in caddyfile


def test_documents_go_to_the_gateway_and_assets_stay_static() -> None:
    """ADR-0084: the gateway renders every console document in the kit frame."""
    blocks = _locations()
    root = blocks["/"]
    assert "proxy_pass $papaia_studio_gateway;" in root
    assert "include /etc/papaia-studio/proxy-headers.conf;" in root
    text = (NGINX_DIR / "console.conf.template").read_text(encoding="utf-8")
    code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    # No single-page fallback and no entry document of its own.
    assert not re.search(r"try_files[^;]*/index\.html", code)
    assert "index.html" not in code
    assert "sub_filter" not in code
    assert "set $papaia_studio_gateway http://${PAPAIA_STUDIO_GATEWAY_UPSTREAM};" in code
    # The content-hashed build output and the static files stay with nginx.
    assert "try_files $uri =404;" in blocks["/assets/"]
    assert "immutable" in blocks["/assets/"]
    for kept in (
        "= /healthz",
        "= /config.json",
        "= /sw.js",
        "= /manifest.webmanifest",
        "= /favicon.svg",
    ):
        assert kept in blocks, kept
    # Kit files, the specimen and the theme script are the gateway's now.
    for gone in ("/_kit/", "= /_kit/specimen", "= /theme-init.js"):
        assert gone not in blocks, gone


def test_only_the_frame_forms_may_post_outside_the_routes() -> None:
    """ADR-0084: the frame's four forms, each by its exact path; the gateway checks them."""
    conf = (NGINX_DIR / "nginx.conf").read_text(encoding="utf-8")
    refuse = conf[conf.index('map "$request_method $uri" $papaia_studio_refuse {') :]
    refuse = refuse[: refuse.index("}")]
    allowed = re.findall(r'"(POST [^"]+)" 0;', refuse)
    assert allowed == [
        "POST /auth/logout",
        "POST /_kit/sidebar",
        "POST /_kit/appearance",
        "POST /_kit/language",
    ]
    assert "default 1;" in refuse
    # No pattern opens the kit's paths as a whole.
    assert not re.search(r'"~[^"]*_kit', refuse)


def test_the_console_image_ships_no_entry_document() -> None:
    dockerfile = (NGINX_DIR.parent / "Dockerfile").read_text(encoding="utf-8")
    copies = [line for line in dockerfile.splitlines() if line.startswith("COPY --from=build")]
    assert copies
    assert not [line for line in copies if "index.html" in line or "/_kit" in line]
    gateway = (DEPLOY_DIR.parent / "services" / "gateway" / "Dockerfile").read_text(
        encoding="utf-8"
    )
    # The gateway image carries the manifest of the console build of the same commit.
    assert "RUN npm run build --workspace @papaia-studio/console" in gateway
    assert (
        "COPY --from=console /src/apps/console/dist/.vite/manifest.json "
        "/usr/share/papaia-studio/console-manifest.json"
    ) in gateway
    # ... and its route table: title and breadcrumb of every page (UXB-P11).
    assert (
        "COPY --from=console /src/apps/console/dist/routes.json "
        "/usr/share/papaia-studio/console-routes.json"
    ) in gateway
    assert not [line for line in copies if "routes.json" in line]
