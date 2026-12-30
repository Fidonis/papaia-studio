"""The kit frame's forms, its first byte and its sign-out (STUDIO-036; PLT-28, STU-30, RE-08).

- ``POST /_kit/sidebar`` sets the browser's ``pk_sidebar`` cookie and writes one
  ``papaia.audit/1`` row without the value.
- ``POST /_kit/appearance`` and ``/_kit/language`` write nothing: Studio has no
  token for ``papaia-prefs``, so the forms lead to My area (standalone: ``/``).
- Every form needs the session, its ``pk_csrf``, the own origin and exactly one
  allowed value; a refused form changes nothing.
- Language and appearance of the first byte come from ``pk_ui`` and
  ``Accept-Language``, never from token claims.
- The frame's sign-out ends on the kit's signed-out page.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import respx
from gateway_testkit import (
    ISSUER,
    PUBLIC_URL,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
)
from papaia_kit.catalog import ServicesReader
from papaia_kit.correlation import CORRELATION_HEADER
from papaia_kit.ui.prefs import sidebar_set_cookie
from test_auth import FakeIdp
from test_console_frame import HTML, _catalog_file, _frame, _reference_catalog

from papaia_studio_gateway.platform_audit import MemoryAuditRecorder

FORM = {"Content-Type": "application/x-www-form-urlencoded", "Origin": PUBLIC_URL}
REFERER = f"{PUBLIC_URL}/catalog?tab=mine"
#: (path, field, an allowed value) of each frame form.
FORMS = [
    ("/_kit/sidebar", "sidebar", "collapsed"),
    ("/_kit/appearance", "appearance", "dark"),
    ("/_kit/language", "language", "en"),
]
SIGNED_OUT = "/_kit/signed-out"


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


@pytest.fixture
async def console(control_plane: FakeControlPlane) -> AsyncIterator[Harness]:
    h = build_harness(control_plane, console=_frame())
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


@pytest.fixture
async def platform(control_plane: FakeControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    """Studio as part of the platform: the catalog names My area."""
    reader = ServicesReader(_catalog_file(tmp_path, _reference_catalog()))
    h = build_harness(control_plane, console=_frame(catalog=reader))
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _rows(h: Harness) -> list[dict[str, Any]]:
    recorder = h.gateway.rpc.audit
    assert isinstance(recorder, MemoryAuditRecorder)
    return recorder.events


def _me_url() -> str:
    me = next(s for s in _reference_catalog()["services"] if s["id"] == "me")
    return str(me["ui"][0]["public_url"])


async def _post(h: Harness, path: str, body: str, **headers: str) -> Any:
    return await h.client.post(path, content=body, headers={**FORM, "Referer": REFERER, **headers})


def _unchanged(h: Harness, response: Any) -> None:
    assert "set-cookie" not in response.headers
    assert "pk_sidebar" not in h.client.cookies
    assert _rows(h) == []


# --- refusals: the same for every form ------------------------------------------------------


@pytest.mark.parametrize(("path", "name", "value"), FORMS)
async def test_without_session_a_form_goes_to_sign_in_and_changes_nothing(
    console: Harness, path: str, name: str, value: str
) -> None:
    response = await _post(console, path, f"pk_csrf=anything&{name}={value}")
    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert location.path == "/gw/v1/auth/login"
    # Back to the page the form was sent from, never to the form's address.
    assert parse_qs(location.query)["return_to"] == ["/catalog?tab=mine"]
    assert response.headers["cache-control"] == "no-store"
    _unchanged(console, response)


@pytest.mark.parametrize(("path", "name", "value"), FORMS)
@pytest.mark.parametrize("token", ["wrong", "", None])
async def test_a_wrong_or_missing_csrf_token_is_refused(
    console: Harness, path: str, name: str, value: str, token: str | None
) -> None:
    await console.login()
    body = f"{name}={value}" if token is None else f"pk_csrf={token}&{name}={value}"
    response = await _post(console, path, body)
    assert response.status_code == 403
    assert console.sink.events("csrf_failure")
    _unchanged(console, response)


@pytest.mark.parametrize(("path", "name", "value"), FORMS)
@pytest.mark.parametrize(
    "foreign",
    [{"Origin": "https://evil.example"}, {"Origin": PUBLIC_URL, "Sec-Fetch-Site": "cross-site"}],
)
async def test_a_form_from_a_foreign_origin_is_refused(
    console: Harness, path: str, name: str, value: str, foreign: dict[str, str]
) -> None:
    await console.login()
    response = await _post(console, path, f"pk_csrf={console.csrf}&{name}={value}", **foreign)
    assert response.status_code == 403
    _unchanged(console, response)


@pytest.mark.parametrize(("path", "name", "value"), FORMS)
@pytest.mark.parametrize(
    "fields",
    [
        "{name}=purple",
        "{name}=",
        "",
        "{name}={value}&{name}={value}",
        "{name}={value}&{name}=other",
        "{name}={value}&theme=dark",
        "{name}={value}&pk_csrf={csrf}",
    ],
)
async def test_an_unknown_missing_or_repeated_value_is_refused(  # noqa: PLR0913 - the cases
    console: Harness, path: str, name: str, value: str, fields: str
) -> None:
    await console.login()
    extra = fields.format(name=name, value=value, csrf=console.csrf)
    body = "&".join(p for p in (f"pk_csrf={console.csrf}", extra) if p)
    response = await _post(console, path, body)
    assert response.status_code == 400
    _unchanged(console, response)


@pytest.mark.parametrize(("path", "name", "value"), FORMS)
async def test_only_a_small_url_encoded_form_is_read(
    console: Harness, path: str, name: str, value: str
) -> None:
    await console.login()
    as_json = await console.client.post(
        path,
        json={"pk_csrf": console.csrf, name: value},
        headers={"Origin": PUBLIC_URL, "Referer": REFERER},
    )
    assert as_json.status_code == 400
    padded = f"pk_csrf={console.csrf}&{name}={value}" + "&" + "x" * 4096
    assert (await _post(console, path, padded)).status_code == 400
    _unchanged(console, as_json)


# --- sidebar ----------------------------------------------------------------------------------


async def test_sidebar_sets_the_cookie_and_writes_one_audit_row_without_the_value(
    console: Harness,
) -> None:
    await console.login()
    response = await _post(console, "/_kit/sidebar", f"pk_csrf={console.csrf}&sidebar=collapsed")
    assert response.status_code == 303
    assert response.headers["location"] == "/catalog?tab=mine"
    cookie = response.headers["set-cookie"]
    parts = [p.strip().lower() for p in cookie.split(";")]
    assert parts[0] == "pk_sidebar=collapsed"
    assert {"httponly", "secure", "samesite=lax", "path=/"} <= set(parts)
    # The kit writes it; without a platform domain it stays a cookie of Studio's own host.
    assert not any(p.startswith("domain=") for p in parts)
    assert cookie == sidebar_set_cookie("collapsed", domain=None)
    rows = _rows(console)
    assert len(rows) == 1
    row = rows[0]
    assert row["format"] == "papaia.audit/1"
    assert row["sub"] == "u-alice"
    assert row["effect"] == "write"
    assert row["operation"] == "set_sidebar"
    assert row["result"] == "allowed"
    assert row["correlation_id"] == response.headers[CORRELATION_HEADER]
    assert "collapsed" not in json.dumps(row)
    # The next document is drawn with the new state.
    page = await console.client.get("/catalog", headers=HTML)
    assert 'data-pk-sidebar="collapsed"' in page.text
    back = await _post(console, "/_kit/sidebar", f"pk_csrf={console.csrf}&sidebar=pinned")
    assert back.headers["set-cookie"].startswith("pk_sidebar=pinned;")
    assert len(_rows(console)) == 2  # noqa: PLR2004


@pytest.mark.parametrize(
    "referer",
    [None, "https://evil.example/catalog", "//evil.example/x", "http://tools.example.com/catalog"],
)
async def test_sidebar_returns_to_the_overview_without_a_referer_of_this_origin(
    console: Harness, referer: str | None
) -> None:
    await console.login()
    headers = {**FORM} if referer is None else {**FORM, "Referer": referer}
    response = await console.client.post(
        "/_kit/sidebar", content=f"pk_csrf={console.csrf}&sidebar=pinned", headers=headers
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/"


# --- appearance and language ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "name", "values"),
    [("/_kit/appearance", "appearance", ("light", "dark")),
     ("/_kit/language", "language", ("browser", "de", "en"))],
)  # fmt: skip
async def test_appearance_and_language_lead_to_my_area_without_a_write(
    platform: Harness, path: str, name: str, values: tuple[str, ...]
) -> None:
    await platform.login()
    for value in values:
        response = await _post(platform, path, f"pk_csrf={platform.csrf}&{name}={value}")
        assert response.status_code == 303
        assert response.headers["location"] == _me_url()
        assert response.headers["cache-control"] == "no-store"
        _unchanged(platform, response)
    # Nothing in Studio remembers the choice: the next document is as before.
    page = await platform.client.get("/catalog", headers=HTML)
    assert page.text.startswith('<!doctype html>\n<html lang="de">')


async def test_the_policy_of_the_page_lets_the_forms_reach_my_area(platform: Harness) -> None:
    """Browsers check the target of the redirect too; a blocked form does nothing at all."""
    await platform.login()
    page = await platform.client.get("/catalog", headers=HTML)
    targets = re.search(r"form-action ([^;]+);", page.headers["content-security-policy"])
    assert targets is not None
    me = urlsplit(_me_url())
    assert targets.group(1).split() == ["'self'", _origin(ISSUER), f"{me.scheme}://{me.netloc}"]


@pytest.mark.parametrize(("path", "name", "value"), FORMS[1:])
async def test_standalone_appearance_and_language_lead_to_the_overview(
    console: Harness, path: str, name: str, value: str
) -> None:
    await console.login()
    response = await _post(console, path, f"pk_csrf={console.csrf}&{name}={value}")
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    _unchanged(console, response)


# --- the first byte -------------------------------------------------------------------------


async def test_shared_cookie_dark_english_is_in_the_first_byte(console: Harness) -> None:
    await console.login()
    console.client.cookies.set("pk_ui", "dark.en.etag-7", domain="tools.example.com")
    response = await console.client.get("/", headers={**HTML, "Accept-Language": "de"})
    assert response.text.startswith('<!doctype html>\n<html lang="en" data-theme="dark">')


async def test_system_appearance_renders_without_data_theme(console: Harness) -> None:
    await console.login()
    console.client.cookies.set("pk_ui", "system.browser.etag-7", domain="tools.example.com")
    response = await console.client.get("/", headers={**HTML, "Accept-Language": "en"})
    assert response.text.startswith('<!doctype html>\n<html lang="en">')


@pytest.mark.parametrize(
    "forged",
    [
        "dark.fr.etag-1",
        "purple.en.etag-1",
        "dark.en.",
        "dark.en",
        "dark.en.et@g-1",
        "dark.en.e%3Cscript%3E",
        "DARK.EN.etag-1",
    ],
)
async def test_a_forged_shared_cookie_is_ignored(console: Harness, forged: str) -> None:
    await console.login()
    console.client.cookies.set("pk_ui", forged, domain="tools.example.com")
    response = await console.client.get("/", headers={**HTML, "Accept-Language": "de"})
    assert response.text.startswith('<!doctype html>\n<html lang="de">')


async def test_token_claims_do_not_choose_the_language(console: Harness) -> None:
    # The session's identity carries the IdP's locale claim; it is no source (RE-08).
    await console.login(default_identity(locale="en-US"))
    german = await console.client.get("/", headers={**HTML, "Accept-Language": "de-DE"})
    assert german.text.startswith('<!doctype html>\n<html lang="de">')
    unknown = await console.client.get("/", headers={**HTML, "Accept-Language": "fr"})
    assert unknown.text.startswith('<!doctype html>\n<html lang="de">')


# --- sign-out -------------------------------------------------------------------------------


@respx.mock(assert_all_called=False)
async def test_frame_sign_out_ends_on_the_kit_signed_out_page(
    console: Harness, respx_mock: respx.MockRouter
) -> None:
    FakeIdp(respx_mock)
    console.gateway.config = dataclasses.replace(
        console.gateway.config, post_logout_redirect_url=None
    )
    await console.login()
    response = await console.client.post(
        "/auth/logout", content=f"pk_csrf={console.csrf}", headers=FORM
    )
    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == f"{ISSUER}/logout"
    assert parse_qs(location.query)["post_logout_redirect_uri"] == [PUBLIC_URL + SIGNED_OUT]
    assert response.headers["clear-site-data"] == '"cache"'
    assert not console.sessions._rows  # noqa: SLF001


async def test_frame_sign_out_without_session_shows_the_signed_out_page(
    console: Harness,
) -> None:
    response = await console.client.post("/auth/logout", content="pk_csrf=x", headers=FORM)
    assert response.status_code == 303
    assert response.headers["location"] == SIGNED_OUT


@pytest.mark.parametrize(
    ("headers", "cookie", "lang", "text"),
    [
        ({"Accept-Language": "de"}, None, "de", "Sie sind abgemeldet"),
        ({"Accept-Language": "en"}, None, "en", "You are signed out"),
        ({"Accept-Language": "de"}, "light.en.etag-1", "en", "You are signed out"),
    ],
)
async def test_signed_out_page_is_the_kit_page_with_the_installation_name(
    console: Harness, headers: dict[str, str], cookie: str | None, lang: str, text: str
) -> None:
    if cookie is not None:
        console.client.cookies.set("pk_ui", cookie, domain="tools.example.com")
    response = await console.client.get(SIGNED_OUT, headers={**HTML, **headers})
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    body = response.text
    assert f'<html lang="{lang}">' in body
    assert text in body
    assert "Musterfirma Studio" in body
    assert "<!--pk-slot:" not in body
    assert "<script" not in body
    policy = response.headers["content-security-policy"]
    assert policy.startswith("default-src 'none'; style-src 'sha256-")
    assert "frame-ancestors 'none'" in policy
    assert re.search(r"<style>.*</style>", body, re.S) is not None


async def test_signed_out_page_in_the_platform_names_the_catalog_brand(platform: Harness) -> None:
    response = await platform.client.get(SIGNED_OUT, headers={**HTML, "Accept-Language": "de"})
    assert response.status_code == 200
    assert '<span class="pk-edge-name">Musterfirma</span>' in response.text
    # The logo file is missing next to the test catalog: the page shows the name only.
    assert "<img" not in response.text


# --- profile ---------------------------------------------------------------------------------


async def test_the_document_tells_the_console_its_profile(
    console: Harness, platform: Harness
) -> None:
    await console.login()
    alone = await console.client.get("/", headers=HTML)
    assert '<meta name="papaia-studio-profile" content="standalone">' in alone.text
    await platform.login()
    suite = await platform.client.get("/", headers=HTML)
    assert '<meta name="papaia-studio-profile" content="papaia">' in suite.text
