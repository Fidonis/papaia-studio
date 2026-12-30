"""Console documents in the kit frame (ADR-0084, STU-30, PLT-25, PLT-24)."""

from __future__ import annotations

import base64
import copy
import dataclasses
import hashlib
import json
import re
from collections.abc import AsyncIterator
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import httpx
import papaia_kit
import pytest
import respx
from gateway_testkit import (
    APP_ORIGIN,
    ISSUER,
    PUBLIC_URL,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
)
from papaia_kit.catalog import ServicesReader, parse_services
from papaia_kit.ui import normalize_shell
from test_auth import FakeIdp, _login

import papaia_studio_gateway.__main__ as entry
from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_gateway import __version__ as STUDIO_VERSION  # noqa: N812 - a constant
from papaia_studio_gateway import doctor
from papaia_studio_gateway.bootstrap import console_frame
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.console_frame import (
    ConsoleAssets,
    ConsoleFrame,
    ManifestError,
    display,
    is_document_path,
    load_manifest,
    parse_manifest,
    return_path,
    wants_html,
    way_back,
)
from papaia_studio_gateway.sessions import KioskInfo
from papaia_studio_gateway.web import CSRF_COOKIE

KIT = Path(papaia_kit.__file__).parent / "_data" / "contract"
INPUTS = KIT / "shell" / "inputs"
EXPECTED = KIT / "shell" / "expected"
FROM_VECTORS = json.loads((KIT / "vectors" / "from.json").read_text(encoding="utf-8"))
KIT_VERSION = papaia_kit.__version__
HTML = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
#: An app the fake control plane shows to every person.
APP_ID = "0b7c3a52-5f0e-4d43-9a43-3c1d6f3b9a10"

MANIFEST: dict[str, Any] = {
    "index.html": {
        "file": "assets/index-Bx1.js",
        "name": "index",
        "src": "index.html",
        "isEntry": True,
        "imports": ["_vendor-C9z.js"],
        "dynamicImports": ["src/features/builder/CodeEditor.tsx"],
        "css": ["assets/index-D2k.css"],
    },
    "_vendor-C9z.js": {"file": "assets/vendor-C9z.js", "css": ["assets/vendor-E7q.css"]},
    "src/features/builder/CodeEditor.tsx": {
        "file": "assets/CodeEditor-F1a.js",
        "isDynamicEntry": True,
        "css": ["assets/CodeEditor-G2b.css"],
    },
}


def _reference_catalog() -> dict[str, Any]:
    doc = json.loads((INPUTS / "rs-anna-de-light.json").read_text(encoding="utf-8"))
    return copy.deepcopy(doc["catalog"])


def _frame(**overrides: Any) -> ConsoleFrame:
    values: dict[str, Any] = {
        "assets": parse_manifest(json.dumps(MANIFEST).encode()),
        "public_url": PUBLIC_URL,
        "app_origin": APP_ORIGIN,
        "issuer_origin": "https://idp.example.com",
        "installation": "Musterfirma Studio",
    }
    values.update(overrides)
    return ConsoleFrame(**values)


@pytest.fixture
async def console(control_plane: FakeControlPlane) -> AsyncIterator[Harness]:
    h = build_harness(control_plane, console=_frame())
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _catalog_file(tmp_path: Path, doc: dict[str, Any]) -> Path:
    folder = tmp_path / "platform"
    folder.mkdir()
    path = folder / "services.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


# --- manifest -------------------------------------------------------------------------------


def test_manifest_names_the_entry_and_the_stylesheets_of_static_imports() -> None:
    assets = parse_manifest(json.dumps(MANIFEST).encode())
    assert assets == ConsoleAssets(
        "/assets/index-Bx1.js", ("/assets/index-D2k.css", "/assets/vendor-E7q.css")
    )


@pytest.mark.parametrize(
    "manifest",
    [
        b"not json",
        b"[]",
        json.dumps({"main.tsx": MANIFEST["index.html"]}).encode(),
        json.dumps({"index.html": {**MANIFEST["index.html"], "isEntry": False}}).encode(),
        json.dumps({"index.html": {"file": "../etc/passwd.js", "isEntry": True}}).encode(),
        json.dumps({"index.html": {"file": "https://cdn.example/x.js", "isEntry": True}}).encode(),
        json.dumps({"index.html": {"file": "assets/x.css", "isEntry": True}}).encode(),
        json.dumps(
            {"index.html": {"file": "assets/x.js", "isEntry": True, "css": ["/abs.css"]}}
        ).encode(),
        json.dumps(
            {"index.html": {"file": "assets/x.js", "isEntry": True, "imports": ["_gone.js"]}}
        ).encode(),
    ],
)
def test_a_manifest_that_does_not_describe_a_console_build_is_refused(manifest: bytes) -> None:
    with pytest.raises(ManifestError):
        parse_manifest(manifest)


#: A fixed 32-byte test key, built rather than written out.
TEST_KEY = base64.b64encode(bytes(range(32))).decode()


def _settings_env(manifest: Path, **extra: str) -> dict[str, str]:
    return {
        "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC_URL,
        "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
        "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": TEST_KEY,
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp.test",
        "PAPAIA_STUDIO_PSEUDONYM_KEY": TEST_KEY,
        "PAPAIA_STUDIO_CONSOLE_MANIFEST": str(manifest),
        "PAPAIA_STUDIO_CONSOLE_ROUTES": str(
            Path(__file__).parent / "fixtures" / "console-routes.json"
        ),
        **extra,
    }


def test_without_manifest_the_gateway_does_not_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "console-manifest.json"
    with pytest.raises(ManifestError):
        load_manifest(missing)
    with pytest.raises(ConfigError, match="start refused: console manifest"):
        console_frame(load_settings(_settings_env(missing)))
    for name, value in _settings_env(missing).items():
        monkeypatch.setenv(name, value)
    assert entry.main() == 2  # noqa: PLR2004
    assert "PAPAIA_STUDIO_CONSOLE_MANIFEST" in capsys.readouterr().err


def test_bootstrap_reads_manifest_catalog_and_installation_name(tmp_path: Path) -> None:
    manifest = tmp_path / "console-manifest.json"
    manifest.write_text(json.dumps(MANIFEST), encoding="utf-8")
    catalog = _catalog_file(tmp_path, _reference_catalog())
    frame = console_frame(
        load_settings(
            _settings_env(
                manifest,
                PAPAIA_STUDIO_PLATFORM_CATALOG=str(catalog),
                PAPAIA_STUDIO_INSTALLATION_NAME="Werk Nord",
            )
        )
    )
    assert frame.assets.script == "/assets/index-Bx1.js"
    assert frame.installation == "Werk Nord"
    assert frame.current_catalog() is not None
    assert frame.issuer_origin == "https://idp.example.com"
    standalone = console_frame(load_settings(_settings_env(manifest)))
    assert standalone.catalog is None and standalone.installation == "papaia Studio"


# --- reference output -----------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(p.stem for p in INPUTS.glob("*.json")))
def test_the_frame_equals_the_kit_reference_after_normalisation(name: str) -> None:
    """Every reference input renders through the gateway's path like the kit's expected file."""
    doc = json.loads((INPUTS / f"{name}.json").read_text(encoding="utf-8"))
    frame = _frame()
    html = frame.render_input(doc, frame.content("nonce-1"))
    expected = (EXPECTED / f"{name}.html").read_text(encoding="utf-8")
    assert normalize_shell(html) == normalize_shell(expected)


def test_a_console_document_is_the_rendering_of_its_shell_input() -> None:
    frame = _frame()
    shown = display("pk_ui=dark.en.e1", None, "collapsed")
    html = frame.render(
        shown=shown,
        person="Anna",
        roles=["studio-member"],
        csrf="csrf-reference-input-0001",
        path="/",
        nonce="n",
    )
    doc = frame.shell_input(
        shown=shown,
        person="Anna",
        roles=["studio-member"],
        csrf="csrf-reference-input-0001",
        path="/",
        title="Studio",
    )
    assert normalize_shell(html) == normalize_shell(frame.render_input(doc, frame.content("n")))


# --- the document route ---------------------------------------------------------------------


async def test_document_has_language_and_theme_in_the_first_byte(console: Harness) -> None:
    await console.login()
    console.client.cookies.set("pk_ui", "dark.en.etag-1", domain="tools.example.com")
    response = await console.client.get("/catalog", headers=HTML)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    assert response.text.startswith('<!doctype html>\n<html lang="en" data-theme="dark">')
    assert f'<meta name="papaia-kit" content="{KIT_VERSION}">' in response.text


async def test_without_appearance_the_browser_language_decides(console: Harness) -> None:
    await console.login()
    response = await console.client.get("/", headers={**HTML, "Accept-Language": "en;q=0.9"})
    assert response.text.startswith('<!doctype html>\n<html lang="en">')
    german = await console.client.get("/", headers=HTML)
    assert german.text.startswith('<!doctype html>\n<html lang="de">')


def _appearance_button(html: str) -> tuple[str, str, str, str]:
    """Value, label and both data labels of the frame's appearance switch."""
    button = re.search(
        r'<button type="submit" name="appearance" value="([a-z]+)" '
        r'data-pk-label-dark="([^"]*)" data-pk-label-light="([^"]*)">(.*?)</button>',
        html,
        re.S,
    )
    assert button is not None, "the frame has no appearance switch"
    label = re.search(r'<span class="pk-label">([^<]*)</span>', button.group(4))
    assert label is not None
    return button.group(1), label.group(1).strip(), button.group(2), button.group(3)


# The switch names the appearance it turns on (kit shell contract 7): "Dunkler Modus" while
# light shows, "Heller Modus" while dark shows. Without a stored choice (system
# setting) the server renders it like light; the kit's shell script then reads
# ``prefers-color-scheme`` and takes the label from the data attributes.
APPEARANCE_LABELS = {
    "de": ("Dunkler Modus", "Heller Modus"),
    "en": ("Dark mode", "Light mode"),
}


@pytest.mark.parametrize("locale", ["de", "en"])
@pytest.mark.parametrize(
    ("appearance", "turns_on"),
    [("light", "dark"), ("dark", "light"), ("system", "dark")],
)
async def test_the_appearance_switch_names_the_appearance_it_turns_on(
    console: Harness, locale: str, appearance: str, turns_on: str
) -> None:
    await console.login()
    if appearance != "system":
        console.client.cookies.set(
            "pk_ui", f"{appearance}.{locale}.etag-1", domain="tools.example.com"
        )
    response = await console.client.get(
        "/catalog", headers={**HTML, "Accept-Language": f"{locale};q=0.9"}
    )
    assert response.status_code == 200
    theme = "" if appearance == "system" else f' data-theme="{appearance}"'
    assert response.text.startswith(f'<!doctype html>\n<html lang="{locale}"{theme}>')
    dark_label, light_label = APPEARANCE_LABELS[locale]
    value, label, data_dark, data_light = _appearance_button(response.text)
    assert value == turns_on
    assert label == (dark_label if turns_on == "dark" else light_label)
    assert (data_dark, data_light) == (dark_label, light_label)


@pytest.mark.parametrize(("locale", "text"), [("de", "Menü"), ("en", "Menu")])
async def test_the_menu_button_reads_menu_with_its_symbol(
    console: Harness, locale: str, text: str
) -> None:
    await console.login()
    console.client.cookies.set("pk_ui", f"light.{locale}.etag-1", domain="tools.example.com")
    response = await console.client.get("/catalog", headers=HTML)
    button = re.search(r'<a class="pk-menu-button"[^>]*>(.*?)</a>', response.text, re.S)
    assert button is not None
    assert "#pk-icon-menu" in button.group(1)
    label = re.search(r'<span class="pk-label">([^<]*)</span>', button.group(1))
    assert label is not None and label.group(1).strip() == text


async def test_main_carries_the_entry_of_the_manifest_and_no_inline_script(
    console: Harness,
) -> None:
    # Building starts at Q1 (the page's navigation rule).
    await console.login(default_identity(qualification=QualificationLevel.Q1))
    response = await console.client.get("/build/new", headers=HTML)
    main = re.search(r'<main id="pk-main" tabindex="-1">(.*?)</main>', response.text, re.S)
    assert main is not None
    assert '<script type="module" src="/assets/index-Bx1.js"></script>' in main.group(1)
    assert '<link rel="stylesheet" href="/assets/index-D2k.css" data-pk-console>' in main.group(1)
    assert '<link rel="stylesheet" href="/assets/vendor-E7q.css" data-pk-console>' in main.group(1)
    # Every script has a source; nothing inline.
    for tag in re.findall(r"<script\b[^>]*>(.*?)</script\b[^>]*>", response.text, re.S | re.I):
        assert tag.strip() == ""
    assert re.findall(r"<script\b(?![^>]*\bsrc=)", response.text, re.I) == []
    policy = response.headers["content-security-policy"]
    nonce = re.search(r"'nonce-([^']+)'", policy)
    assert nonce is not None
    assert f'<meta name="papaia-csp-nonce" content="{nonce.group(1)}">' in main.group(1)
    script_src = re.search(r"script-src ([^;]+);", policy)
    assert script_src is not None
    assert script_src.group(1).split() == [
        f"{PUBLIC_URL}/assets/index-Bx1.js",
        f"{PUBLIC_URL}/assets/",
        f"{PUBLIC_URL}/_kit/{KIT_VERSION}/js/shell.js",
    ]
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy
    assert f"frame-src {APP_ORIGIN};" in policy
    assert "form-action 'self' https://idp.example.com;" in policy
    assert "frame-ancestors 'none'" in policy
    assert response.headers["x-frame-options"] == "DENY"
    # The shell's own photo and recording dialogs (ADR-0042, ADR-0090).
    allowed = response.headers["permissions-policy"]
    assert "camera=(self)" in allowed and "microphone=(self)" in allowed
    assert "geolocation=()" in allowed and "display-capture=()" in allowed


async def test_the_signed_out_page_gets_no_device(console: Harness) -> None:
    response = await console.client.get("/_kit/signed-out", headers=HTML)
    assert response.status_code == 200
    allowed = response.headers["permissions-policy"]
    assert "camera=()" in allowed and "microphone=()" in allowed
    assert "(self)" not in allowed


async def test_frame_shows_the_session_person_and_its_csrf_token(console: Harness) -> None:
    await console.login(default_identity(display_name="Anna Beispiel"))
    response = await console.client.get("/", headers=HTML)
    assert "Anna Beispiel" in response.text
    assert f'name="pk_csrf" value="{console.csrf}"' in response.text
    # A CSRF cookie of another session never reaches the frame.
    console.client.cookies.set(CSRF_COOKIE, "forged", domain="tools.example.com")
    forged = await console.client.get("/", headers=HTML)
    assert 'value="forged"' not in forged.text
    assert 'name="pk_csrf" value="' in forged.text


@pytest.mark.parametrize(
    ("path", "accept"),
    [
        ("/catalog", "application/json"),
        ("/catalog", "text/html;q=0"),
        ("/catalog", None),
        ("/assets/index-Bx1.js", "text/html"),
        ("/gw/v1/unknown", "text/html"),
        ("/api", "text/html"),
        ("/scim/v2/Users", "text/html"),
        ("/.well-known/unknown", "text/html"),
        ("/_kit/unknown", "text/html"),
        ("/builder/mcp", "text/html"),
    ],
)
async def test_only_html_requests_on_console_paths_are_documents(
    console: Harness, path: str, accept: str | None
) -> None:
    await console.login()
    headers = {"Accept": accept} if accept is not None else {}
    response = await console.client.get(path, headers=headers)
    # Not a document: 404 from the document route, or the answer of the route that owns it.
    assert response.status_code != 200  # noqa: PLR2004
    assert "pk-main" not in response.text


async def test_head_answers_like_get_without_a_body(console: Harness) -> None:
    await console.login()
    response = await console.client.head("/catalog", headers=HTML)
    assert response.status_code == 200
    assert response.content == b""
    assert int(response.headers["content-length"]) > 0


async def test_other_routes_win_over_the_document_route(console: Harness) -> None:
    assert (await console.client.get("/healthz", headers=HTML)).json() == {"status": "ok"}
    session = await console.client.get("/gw/v1/session", headers=HTML)
    assert session.status_code == 401


def test_document_paths() -> None:
    assert is_document_path("/") and is_document_path("/catalog")
    assert is_document_path("/apps/a-1") and is_document_path("/gwx")
    for path in ("//evil", "/gw/v1/x", "/assets/x", "/_kit/x", "/builder/mcp", "/api/v1/x"):
        assert not is_document_path(path)
    assert wants_html("text/html") and wants_html("application/xml, TEXT/HTML;q=0.5")
    assert not wants_html("*/*") and not wants_html("text/html;q=0") and not wants_html(None)


# --- sign-in --------------------------------------------------------------------------------


@respx.mock(assert_all_called=False)
async def test_signed_out_document_goes_through_sign_in_and_back(
    console: Harness, respx_mock: respx.MockRouter
) -> None:
    response = await console.client.get(
        f"/run/{APP_ID}?tab=runs&next=https://evil.example/", headers=HTML
    )
    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert location.path == "/gw/v1/auth/login"
    (back,) = parse_qs(location.query)["return_to"]
    assert back == f"/run/{APP_ID}?tab=runs"
    idp = FakeIdp(respx_mock)
    callback = await _login(console, idp, return_to=back)
    assert callback.status_code == 302
    assert callback.headers["location"] == f"/run/{APP_ID}?tab=runs"
    document = await console.client.get(callback.headers["location"], headers=HTML)
    assert document.status_code == 200 and 'id="pk-main"' in document.text


@respx.mock(assert_all_called=False)
async def test_an_app_from_the_home_screen_comes_back_into_its_scope_after_sign_in(
    console: Harness, respx_mock: respx.MockRouter
) -> None:
    """ADR-0105: the scope of an installed app is ``/a/<slug>/``; the way back keeps the slash.

    An expired session on a page of the app goes through sign-in and ends on the
    same address, inside the scope, so the phone shows it in the app's own window.
    """
    response = await console.client.get("/a/orders/?screen=new", headers=HTML)
    assert response.status_code == 303
    (back,) = parse_qs(urlsplit(response.headers["location"]).query)["return_to"]
    assert back == "/a/orders/?screen=new"
    callback = await _login(console, FakeIdp(respx_mock), return_to=back)
    assert callback.headers["location"] == "/a/orders/?screen=new"


@pytest.mark.parametrize("path", ["/kiosk", "/kiosk/", "/kiosk/enrol"])
async def test_a_terminal_starts_without_a_session(console: Harness, path: str) -> None:
    """S9: nobody is signed in on a shared terminal; enrolling it takes a code, no person."""
    response = await console.client.get(path, headers=HTML, follow_redirects=False)
    assert response.status_code == 200
    assert "/assets/index-Bx1.js" in response.text
    assert 'class="pk-shell' not in response.text
    assert "pk_csrf" not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "microphone=()" in response.headers["permissions-policy"]
    assert "camera=()" in response.headers["permissions-policy"]
    policy = response.headers["content-security-policy"]
    nonce = re.search(r"'nonce-([^']+)'", policy)
    assert nonce is not None
    assert f'<meta name="papaia-csp-nonce" content="{nonce[1]}">' in response.text


@pytest.mark.parametrize("path", ["/kiosk", "/a/shift-checklist/"])
async def test_a_person_at_a_terminal_may_record_in_the_shell(console: Harness, path: str) -> None:
    """Voice at a shared terminal (ADR-0115): signed in, the shell's recording dialog may
    use the microphone; signed out, the start page gets none."""
    signed_out = await console.client.get("/kiosk", headers=HTML)
    assert "microphone=()" in signed_out.headers["permissions-policy"]
    session = await console.login()
    device = KioskInfo("d-1", "Hall 2", 30, 30, False, frozenset())
    await console.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    response = await console.client.get(path, headers=HTML)
    assert response.status_code == 200
    allowed = response.headers["permissions-policy"]
    assert "microphone=(self)" in allowed and "camera=(self)" in allowed
    # The app frame never gets it, a terminal no more than a phone.
    assert 'allow="microphone' not in response.text


@pytest.mark.parametrize("path", ["/kiosk", "/a/shift-checklist/", f"/run/{APP_ID}"])
async def test_a_terminal_shows_its_pages_without_the_frame(console: Harness, path: str) -> None:
    """S9: signed in at a terminal, the start page and the device's apps fill the screen;
    the frame's navigation, module switcher and account menu lead nowhere a terminal goes."""
    session = await console.login()
    device = KioskInfo("d-1", "Hall 2", 30, 30, False, frozenset())
    await console.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    response = await console.client.get(path, headers=HTML, follow_redirects=False)
    assert response.status_code == 200
    assert "/assets/index-Bx1.js" in response.text
    assert 'class="pk-shell' not in response.text
    assert "/admin/" not in response.text and "/catalog" not in response.text


@pytest.mark.parametrize(
    "path", ["/", "/catalog", "/search", "/tasks", "/admin/overview", "/help", "/a/", "/run/"]
)
async def test_a_terminal_leads_every_other_page_to_its_start(console: Harness, path: str) -> None:
    """S9: a kiosk session has no catalog, search, tasks or administration; the terminal's
    start page lists the device's apps instead (the catalog's filters are not open to it)."""
    session = await console.login()
    device = KioskInfo("d-1", "Hall 2", 30, 30, False, frozenset())
    await console.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    response = await console.client.get(path, headers=HTML, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/kiosk"


@pytest.mark.parametrize("path", ["/kiosk/other", "/kiosk/enrol/x", "/kiosks"])
async def test_no_other_kiosk_path_is_open(console: Harness, path: str) -> None:
    response = await console.client.get(path, headers=HTML, follow_redirects=False)
    assert response.status_code == 303


async def test_a_signed_out_request_that_is_no_document_is_not_redirected(
    console: Harness,
) -> None:
    response = await console.client.get("/catalog", headers={"Accept": "application/json"})
    assert response.status_code == 404


#: The vector of an absent parameter has no value to carry.
_FROM_CARRIED = [case for case in FROM_VECTORS["cases"] if case["from"] is not None]


@pytest.mark.parametrize("case", _FROM_CARRIED, ids=lambda c: str(c.get("from"))[:40])
def test_a_foreign_from_value_is_dropped_from_the_return_path(case: dict[str, Any]) -> None:
    catalog = parse_services(json.dumps(FROM_VECTORS["catalog"]).encode())
    value = case["from"]
    target = return_path("/tasks", f"from={value}", catalog)
    kept = parse_qs(urlsplit(target).query).get("from")
    if case["expect"] is None:
        assert kept is None
    else:
        assert kept == [value]
    assert target.startswith("/tasks")


def test_return_path_stays_on_this_origin() -> None:
    assert return_path("/a b", "next=//evil", None) == "/a%20b"
    assert return_path("/x", "from=studio:task:t-1", None) == "/x"
    assert unquote(return_path("/x", "q=%2F%2Fevil", None)) == "/x?q=//evil"


# --- catalog --------------------------------------------------------------------------------


async def test_switcher_shows_installed_modules_the_roles_name(
    control_plane: FakeControlPlane, tmp_path: Path
) -> None:
    doc = _reference_catalog()
    doc["services"] = [s for s in doc["services"] if s["id"] != "data"]
    reader = ServicesReader(_catalog_file(tmp_path, doc))
    harness = build_harness(control_plane, console=_frame(catalog=reader))
    try:
        await harness.login(
            default_identity(roles=frozenset({"studio-member", "flow-member", "data-member"}))
        )
        text = (await harness.client.get("/", headers=HTML)).text
        switcher = re.search(r'data-pk-zone="switcher".*?</details>', text, re.S)
        assert switcher is not None
        hrefs = set(re.findall(r'href="([^"]+)"', switcher.group(0)))
        urls = {s["id"]: s["ui"][0]["public_url"] for s in doc["services"]}
        assert {urls["studio"], urls["flow"], urls["chat"], urls["me"]} <= hrefs
        # Not installed (data) and not named by the roles (manager, assistant): missing.
        assert urls["manager"] not in hrefs and urls["assistant"] not in hrefs
        assert "data." not in switcher.group(0)
        assert "Musterfirma" in text
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


async def test_without_catalog_the_installation_name_and_no_switcher_entries(
    console: Harness,
) -> None:
    await console.login()
    text = (await console.client.get("/", headers=HTML)).text
    assert "Musterfirma Studio" in text
    # The switcher zone names only the own module: no entries, no links.
    zone = re.search(r'<div class="pk-switcher" data-pk-zone="switcher">(.*?)</div>', text, re.S)
    assert zone is not None
    assert "<a " not in zone.group(1)
    assert '<details class="pk-switcher"' not in text


async def test_a_catalog_the_frame_refuses_is_left_out(
    control_plane: FakeControlPlane, tmp_path: Path
) -> None:
    frame = _frame()
    doc = frame.shell_input(
        shown=display(None, None, None),
        person="A",
        roles=[],
        csrf="csrf-reference-input-0001",
        path="/",
        title="T",
    )
    doc["catalog"] = {"format": "papaia.platform-services/1"}  # incomplete
    html = frame.render_input(doc, frame.content("n"))
    assert "Musterfirma Studio" in html


# --- kit files and logo ---------------------------------------------------------------------


async def test_kit_files_come_from_the_vendored_wheel(console: Harness) -> None:
    css = await console.client.get(f"/_kit/{KIT_VERSION}/css/papaia-kit.css")
    assert css.status_code == 200
    assert css.headers["content-type"] == "text/css; charset=utf-8"
    assert "immutable" in css.headers["cache-control"]
    script = await console.client.get(f"/_kit/{KIT_VERSION}/js/shell.js")
    assert script.status_code == 200
    assert script.headers["content-type"] == "text/javascript; charset=utf-8"
    for path in (
        "/_kit/0.0.1/css/papaia-kit.css",
        f"/_kit/{KIT_VERSION}/schemas/x.css",
        f"/_kit/{KIT_VERSION}/css/papaia-kit.js",
        f"/_kit/{KIT_VERSION}/css/..%2Fjs%2Fshell.js",
        f"/_kit/{KIT_VERSION}/css/.hidden.css",
        f"/_kit/{KIT_VERSION}/fonts/missing.woff2",
    ):
        assert (await console.client.get(path)).status_code == 404, path


async def test_specimen_is_rendered_in_the_frame(console: Harness) -> None:
    signed_out = await console.client.get("/_kit/specimen", headers=HTML)
    assert signed_out.status_code == 303
    await console.login()
    page = await console.client.get("/_kit/specimen", headers=HTML)
    assert page.status_code == 200
    assert "Musterseite" in page.text and 'id="pk-main"' in page.text


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.mark.parametrize(
    ("data", "digest_of", "status"),
    [
        (PNG, PNG, 200),
        (PNG, b"other", 404),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", None, 404),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * (1024 * 1024), None, 404),
    ],
)
async def test_brand_logo_only_with_matching_digest_and_raster_format(
    control_plane: FakeControlPlane,
    tmp_path: Path,
    data: bytes,
    digest_of: bytes | None,
    status: int,
) -> None:
    doc = _reference_catalog()
    doc["branding"]["logo_sha256"] = hashlib.sha256(digest_of or data).hexdigest()
    path = _catalog_file(tmp_path, doc)
    (path.parent / "brand-logo").write_bytes(data)
    harness = build_harness(control_plane, console=_frame(catalog=ServicesReader(path)))
    try:
        response = await harness.client.get("/_kit/brand/logo")
        assert response.status_code == status
        if status == 200:  # noqa: PLR2004
            assert response.headers["content-type"] == "image/png"
            assert response.headers["content-security-policy"].startswith("default-src 'none'")
            assert response.content == data
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


# --- sign-out form --------------------------------------------------------------------------


@respx.mock(assert_all_called=False)
async def test_frame_sign_out_needs_the_session_token(
    console: Harness, respx_mock: respx.MockRouter
) -> None:
    FakeIdp(respx_mock)
    await console.login()
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    refused = await console.client.post("/auth/logout", content="pk_csrf=wrong", headers=form)
    assert refused.status_code == 403
    assert console.sink.events("csrf_failure")
    assert console.sessions._rows  # noqa: SLF001
    response = await console.client.post(
        "/auth/logout", content=f"pk_csrf={console.csrf}", headers=form
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith(f"{ISSUER}/logout?")
    assert not console.sessions._rows  # noqa: SLF001


# --- doctor ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("served", "status"), [(200, "ok"), (404, "fail")])
async def test_doctor_reports_a_manifest_entry_the_console_does_not_serve(
    tmp_path: Path, served: int, status: str
) -> None:
    manifest = tmp_path / "console-manifest.json"
    manifest.write_text(json.dumps(MANIFEST), encoding="utf-8")
    asked: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(served)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await doctor.studio_console_manifest(
            manifest, console_origin="http://papaia-studio-console:8080", client=client
        )
    assert result.status.value == status
    (request,) = asked
    assert request.method == "HEAD"
    assert str(request.url) == "http://papaia-studio-console:8080/assets/index-Bx1.js"


async def test_doctor_fails_without_a_readable_manifest(tmp_path: Path) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as c:
        result = await doctor.studio_console_manifest(
            tmp_path / "missing.json", console_origin="http://console:8080", client=c
        )
    assert result.status.value == "fail"


# --- shell contract of kit 0.4: brand, version line, symbols ---------------------------------

SPRITE = frozenset(
    re.findall(
        r'<symbol id="pk-icon-([a-z0-9-]+)"',
        (papaia_kit.ui_dist_dir() / "icons" / "sprite.svg").read_text(encoding="utf-8"),
    )
)


@pytest.fixture
async def suite(control_plane: FakeControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    """Studio in the platform: the kit's reference catalog with every module, workplace too."""
    reader = ServicesReader(_catalog_file(tmp_path, _reference_catalog()))
    h = build_harness(control_plane, console=_frame(catalog=reader))
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


@pytest.mark.parametrize("locale", ["de", "en"])
async def test_the_frame_has_the_version_line_and_the_brand_leads_to_the_own_start(
    suite: Harness, locale: str
) -> None:
    await suite.login()
    suite.client.cookies.set("pk_ui", f"light.{locale}.etag-1", domain="tools.example.com")
    text = (await suite.client.get("/catalog", headers=HTML)).text
    assert f'<html lang="{locale}"' in text
    version = re.search(r'<p class="pk-version"><span class="pk-label">([^<]+)</span></p>', text)
    assert version is not None
    assert version.group(1).endswith(f"Studio {STUDIO_VERSION}")
    brand = re.search(r'data-pk-zone="brand".*?<a [^>]*href="([^"]+)"', text, re.S)
    assert brand is not None and brand.group(1) == "/"


async def test_the_version_line_names_studio_without_a_platform(console: Harness) -> None:
    await console.login()
    text = (await console.client.get("/", headers=HTML)).text
    assert f'<span class="pk-label">Studio {STUDIO_VERSION}</span></p>' in text


def _used_symbols(html: str) -> set[str]:
    return set(re.findall(r'<use href="[^"#]*#pk-icon-([a-z0-9-]+)"', html))


async def test_every_switcher_row_names_a_symbol_of_the_served_sprite(suite: Harness) -> None:
    roles = {r for s in _reference_catalog()["services"] for u in s.get("ui", ())
             for r in u.get("visible_for_roles", ())}  # fmt: skip
    assert "work-user" in roles
    await suite.login(default_identity(roles=frozenset(roles | {"platform_admin"})))
    text = (await suite.client.get("/", headers=HTML)).text
    switcher = re.search(r'data-pk-zone="switcher".*?</details>', text, re.S)
    assert switcher is not None
    rows = re.findall(r"<li\b.*?</li>", switcher.group(0), re.S)
    surfaces = [u for s in _reference_catalog()["services"] for u in s.get("ui", ())]
    assert len(rows) >= len([u for u in surfaces if u["id"] != "studio"])
    assert "work" in _used_symbols(switcher.group(0))
    for row in rows:
        assert _used_symbols(row) and _used_symbols(row) <= SPRITE, row
    assert _used_symbols(text) <= SPRITE
    # The sprite the page names is the one the gateway serves.
    (sprite,) = set(re.findall(r'<use href="([^"#]*)#', text))
    served = await suite.client.get(sprite)
    assert served.status_code == 200
    assert 'id="pk-icon-work"' in served.text


# --- the way back (papaia-way-back) ----------------------------------------------------------


class _WayBack(HTMLParser):
    """The content of ``<meta name="papaia-way-back">`` as a browser reads it."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "meta" and values.get("name") == "papaia-way-back":
            self.found.append(values.get("content") or "")


def _way_back(html: str) -> dict[str, str] | None:
    parser = _WayBack()
    parser.feed(html)
    if not parser.found:
        return None
    (content,) = parser.found
    data: dict[str, str] = json.loads(content)
    return data


def _from_catalog(tmp_path: Path) -> ServicesReader:
    return ServicesReader(_catalog_file(tmp_path, copy.deepcopy(FROM_VECTORS["catalog"])))


@pytest.fixture
async def called(control_plane: FakeControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    """Studio with the catalog of the kit's vectors for ``from`` (one module is stopped)."""
    h = build_harness(control_plane, console=_frame(catalog=_from_catalog(tmp_path)))
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


@pytest.mark.parametrize("path", [f"/run/{APP_ID}", "/a/expenses", "/A/expenses"])
@pytest.mark.parametrize("locale", ["de", "en"])
async def test_a_called_page_names_the_way_back(called: Harness, path: str, locale: str) -> None:
    await called.login()
    called.client.cookies.set("pk_ui", f"light.{locale}.e1", domain="tools.example.com")
    response = await called.client.get(f"{path}?tab=x&from=me:reminders:-", headers=HTML)
    assert response.status_code == 200
    me = next(s for s in FROM_VECTORS["catalog"]["services"] if s["id"] == "me")["ui"][0]
    assert _way_back(response.text) == {
        "title": me["title"][locale],
        "url": "https://portal.example.org/me/reminders",
    }
    # Word for word as the console's contract names it.
    assert '<meta name="papaia-way-back" content="{&quot;title&quot;: &quot;' in response.text


@pytest.mark.parametrize(
    "query",
    [
        "",
        "from=",
        "from=unbekannt:x:1",
        "from=flow:nothing:abc",
        # Resolves, but the module is stopped.
        "from=knowledge-map:topic:01JD8Z5Q4W2C9V3XKZ7M0N6B1R",
        "from=https://evil.example/CANARY",
        "from=//evil.example/CANARY",
        "from=javascript:alert:CANARY",
        "from=me:reminders:CANARY",
        "from=%22%3E%3Cscript%3ECANARY%3C/script%3E",
        "from=me:reminders:-&from=https://evil.example/CANARY",
        "from=me:reminders:-&from=me:reminders:-",
        "title=CANARY&url=https://evil.example/CANARY",
        "&".join(f"a{i}=1" for i in range(60)) + "&from=me:reminders:-",
    ],
)
async def test_without_a_valid_reference_there_is_no_way_back(called: Harness, query: str) -> None:
    await called.login()
    response = await called.client.get(f"/run/{APP_ID}?{query}", headers=HTML)
    assert response.status_code == 200
    assert "papaia-way-back" not in response.text
    # No text of the parameter reaches the document.
    assert "CANARY" not in response.text and "evil.example" not in response.text


async def test_only_called_pages_name_the_way_back(called: Harness, console: Harness) -> None:
    await called.login()
    for path in ("/", "/catalog", "/tasks", "/run", "/help"):
        response = await called.client.get(f"{path}?from=me:reminders:-", headers=HTML)
        assert "papaia-way-back" not in response.text, path
    # Standalone there is no catalog, so there is no module to go back to.
    await console.login()
    alone = await console.client.get(f"/run/{APP_ID}?from=me:reminders:-", headers=HTML)
    assert alone.status_code == 200 and "papaia-way-back" not in alone.text


@pytest.mark.parametrize("case", _FROM_CARRIED, ids=lambda c: str(c.get("from"))[:40])
def test_the_way_back_follows_the_vectors_of_the_kit(case: dict[str, Any]) -> None:
    catalog = parse_services(json.dumps(FROM_VECTORS["catalog"]).encode())
    query = urlencode({"from": case["from"]})
    found = _way_back(str(way_back("/tasks/7", query, catalog, "de")))
    expected = case["expect"]
    if expected is None or not expected["running"]:
        assert found is None
    else:
        assert found is not None and found["url"] == expected["url"]


async def test_the_way_back_survives_the_sign_in(called: Harness) -> None:
    response = await called.client.get(f"/run/{APP_ID}?from=me:reminders:-", headers=HTML)
    assert response.status_code == 303
    (back,) = parse_qs(urlsplit(response.headers["location"]).query)["return_to"]
    assert back == f"/run/{APP_ID}?from=me:reminders:-"
