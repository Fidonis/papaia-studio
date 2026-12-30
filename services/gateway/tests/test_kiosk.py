"""Kiosk and shift terminals (S9)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from gateway_testkit import PUBLIC_URL, Harness, build_harness
from test_auth import FakeIdp

from papaia_studio_gateway.kiosk import (
    DEVICE_COOKIE,
    filter_catalog,
    kiosk_route_allowed,
    parse_device_cookie,
)
from papaia_studio_gateway.sessions import KioskInfo
from papaia_studio_gateway.web import CSRF_HEADER, SESSION_COOKIE

DEVICE_ID = "6f1c2b9e-1111-4c4c-8888-0123456789ab"
SECRET = "s" * 43


def _device(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "device_id": DEVICE_ID,
        "name": "Halle 2 Terminal",
        "location": "Halle 2",
        "allowed_app_ids": ["11111111-1111-1111-1111-111111111111"],
        "idle_seconds": 60,
        "max_session_minutes": 30,
        "allow_export": False,
        "secret": SECRET,
    }
    doc.update(overrides)
    return doc


@pytest.fixture
async def kiosk(harness: Harness) -> Harness:
    harness.control_plane.kiosk_devices[DEVICE_ID] = _device()
    return harness


async def _kiosk_login(harness: Harness, idp: FakeIdp, **claims: Any) -> httpx.Response:
    harness.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{SECRET}", domain="tools.example.com")
    start = await harness.client.get("/gw/v1/auth/login", params={"return_to": "/"})
    assert start.status_code == 302
    query = parse_qs(urlparse(start.headers["location"]).query)
    idp.claims = {"__nonce": query["nonce"][0], "sid": "kiosk-sid", **claims}
    return await harness.client.get(
        "/gw/v1/auth/callback", params={"code": "c", "state": query["state"][0]}
    )


def _session_cookie(response: httpx.Response) -> str:
    cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith(SESSION_COOKIE)
    )
    return cookie.split(";")[0].split("=", 1)[1]


# ------------------------------------------------------------------ pure parts


def test_device_cookie_parsing() -> None:
    assert parse_device_cookie(f"{DEVICE_ID}.{SECRET}") == (DEVICE_ID, SECRET)
    for bad in (None, "", "x.y", f"{DEVICE_ID}.short", f"{DEVICE_ID}", "a" * 400):
        assert parse_device_cookie(bad) is None


def test_route_limits() -> None:
    assert kiosk_route_allowed("GET", "me")
    assert kiosk_route_allowed("GET", "apps/catalog")
    assert kiosk_route_allowed("GET", "apps/abc/launch")
    assert not kiosk_route_allowed("POST", "apps/abc/launch")
    assert not kiosk_route_allowed("GET", "apps/abc/drafts/main/bundle")
    assert not kiosk_route_allowed("GET", "admin/decisions")
    # A kiosk terminal never looks up people (deputy picker, ADR-0060).
    assert not kiosk_route_allowed("GET", "apps/abc/deputy-candidates")
    assert not kiosk_route_allowed("PUT", "apps/abc/deputy")
    assert kiosk_route_allowed("GET", "branding")
    assert kiosk_route_allowed("GET", "branding/logo")
    for method, path in (
        ("PUT", "branding"),
        ("GET", "admin/branding"),
        ("GET", "admin/branding/pending-logo"),
        ("PUT", "admin/branding/logo"),
        ("GET", "branding/other"),
    ):
        assert not kiosk_route_allowed(method, path), (method, path)


def test_catalog_filter() -> None:
    doc = {"items": [{"id": "a"}, {"id": "b"}, "junk"], "total": 3}
    assert filter_catalog(doc, frozenset({"b"})) == {"items": [{"id": "b"}], "total": 1}
    assert filter_catalog(doc, frozenset()) is doc
    assert filter_catalog([1], frozenset({"b"})) == [1]


def test_kiosk_idle_limit_is_the_devices() -> None:
    from gateway_testkit import default_identity  # noqa: PLC0415

    from papaia_studio_gateway.sessions import Session  # noqa: PLC0415

    now = datetime.now(UTC)
    info = KioskInfo(DEVICE_ID, "T", 60, 30, False, frozenset())
    session = Session(
        id_hash=b"x",
        identity=default_identity(),
        sealed_tokens=b"",
        csrf_hash=b"",
        created_at=now,
        last_seen=now - timedelta(seconds=61),
        expires_at=now + timedelta(minutes=20),
        kind="kiosk",
        kiosk=info,
    )
    assert session.idle_timeout(timedelta(hours=1)) == timedelta(seconds=60)
    assert not session.is_valid(now, timedelta(hours=1))
    assert session.touch_due(now)


# ------------------------------------------------------------------- enrolment


async def test_enrolment_sets_a_strict_device_cookie(kiosk: Harness) -> None:
    kiosk.control_plane.kiosk_codes["ABCD-2345"] = DEVICE_ID
    response = await kiosk.client.post(
        "/gw/v1/kiosk/enrol", json={"code": "abcd-2345"}, headers={"Origin": PUBLIC_URL}
    )
    assert response.status_code == 201
    assert response.json() == {"device_name": "Halle 2 Terminal", "location": "Halle 2"}
    cookie = next(c for c in response.headers.get_list("set-cookie") if DEVICE_COOKIE in c)
    assert f"{DEVICE_ID}.{SECRET}" in cookie
    assert "HttpOnly" in cookie and "Secure" in cookie and "samesite=strict" in cookie.lower()
    assert kiosk.sink.events("kiosk_enrolled")
    # One-time: the second redemption fails.
    again = await kiosk.client.post(
        "/gw/v1/kiosk/enrol", json={"code": "ABCD2345"}, headers={"Origin": PUBLIC_URL}
    )
    assert again.status_code == 404
    assert kiosk.sink.events("kiosk_enrolment_refused")


async def test_signed_out_start_page_learns_the_device_name(kiosk: Harness) -> None:
    """UI-12: the holder of the device cookie gets name and location, nobody else."""
    anonymous = await kiosk.client.get("/gw/v1/kiosk/device")
    assert anonymous.status_code == 404
    kiosk.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{'x' * 43}", domain="tools.example.com")
    wrong = await kiosk.client.get("/gw/v1/kiosk/device")
    assert wrong.status_code == 404
    kiosk.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{SECRET}", domain="tools.example.com")
    known = await kiosk.client.get("/gw/v1/kiosk/device")
    assert known.status_code == 200
    assert known.json() == {"device_name": "Halle 2 Terminal", "location": "Halle 2"}
    assert known.headers["cache-control"] == "no-store"
    kiosk.control_plane.fail = True
    assert (await kiosk.client.get("/gw/v1/kiosk/device")).status_code == 503


async def test_device_lookup_is_rate_limited(kiosk: Harness) -> None:
    statuses = [(await kiosk.client.get("/gw/v1/kiosk/device")).status_code for _ in range(12)]
    assert statuses[0] == 404
    assert statuses[-1] == 429


@pytest.mark.parametrize("body", [{"code": "short"}, {"code": "ABCD!234"}, {"x": 1}])
async def test_enrolment_validates_the_code(kiosk: Harness, body: dict[str, Any]) -> None:
    response = await kiosk.client.post("/gw/v1/kiosk/enrol", json=body)
    assert response.status_code == 400


async def test_enrolment_refuses_cross_site_and_is_rate_limited(kiosk: Harness) -> None:
    cross = await kiosk.client.post(
        "/gw/v1/kiosk/enrol", json={"code": "ABCD2345"}, headers={"Origin": "https://evil.test"}
    )
    assert cross.status_code == 403
    codes = []
    for _ in range(6):
        response = await kiosk.client.post("/gw/v1/kiosk/enrol", json={"code": "ZZZZ9999"})
        codes.append(response.status_code)
    assert codes[-1] == 429


async def test_enrolment_reports_control_plane_outage(kiosk: Harness) -> None:
    kiosk.control_plane.fail = True
    response = await kiosk.client.post("/gw/v1/kiosk/enrol", json={"code": "ABCD2345"})
    assert response.status_code == 503


# --------------------------------------------------------------------- sign-in


@respx.mock(assert_all_called=False)
async def test_kiosk_login_is_interactive_and_bounded(
    respx_mock: respx.MockRouter, control_plane: Any
) -> None:
    harness = build_harness(control_plane, kiosk_acr_values="badge")
    control_plane.kiosk_devices[DEVICE_ID] = _device()
    idp = FakeIdp(respx_mock)
    harness.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{SECRET}", domain="tools.example.com")
    start = await harness.client.get("/gw/v1/auth/login")
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["prompt"] == ["login"] and query["max_age"] == ["0"]
    assert query["acr_values"] == ["badge"]
    idp.claims = {"__nonce": query["nonce"][0], "sid": "kiosk-sid"}
    done = await harness.client.get(
        "/gw/v1/auth/callback", params={"code": "c", "state": query["state"][0]}
    )
    assert done.status_code == 302
    cookie = next(c for c in done.headers.get_list("set-cookie") if c.startswith(SESSION_COOKIE))
    assert "Max-Age=1800" in cookie
    me = (await harness.client.get("/gw/v1/session")).json()
    assert me["kiosk"] == {
        "device_name": "Halle 2 Terminal",
        "idle_seconds": 60,
        "max_session_minutes": 30,
        # The count of the device's apps, never their ids.
        "assigned_apps": 1,
    }
    (session,) = harness.sessions._rows.values()
    assert session.is_kiosk and session.idp_sid == "kiosk-sid"
    assert session.expires_at - session.created_at == timedelta(minutes=30)
    await harness.client.aclose()


@respx.mock(assert_all_called=False)
async def test_kiosk_callback_works_without_the_strict_device_cookie(
    respx_mock: respx.MockRouter, control_plane: Any
) -> None:
    """UI-01: the IdP's redirect is cross-site, so a browser drops the Strict cookie.

    The callback then relies on the device value sealed into the login state
    and still verifies it with the control plane.
    """
    harness = build_harness(control_plane)
    control_plane.kiosk_devices[DEVICE_ID] = _device()
    idp = FakeIdp(respx_mock)
    harness.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{SECRET}", domain="tools.example.com")
    start = await harness.client.get("/gw/v1/auth/login")
    query = parse_qs(urlparse(start.headers["location"]).query)
    idp.claims = {"__nonce": query["nonce"][0], "sid": "kiosk-sid"}
    # What a browser does on the cross-site redirect back from the IdP.
    harness.client.cookies.delete(DEVICE_COOKIE, domain="tools.example.com")
    done = await harness.client.get(
        "/gw/v1/auth/callback", params={"code": "c", "state": query["state"][0]}
    )
    assert done.status_code == 302, done.text
    (session,) = harness.sessions._rows.values()
    assert session.is_kiosk
    await harness.client.aclose()


@respx.mock(assert_all_called=False)
async def test_unknown_device_cookie_signs_in_normally(
    kiosk: Harness, respx_mock: respx.MockRouter
) -> None:
    FakeIdp(respx_mock)
    kiosk.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{'x' * 43}", domain="tools.example.com")
    start = await kiosk.client.get("/gw/v1/auth/login")
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert "prompt" not in query


@respx.mock(assert_all_called=False)
async def test_device_revoked_during_sign_in_gets_no_session(
    kiosk: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    kiosk.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{SECRET}", domain="tools.example.com")
    start = await kiosk.client.get("/gw/v1/auth/login")
    query = parse_qs(urlparse(start.headers["location"]).query)
    idp.claims = {"__nonce": query["nonce"][0]}
    del kiosk.control_plane.kiosk_devices[DEVICE_ID]
    done = await kiosk.client.get(
        "/gw/v1/auth/callback", params={"code": "c", "state": query["state"][0]}
    )
    assert done.status_code != 302 or not kiosk.sessions._rows
    assert not kiosk.sessions._rows
    # UI-13: a page with a way back to the terminal's start, not a bare text.
    assert done.status_code == 400
    assert done.headers["content-type"].startswith("text/html")
    assert '<a href="/kiosk">' in done.text
    assert "default-src 'none'" in done.headers["content-security-policy"]


def test_login_failed_page_is_localized() -> None:
    """UI-13: German and English, and nothing from the request is reflected."""
    from papaia_studio_gateway.app import login_failed_page  # noqa: PLC0415

    german = login_failed_page("de-DE,de;q=0.9,en;q=0.5", kiosk=False)
    assert 'lang="de"' in german and "Zurück zum Start" in german and 'href="/"' in german
    english = login_failed_page("<script>", kiosk=True)
    assert 'lang="en"' in english and "Back to start" in english and "<script>" not in english


async def test_login_is_unavailable_when_the_device_cannot_be_checked(kiosk: Harness) -> None:
    kiosk.client.cookies.set(DEVICE_COOKIE, f"{DEVICE_ID}.{SECRET}", domain="tools.example.com")
    kiosk.control_plane.fail = True
    response = await kiosk.client.get("/gw/v1/auth/login")
    assert response.status_code == 503


@respx.mock(assert_all_called=False)
async def test_idle_kiosk_session_ends_with_the_idp_session(
    kiosk: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    logout = respx_mock.get(url__startswith=f"{idp_issuer()}/logout").mock(
        return_value=httpx.Response(200)
    )
    await _kiosk_login(kiosk, idp)
    (session,) = kiosk.sessions._rows.values()
    kiosk.sessions._rows[session.id_hash] = _aged(session, seconds=61)
    response = await kiosk.client.get("/gw/v1/session")
    assert response.status_code == 401
    assert not kiosk.sessions._rows
    assert logout.called
    assert "id_token_hint" in str(logout.calls[-1].request.url)


def idp_issuer() -> str:
    from gateway_testkit import ISSUER  # noqa: PLC0415

    return ISSUER


def _aged(session: Any, *, seconds: int) -> Any:
    from dataclasses import replace  # noqa: PLC0415

    return replace(session, last_seen=session.last_seen - timedelta(seconds=seconds))


# ------------------------------------------------------------------ in-session


@respx.mock(assert_all_called=False)
async def test_kiosk_routes_and_catalog_are_limited(
    kiosk: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    await _kiosk_login(kiosk, idp)
    csrf = kiosk.client.cookies.get("__Host-ty_csrf") or ""
    refused = await kiosk.client.get("/api/v1/admin/decisions")
    assert refused.status_code == 403
    assert kiosk.sink.events("kiosk_route_refused")
    write = await kiosk.client.post(
        "/api/v1/apps/x/launch", json={}, headers={CSRF_HEADER: csrf, "Origin": PUBLIC_URL}
    )
    assert write.status_code == 403

    allowed = "11111111-1111-1111-1111-111111111111"
    original = kiosk.control_plane.handler

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/apps/catalog":
            return httpx.Response(
                200, json={"items": [{"id": allowed}, {"id": "other"}], "total": 2}
            )
        if path.endswith("/launch"):
            app_id = path.split("/")[4]
            return httpx.Response(200, json={"app_id": app_id})
        return original(request)

    kiosk.gateway.control_plane_http._transport = httpx.MockTransport(handler)  # noqa: SLF001
    catalog = await kiosk.client.get("/api/v1/apps/catalog")
    assert catalog.status_code == 200
    assert json.loads(catalog.content) == {"items": [{"id": allowed}], "total": 1}
    ok = await kiosk.client.get(f"/api/v1/apps/{allowed}/launch")
    assert ok.status_code == 200
    other = await kiosk.client.get("/api/v1/apps/other/launch")
    assert other.status_code == 404


@respx.mock(assert_all_called=False)
async def test_kiosk_shows_the_tenant_branding(
    kiosk: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    await _kiosk_login(kiosk, idp)
    original = kiosk.control_plane.handler
    logo = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/branding":
            return httpx.Response(200, json={"name": "Muster Werke", "logo_url": None})
        if request.url.path == "/api/v1/branding/logo":
            return httpx.Response(200, content=logo, headers={"content-type": "image/png"})
        return original(request)

    kiosk.gateway.control_plane_http._transport = httpx.MockTransport(handler)  # noqa: SLF001
    branding = await kiosk.client.get("/api/v1/branding")
    assert branding.status_code == 200
    assert json.loads(branding.content)["name"] == "Muster Werke"
    served = await kiosk.client.get("/api/v1/branding/logo?v=abc")
    assert served.status_code == 200
    assert served.content == logo
    admin = await kiosk.client.get("/api/v1/admin/branding")
    assert admin.status_code == 403


@respx.mock(assert_all_called=False)
async def test_kiosk_refuses_apps_outside_the_device(
    kiosk: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    await _kiosk_login(kiosk, idp)
    csrf = kiosk.client.cookies.get("__Host-ty_csrf") or ""
    kiosk.csrf = csrf
    response = await kiosk.rpc("store.query", {"table": "orders"})
    body = response.json()
    assert body["ok"] is False
    assert "kiosk_not_allowed" in body["error"]["reason_codes"]


@respx.mock(assert_all_called=False)
async def test_kiosk_session_reaches_only_the_gateway_routes_of_its_apps(
    kiosk: Harness, respx_mock: respx.MockRouter
) -> None:
    """Deny by default below ``/gw/v1/``: no device approval, builder or admin at a terminal."""
    idp = FakeIdp(respx_mock)
    await _kiosk_login(kiosk, idp)
    csrf = kiosk.client.cookies.get("__Host-ty_csrf") or ""
    headers = {CSRF_HEADER: csrf, "Origin": PUBLIC_URL}
    for method, path in (
        ("GET", "/gw/v1/oauth/device"),
        ("POST", "/gw/v1/oauth/device"),
        ("GET", "/gw/v1/oauth/grants"),
        ("POST", "/gw/v1/builder/chat"),
        ("POST", "/gw/v1/builder/proposals:apply"),
        ("GET", "/gw/v1/admin/decisions"),
        ("POST", "/gw/v1/assistant/drafts:open"),
        ("GET", "/gw/v1/tasks/t-1"),
        ("POST", "/gw/v1/builder/knowledge-hints"),
    ):
        before = len(kiosk.sink.events("kiosk_route_refused"))
        response = await kiosk.client.request(method, path, headers=headers, json={})
        # Answered as a request without a session (login redirect or 401), never served.
        assert not 200 <= response.status_code < 300, (path, response.status_code)  # noqa: PLR2004
        assert len(kiosk.sink.events("kiosk_route_refused")) > before, path
    # The session itself stays: what the terminal needs still works.
    assert (await kiosk.client.get("/gw/v1/session")).status_code == 200
    assert kiosk.sessions._rows


def test_kiosk_gateway_allowlist() -> None:
    from papaia_studio_gateway.kiosk import kiosk_gateway_route_allowed  # noqa: PLC0415

    for path in (
        "/gw/v1/rpc",
        "/gw/v1/frames",
        "/gw/v1/session",
        "/gw/v1/halt",
        "/gw/v1/attachments/abc",
        "/gw/v1/exports/d-1",
        "/gw/v1/auth/logout",
        "/gw/v1/kiosk/device",
        "/api/v1/me",
        "/a/kpi/",
    ):
        assert kiosk_gateway_route_allowed(path), path
    for path in (
        "/gw/v1/oauth/device",
        "/gw/v1/oauth/grants/g-1",
        "/gw/v1/builder/chat",
        "/gw/v1/admin/freezes/x:lift",
        "/gw/v1/assistant/drafts:open",
        "/gw/v1/handovers/h:open",
        "/gw/v1/me/tasks",
        "/gw/v1/tasks/t-1",
        "/gw/v1/flow/processes",
        "/gw/v1/build-requests",
        "/gw/v1/rpc/../oauth/device",
    ):
        assert not kiosk_gateway_route_allowed(path), path
