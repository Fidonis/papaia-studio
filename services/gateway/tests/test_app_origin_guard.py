"""Writes from an app host are refused and counted (security §4.1 (3), STU-25-A7).

Without a second domain an app host shares the site with the console, so
``SameSite`` cookies alone do not stop a request from there. The gateway
refuses every state-changing request whose ``Origin`` is the app host (or a
per-app host below it) or the opaque origin of a sandboxed app frame, before
any session, route or body handling, and records one security event. It
applies in both operating modes.
"""

from __future__ import annotations

import base64

import pytest
from gateway_testkit import PUBLIC_URL, Harness

from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.web import CSRF_HEADER

APP_ORIGIN = "https://apps.example.com"
KEY32 = base64.b64encode(bytes(range(32))).decode()

WRITES = [
    ("POST", "/gw/v1/rpc"),
    ("POST", "/gw/v1/security-events"),
    ("POST", "/gw/v1/frames"),
    ("POST", "/gw/v1/auth/logout"),
    ("PUT", "/api/v1/apps/purchase-requests"),
    ("DELETE", "/api/v1/apps/purchase-requests"),
    ("POST", "/scim/v2/Users"),
    ("POST", "/gw/v1/oauth/token"),
]


@pytest.mark.parametrize(("method", "path"), WRITES)
@pytest.mark.parametrize(
    ("origin", "kind"),
    [
        (APP_ORIGIN, "app_host"),
        ("https://crm.apps.example.com", "app_host"),
        # A sandboxed app frame (no allow-same-origin) has an opaque origin.
        ("null", "opaque"),
    ],
)
async def test_writes_from_an_app_host_are_refused_and_counted(
    harness: Harness, method: str, path: str, origin: str, kind: str
) -> None:
    await harness.login()
    response = await harness.client.request(
        method,
        path,
        content=b"{}",
        headers={"Origin": origin, CSRF_HEADER: harness.csrf, "content-type": "application/json"},
    )
    assert response.status_code == 403
    assert response.headers["content-type"].startswith("application/problem+json")
    (event,) = harness.sink.events("app_origin_write")
    assert event["origin_kind"] == kind
    assert event["method"] == method
    # The event names neither the person nor the origin value.
    assert "u-alice" not in str(event)
    assert "origin" not in event


async def test_the_refusal_reaches_the_control_planes_security_view(harness: Harness) -> None:
    """Without a tenant the event would stay in the log streams (ADR-0020)."""
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/rpc",
        content=b'{"secret": "body-marker"}',
        headers={"Origin": "https://crm.apps.example.com", CSRF_HEADER: harness.csrf},
    )
    assert response.status_code == 403
    sink = harness.gateway.event_sink
    assert sink is not None
    assert sink.pending > 0
    assert await sink.flush(harness.gateway.control_plane.report_security_events) > 0
    events = [
        (tenant, event)
        for tenant, batch in harness.control_plane.security_events
        for event in batch["events"]
        if event["kind"] == "app_origin_write"
    ]
    ((tenant, event),) = events
    # Attributed to the installation's default tenant, like a refused kiosk enrolment.
    assert tenant == harness.gateway.claims.default_tenant
    assert event["severity"] == "warn"
    assert event["details"]["origin_kind"] == "app_host"
    # No subject, no origin value, nothing from the body.
    assert "actor_pseudonym" not in event
    assert "u-alice" not in str(event)
    assert "crm.apps" not in str(event)
    assert "body-marker" not in str(event)


async def test_the_refusal_carries_the_gateway_request_id(harness: Harness) -> None:
    """The 403 and the event can be matched to the access-log line."""
    response = await harness.client.post(
        "/gw/v1/rpc",
        content=b"{}",
        headers={"Origin": "null", "X-Request-Id": "chosen-by-the-browser"},
    )
    assert response.status_code == 403
    request_id = response.headers.get("x-request-id")
    assert request_id
    assert request_id != "chosen-by-the-browser"
    (event,) = harness.sink.events("app_origin_write")
    assert event["request_id"] == request_id


async def test_refused_without_a_session_too(harness: Harness) -> None:
    response = await harness.client.post(
        "/gw/v1/rpc", content=b"{}", headers={"Origin": APP_ORIGIN}
    )
    assert response.status_code == 403
    assert len(harness.sink.events("app_origin_write")) == 1


async def test_reads_from_an_app_host_are_not_counted(harness: Harness) -> None:
    await harness.login()
    response = await harness.client.get("/gw/v1/session", headers={"Origin": APP_ORIGIN})
    assert response.status_code == 200
    assert harness.sink.events("app_origin_write") == []


@pytest.mark.parametrize("origin", [PUBLIC_URL, None])
async def test_console_and_server_clients_still_write(harness: Harness, origin: str | None) -> None:
    await harness.login()
    headers = {CSRF_HEADER: harness.csrf}
    if origin is not None:
        headers["Origin"] = origin
    response = await harness.client.post(
        "/gw/v1/security-events",
        json={
            "kind": "foreign_source",
            "method": None,
            "app_slug": "purchase-requests",
            "version": "r-1",
        },
        headers=headers,
    )
    assert response.status_code == 204
    assert harness.sink.events("app_origin_write") == []


def _env(**overrides: str) -> dict[str, str]:
    env = {
        "PAPAIA_STUDIO_PUBLIC_URL": "https://studio.example.com",
        "PAPAIA_STUDIO_OIDC_ISSUER": "https://idp.example.com/realms/acme",
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
        "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY32,
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://control-plane:8000",
        "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY32,
    }
    env.update(overrides)
    return env


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        # Single domain: the core's fallback below the base domain.
        ({}, "https://apps.example.com"),
        # Second domain from the core or from the Studio setting.
        ({"PAPAIA_STUDIO_CORE_APP_DOMAIN": "example-apps.com"}, "https://example-apps.com"),
        ({"PAPAIA_STUDIO_USERCONTENT_URL": "https://example-apps.com"}, "https://example-apps.com"),
    ],
)
def test_settings_derive_the_app_origin_like_the_console(
    overrides: dict[str, str], expected: str
) -> None:
    assert load_settings(_env(**overrides)).app_origin == expected


@pytest.mark.parametrize(
    "overrides",
    [
        {"PAPAIA_STUDIO_USERCONTENT_URL": "https://studio.example.com"},
        {"PAPAIA_STUDIO_USERCONTENT_URL": "https://example.com"},
        {"PAPAIA_STUDIO_CORE_APP_DOMAIN": "not a domain"},
    ],
)
def test_settings_refuse_an_app_origin_on_a_platform_host(overrides: dict[str, str]) -> None:
    with pytest.raises(ConfigError, match="app origin"):
        load_settings(_env(**overrides))


async def test_a_same_site_write_without_origin_is_refused_and_counted(harness: Harness) -> None:
    """Without ``Origin``, ``Sec-Fetch-Site: same-site`` may be an app host (security §4.1 (3))."""
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/rpc",
        content=b"{}",
        headers={"Sec-Fetch-Site": "same-site", CSRF_HEADER: harness.csrf},
    )
    assert response.status_code == 403
    (event,) = harness.sink.events("app_origin_write")
    assert event["origin_kind"] == "same_site"


@pytest.mark.parametrize("fetch_site", ["same-origin", "none"])
async def test_same_origin_writes_without_origin_still_pass_the_guard(
    harness: Harness, fetch_site: str
) -> None:
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/security-events",
        json={
            "kind": "foreign_source",
            "method": None,
            "app_slug": "purchase-requests",
            "version": "r-1",
        },
        headers={"Sec-Fetch-Site": fetch_site, CSRF_HEADER: harness.csrf},
    )
    assert response.status_code == 204
    assert harness.sink.events("app_origin_write") == []


async def test_the_console_origin_wins_over_a_same_site_fetch(harness: Harness) -> None:
    """``Origin`` is the stronger signal; the console itself is same-origin anyway."""
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/security-events",
        json={
            "kind": "foreign_source",
            "method": None,
            "app_slug": "purchase-requests",
            "version": "r-1",
        },
        headers={"Origin": PUBLIC_URL, "Sec-Fetch-Site": "same-site", CSRF_HEADER: harness.csrf},
    )
    assert response.status_code == 204
