"""Endpoints the console shell uses besides RPC: session hints and bridge reports."""

from __future__ import annotations

from typing import Any

import pytest
from gateway_testkit import PUBLIC_URL, Harness, default_identity

from papaia_studio_core.qualification import EvidenceSource, QualificationLevel
from papaia_studio_gateway.web import CSRF_HEADER

REPORT: dict[str, Any] = {
    "kind": "foreign_source",
    "method": None,
    "app_slug": "purchase-requests",
    "version": "r-1",
}


async def test_session_exposes_ui_hints_without_secrets(harness: Harness) -> None:
    await harness.login(
        default_identity(
            qualification=QualificationLevel.Q2, qualification_source=EvidenceSource.IDP_CLAIM
        )
    )
    body = (await harness.client.get("/gw/v1/session")).json()
    assert body["user"] == {
        "display_name": "Alice Example",
        "locale": "de-DE",
        "roles": ["employee", "platform_admin"],
        "qualification": 2,
        "reviewer": False,
        "department": "north",
    }
    # Neither the subject, groups nor tokens leave the gateway.
    text = str(body)
    assert "u-alice" not in text and "purchasing" not in text and "idp-" not in text


async def test_session_without_asserted_qualification_reports_q0(harness: Harness) -> None:
    await harness.login(default_identity(attributes={}))
    user = (await harness.client.get("/gw/v1/session")).json()["user"]
    assert user["qualification"] == 0
    assert user["department"] is None


async def test_security_event_is_logged_pseudonymously(harness: Harness) -> None:
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/security-events",
        json=REPORT,
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert response.status_code == 204
    (event,) = harness.sink.events("bridge_foreign_source")
    assert event["app_slug"] == "purchase-requests" and event["method"] is None
    assert event["user"] != "u-alice" and event["user"]


async def test_security_event_requires_session_and_csrf(harness: Harness) -> None:
    anonymous = await harness.client.post("/gw/v1/security-events", json=REPORT)
    assert anonymous.status_code == 401
    await harness.login()
    forged = await harness.client.post(
        "/gw/v1/security-events",
        json=REPORT,
        headers={CSRF_HEADER: "wrong", "Origin": PUBLIC_URL},
    )
    assert forged.status_code == 403
    assert harness.sink.events("csrf_failure")
    assert not harness.sink.events("bridge_foreign_source")


@pytest.mark.parametrize(
    "report",
    [
        {**REPORT, "kind": "anything_goes"},
        {**REPORT, "payload": "secret data"},
        {**REPORT, "app_slug": "../etc"},
        {**REPORT, "method": "data.call; DROP"},
        {**REPORT, "version": "x" * 200},
        {**REPORT, "kind": "blocked_api", "api": "fetch?d=secret"},
        {**REPORT, "kind": "link_opened", "host": "evil.example/path?d=secret"},
    ],
    ids=[
        "unknown-kind",
        "extra-field",
        "bad-slug",
        "bad-method",
        "long-version",
        "api-with-payload",
        "host-with-path",
    ],
)
async def test_security_event_rejects_free_form_input(
    harness: Harness, report: dict[str, Any]
) -> None:
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/security-events",
        json=report,
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert response.json()["error"]["code"] == "invalid_params"
    assert not [r for s, r in harness.sink.records if str(r.get("event", "")).startswith("bridge_")]


@pytest.mark.parametrize(
    ("extra", "logged"),
    [
        ({"kind": "blocked_api", "api": "RTCPeerConnection"}, {"api": "RTCPeerConnection"}),
        ({"kind": "link_opened", "method": "ui.openLink", "host": "docs.example.com"}, {}),
        ({"kind": "handshake_mismatch"}, {}),
        ({"kind": "replayed_id"}, {}),
        ({"kind": "frame_navigation"}, {}),
        ({"kind": "request_rate", "method": "data.call"}, {}),
    ],
)
async def test_exfiltration_reports_are_logged(
    harness: Harness, extra: dict[str, Any], logged: dict[str, Any]
) -> None:
    """Bridge and prelude observations of the browser exfiltration defences (ADR-0025)."""
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/security-events",
        json={**REPORT, **extra},
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert response.status_code == 204
    (event,) = harness.sink.events("bridge_" + extra["kind"])
    for key, value in logged.items():
        assert event[key] == value
    if "host" in extra:
        assert event["host"] == extra["host"]


async def test_security_event_size_limit(harness: Harness) -> None:
    await harness.login()
    response = await harness.client.post(
        "/gw/v1/security-events",
        content=b'{"kind":"' + b"x" * 4096 + b'"}',
        headers={
            CSRF_HEADER: harness.csrf,
            "Origin": PUBLIC_URL,
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 413
