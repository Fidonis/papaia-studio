"""Platform notices delivered for the control plane (M8 mail digest, ADR-0056).

The control plane composes the works-council digest but has no network path
to a mail relay; the gateway claims the mails, submits them over the same
STARTTLS transport as app mail and reports each outcome. The member's
verified address reaches the control plane only with works-council requests.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from gateway_testkit import FakeControlPlane, build_harness, default_identity
from test_egress_mail import _Collect, relay  # noqa: F401 - fixture
from test_release02_units import BASE_ENV

from papaia_studio_gateway.config import load_settings
from papaia_studio_gateway.controlplane import ControlPlaneClient
from papaia_studio_gateway.halt import UPDATE_REASON, Effect, HaltGuard
from papaia_studio_gateway.mail import Mailer, MailSettings
from papaia_studio_gateway.notices import NOTICE_KIND, NoticeMailRelay
from papaia_studio_gateway.web import CSRF_HEADER

MAIL = {
    "id": "9b3c0a7e-0000-4000-8000-000000000001",
    "to": "betriebsrat@acme.example",
    "subject": "Works council: new presentation with objection period: Absence cover",
    "text": "Hello,\n\nAbsence cover · period ends 2026-12-07\n",
}


class _Outbox:
    """The control plane's notice routes, recorded."""

    def __init__(self, mails: list[dict[str, Any]], *, claim_status: int = 200) -> None:
        self.mails = mails
        self.claim_status = claim_status
        self.results: list[tuple[str, bool]] = []
        self.headers: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.headers.append(request.headers.get("authorization", ""))
        if request.url.path == "/internal/v1/notice-mail:claim":
            if self.claim_status != 200:  # noqa: PLR2004
                return httpx.Response(self.claim_status)
            items, self.mails = self.mails, []
            return httpx.Response(200, json={"items": items})
        if request.url.path.endswith(":result"):
            mail_id = request.url.path.split("/")[-1].removesuffix(":result")
            self.results.append((mail_id, bool(json.loads(request.content)["delivered"])))
            return httpx.Response(200, json={"recorded": True})
        return httpx.Response(404)


def _client(outbox: _Outbox) -> ControlPlaneClient:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(outbox.handler), base_url="http://cp.internal"
    )
    return ControlPlaneClient(http, internal_secret="internal-secret")


def _notice_settings(settings: MailSettings) -> MailSettings:
    # App mail stays off: notices are switched separately.
    return MailSettings(
        enabled=False,
        host=settings.host,
        port=settings.port,
        sender=settings.sender,
        ca_file=settings.ca_file,
        timeout=settings.timeout,
    )


async def test_notices_are_delivered_over_starttls_and_reported(
    relay: tuple[_Collect, MailSettings],  # noqa: F811 - fixture
) -> None:
    outbox = _Outbox([dict(MAIL)])
    mailer = Mailer(_notice_settings(relay[1]))
    assert not mailer.enabled and mailer.configured
    result = await NoticeMailRelay(_client(outbox), mailer).run_once()
    assert (result.claimed, result.delivered, result.failed) == (1, 1, 0)
    assert outbox.results == [(MAIL["id"], True)]
    assert all(h == "Bearer internal-secret" for h in outbox.headers)
    (message,) = relay[0].messages
    assert message["To"] == MAIL["to"]
    assert message["From"] == "noreply@acme.example"
    assert message["Subject"] == MAIL["subject"]
    assert message["Auto-Submitted"] == "auto-generated"
    assert message["X-Papaia-Studio-Notice"] == NOTICE_KIND
    assert message["X-Papaia-Studio-App"] is None
    assert message.get_content_type() == "text/plain"
    payload = message.get_payload(decode=True)
    assert isinstance(payload, bytes) and "Absence cover" in payload.decode("utf-8")


async def test_a_relay_failure_is_reported_for_a_later_attempt() -> None:
    outbox = _Outbox([dict(MAIL)])
    # Nothing listens on port 9: the relay is unreachable.
    mailer = Mailer(MailSettings(host="127.0.0.1", port=9, sender="n@acme.example", timeout=2))
    result = await NoticeMailRelay(_client(outbox), mailer).run_once()
    assert (result.delivered, result.failed) == (0, 1)
    assert outbox.results == [(MAIL["id"], False)]


async def test_nothing_is_claimed_without_a_relay_or_when_the_control_plane_fails() -> None:
    outbox = _Outbox([dict(MAIL)])
    unconfigured = Mailer(MailSettings())
    assert (await NoticeMailRelay(_client(outbox), unconfigured).run_once()).claimed == 0
    assert outbox.headers == []
    broken = _Outbox([dict(MAIL)], claim_status=500)
    configured = Mailer(MailSettings(host="relay.test", sender="n@acme.example"))
    assert (await NoticeMailRelay(_client(broken), configured).run_once()).claimed == 0
    older = _Outbox([dict(MAIL)], claim_status=404)
    assert (await NoticeMailRelay(_client(older), configured).run_once()).claimed == 0


async def test_a_claimed_mail_with_a_second_recipient_is_refused() -> None:
    outbox = _Outbox([{**MAIL, "to": "a@acme.example, b@evil.example"}])
    mailer = Mailer(MailSettings(host="relay.test", sender="n@acme.example"))
    result = await NoticeMailRelay(_client(outbox), mailer).run_once()
    # The batch does not match the contract: nothing is sent, nothing reported.
    assert result.claimed == 0 and outbox.results == []


class _StopsLater(HaltGuard):
    """An update that starts after the first ``allowed`` questions of the relay."""

    def __init__(self, allowed: int) -> None:
        super().__init__()
        self.allowed = allowed

    def stops(self, effect: Effect) -> str | None:
        assert effect is Effect.DELIVERY
        self.allowed -= 1
        return None if self.allowed >= 0 else UPDATE_REASON


async def test_mails_wait_during_an_update_and_go_out_once_afterwards(
    relay: tuple[_Collect, MailSettings],  # noqa: F811 - fixture
) -> None:
    outbox = _Outbox([dict(MAIL)])
    mailer = Mailer(_notice_settings(relay[1]))
    waiting = NoticeMailRelay(_client(outbox), mailer, halt=_StopsLater(0))
    assert (await waiting.run_once()).claimed == 0
    assert outbox.headers == [] and relay[0].messages == []
    # The lock appears between claim and delivery: nothing is sent or reported.
    late = _Outbox([dict(MAIL)])
    await NoticeMailRelay(_client(late), mailer, halt=_StopsLater(1)).run_once()
    assert late.results == [] and relay[0].messages == []
    await NoticeMailRelay(_client(outbox), mailer).run_once()
    assert outbox.results == [(MAIL["id"], True)] and len(relay[0].messages) == 1


async def _proxied_claims(path: str) -> dict[str, Any]:
    cp = FakeControlPlane()
    h = build_harness(cp)
    await h.login(default_identity(email="alice@acme.example", locale="en-GB"))
    response = await h.client.get(path, headers={CSRF_HEADER: h.csrf})
    assert response.status_code < 300, response.text  # noqa: PLR2004
    assertion = cp.proxied[-1].headers["x-papaia-studio-principal"]
    await h.client.aclose()
    return h.tokens.verify(assertion, audience="control-plane")


async def test_only_works_council_requests_carry_the_verified_address() -> None:
    council = await _proxied_claims("/api/v1/works-council/feed")
    assert council["ty_email"] == "alice@acme.example"
    assert council["ty_locale"] == "en-GB"
    other = await _proxied_claims("/api/v1/me")
    assert "ty_email" not in other and "ty_locale" not in other


@pytest.mark.parametrize("path", ["/api/v1/works-council/digest", "/api/v1/apps"])
async def test_assertions_never_carry_an_unverified_address(path: str) -> None:
    cp = FakeControlPlane()
    h = build_harness(cp)
    await h.login(default_identity())  # no verified address
    response = await h.client.get(path, headers={CSRF_HEADER: h.csrf})
    assert response.status_code < 300  # noqa: PLR2004
    claims = h.tokens.verify(
        cp.proxied[-1].headers["x-papaia-studio-principal"], audience="control-plane"
    )
    await h.client.aclose()
    assert "ty_email" not in claims


def test_notice_settings_need_a_relay_and_a_readable_ca(tmp_path: Path) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
    settings = load_settings(
        BASE_ENV
        | {
            "PAPAIA_STUDIO_NOTICE_MAIL_ENABLED": "true",
            "PAPAIA_STUDIO_NOTICE_MAIL_INTERVAL": "15",
            "PAPAIA_STUDIO_SMTP_HOST": "mailpit",
            "PAPAIA_STUDIO_SMTP_FROM": "noreply@acme.example",
            "PAPAIA_STUDIO_SMTP_CA_FILE": str(ca),
        }
    )
    assert settings.notice_mail_enabled and settings.smtp_ca_file == ca
    assert settings.notice_mail_interval == 15  # noqa: PLR2004
    with pytest.raises(ValueError):  # noqa: PT011 - pydantic and loader errors both qualify
        load_settings(BASE_ENV | {"PAPAIA_STUDIO_NOTICE_MAIL_ENABLED": "true"})
    with pytest.raises(ValueError):  # noqa: PT011
        load_settings(BASE_ENV | {"PAPAIA_STUDIO_SMTP_CA_FILE": str(tmp_path / "missing.pem")})
