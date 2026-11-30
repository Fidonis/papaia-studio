"""Outbound mail as a checked sink (S12)."""

from __future__ import annotations

import datetime as dt
import ipaddress
import ssl
from collections.abc import AsyncIterator, Iterator
from email import message_from_bytes
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from aiosmtpd.controller import Controller
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from gateway_testkit import (
    FakeControlPlane,
    Harness,
    _free_port,
    build_harness,
    manifest_dict,
    release_doc,
)
from test_attachments import jpeg

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.mail import Mailer, MailSettings, external_recipients
from papaia_studio_gateway.web import CSRF_HEADER


class _Collect:
    def __init__(self) -> None:
        self.messages: list[Message] = []

    async def handle_DATA(self, server: Any, session: Any, envelope: Any) -> str:  # noqa: N802
        self.messages.append(message_from_bytes(envelope.content))
        return "250 OK"


def _certificate(directory: Path) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "relay.test")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = directory / "relay.pem", directory / "relay.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


@pytest.fixture
def relay(tmp_path: Path) -> Iterator[tuple[_Collect, MailSettings]]:
    cert, key = _certificate(tmp_path)
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(cert, key)
    handler = _Collect()
    port = _free_port()
    controller = Controller(
        handler,
        hostname="127.0.0.1",
        port=port,
        tls_context=context,
        require_starttls=True,
        server_hostname="127.0.0.1",
        ssl_context=None,
    )
    controller.start()
    try:
        yield (
            handler,
            MailSettings(
                enabled=True,
                host="127.0.0.1",
                port=port,
                sender="noreply@acme.example",
                ca_file=str(cert),
                timeout=5,
            ),
        )
    finally:
        controller.stop()


def _mail_manifest() -> dict[str, Any]:
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "egress", "channel": "mail", "targets": ["team", "partner"]}
    )
    manifest["spec"]["permissions"].append(
        {"kind": "media", "capture": ["photo"], "class": "internal"}
    )
    return manifest


@pytest.fixture
async def mail_harness(relay: tuple[_Collect, MailSettings]) -> AsyncIterator[Harness]:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=_mail_manifest()))
    cp.bundle["internal_mail_domains"] = ["acme.example"]
    cp.bundle["egress_targets"] = [
        {
            "channel": "mail",
            "target": "team",
            "recipients": ["leads@acme.example"],
            "max_per_hour": 2,
        },
        {"channel": "mail", "target": "partner", "recipients": ["desk@partner.example"]},
    ]
    h = build_harness(cp, egress_enabled=True, mail=relay[1])
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _send(target: str = "team", **payload: Any) -> dict[str, Any]:
    body = {"subject": "Mangel Halle 2", "text": "Bitte prüfen."} | payload
    return {"channel": "mail", "target": target, "payload": body}


def test_message_has_fixed_headers_and_footer() -> None:
    mailer = Mailer(MailSettings(enabled=True, host="relay", sender="noreply@acme.example"))
    message = mailer.build(
        recipients=["a@acme.example"],
        subject="Line\r\nBcc: injected@evil.example",
        text="Hallo",
        app_slug="defects",
        app_name="Mängel",
        version="r7",
    )
    assert message["Auto-Submitted"] == "auto-generated"
    assert message["X-Papaia-Studio-App"] == "defects"
    assert "\n" not in message["Subject"] and message["Bcc"] is None
    body = message.get_content()
    assert "Mängel (version r7)" in body
    assert message.get_content_type() == "text/plain"
    assert not Mailer(MailSettings(enabled=True, host="relay")).enabled


def test_external_recipients() -> None:
    assert external_recipients(
        ["a@acme.example", "b@Partner.example", "c@ACME.example."], ["acme.example"]
    ) == ["b@Partner.example"]


async def test_mail_is_delivered_over_starttls(
    mail_harness: Harness, relay: tuple[_Collect, MailSettings]
) -> None:
    await mail_harness.raise_label(DataClass.INTERNAL)
    response = (await mail_harness.rpc("egress.send", _send())).json()
    assert response == {"ok": True, "result": {"delivered": True, "recipients": 1}}
    (message,) = relay[0].messages
    assert message["To"] == "leads@acme.example"
    assert message["From"] == "noreply@acme.example"
    assert message["Auto-Submitted"] == "auto-generated"


async def test_mail_with_photo_attachment(
    mail_harness: Harness, relay: tuple[_Collect, MailSettings]
) -> None:
    from gateway_testkit import PUBLIC_URL, RELEASE_ID, SLUG  # noqa: PLC0415

    upload = await mail_harness.client.post(
        "/gw/v1/attachments",
        content=jpeg(),
        headers={
            CSRF_HEADER: mail_harness.csrf,
            "Origin": PUBLIC_URL,
            "Content-Type": "image/jpeg",
            "X-Papaia-Studio-App": SLUG,
            "X-Papaia-Studio-Version": RELEASE_ID,
        },
    )
    photo = upload.json()["id"]
    response = (await mail_harness.rpc("egress.send", _send(attachments=[photo]))).json()
    assert response["ok"] is True, response
    (message,) = relay[0].messages
    parts = [p for p in message.walk() if p.get_content_type() == "image/jpeg"]
    assert len(parts) == 1


async def test_external_recipients_get_at_most_the_external_class(
    mail_harness: Harness, relay: tuple[_Collect, MailSettings]
) -> None:
    await mail_harness.raise_label(DataClass.EMPLOYEE)
    response = (await mail_harness.rpc("egress.send", _send("partner"))).json()
    assert response["ok"] is False
    assert not relay[0].messages


async def test_special_data_never_goes_to_mail(mail_harness: Harness) -> None:
    await mail_harness.raise_label(DataClass.SPECIAL)
    response = (await mail_harness.rpc("egress.send", _send())).json()
    assert response["ok"] is False


async def test_hourly_limit_per_target(
    mail_harness: Harness, relay: tuple[_Collect, MailSettings]
) -> None:
    results = [(await mail_harness.rpc("egress.send", _send())).json() for _ in range(3)]
    assert [r["ok"] for r in results] == [True, True, False], results
    assert results[2]["error"]["code"] == "rate_limited"
    assert len(relay[0].messages) == 2


async def test_unknown_target_and_disabled_mail(control_plane: FakeControlPlane) -> None:
    control_plane.add_release(release_doc(manifest=_mail_manifest()))
    h = build_harness(control_plane, egress_enabled=True)
    try:
        await h.gateway.state.poll_once()
        await h.login()
        response = (await h.rpc("egress.send", _send())).json()
        assert response["ok"] is False
        assert "egress_mail_disabled" in response["error"]["reason_codes"]
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


async def test_relay_without_starttls_gets_nothing(tmp_path: Path) -> None:
    handler = _Collect()
    port = _free_port()
    controller = Controller(
        handler, hostname="127.0.0.1", port=port, server_hostname="127.0.0.1", ready_timeout=5
    )
    controller.start()
    try:
        mailer = Mailer(
            MailSettings(enabled=True, host="127.0.0.1", port=port, sender="n@acme.example")
        )
        message = mailer.build(
            recipients=["a@acme.example"],
            subject="s",
            text="t",
            app_slug="a",
            app_name="A",
            version="1",
        )
        from papaia_studio_gateway.mail import MailDeliveryError  # noqa: PLC0415

        with pytest.raises(MailDeliveryError):
            await mailer.send(message)
    finally:
        controller.stop()
    assert not handler.messages


async def test_a_fresh_frame_cannot_mail_a_high_class_export(
    mail_harness: Harness, relay: tuple[_Collect, MailSettings]
) -> None:
    """RT-02 (third review round): the export's label travels with the file.

    Frame A saw personal data and exported it. Frame B is a fresh iframe of the
    same app and session, so its own label is public; attaching A's export to a
    mail for an external partner must still be refused.
    """
    first = (await mail_harness.open_frame()).json()["frame"]
    await mail_harness.raise_label(DataClass.PERSONAL)
    exported = (
        await mail_harness.rpc("export.create", {"format": "csv", "rows": [{"customer": "x"}]})
    ).json()
    assert exported["ok"] is True, exported
    export_id = exported["result"]["export_id"]
    response = (
        await mail_harness.rpc(
            "egress.send", _send("partner", attachments=[export_id]), frame=first
        )
    ).json()
    assert response["ok"] is False, response
    assert response["error"]["code"] == "data_class"
    assert "ifc_egress_label" in response["error"]["reason_codes"]
    assert not relay[0].messages


async def test_an_export_mails_internally_with_its_label(
    mail_harness: Harness, relay: tuple[_Collect, MailSettings]
) -> None:
    """The same export may still go to an internal target that allows its class."""
    await mail_harness.raise_label(DataClass.INTERNAL)
    exported = (
        await mail_harness.rpc("export.create", {"format": "csv", "rows": [{"n": 1}]})
    ).json()
    export_id = exported["result"]["export_id"]
    fresh = (await mail_harness.open_frame()).json()["frame"]
    response = (
        await mail_harness.rpc("egress.send", _send(attachments=[export_id]), frame=fresh)
    ).json()
    assert response["ok"] is True, response
    assert len(relay[0].messages) == 1


async def test_another_app_cannot_attach_the_export(
    mail_harness: Harness, relay: tuple[_Collect, MailSettings]
) -> None:
    """An export id is bound to the app that created it, not only to the session."""
    import dataclasses  # noqa: PLC0415

    from papaia_studio_gateway.downloads import MemoryDownloadStore  # noqa: PLC0415

    exported = (
        await mail_harness.rpc("export.create", {"format": "csv", "rows": [{"n": 1}]})
    ).json()
    export_id = exported["result"]["export_id"]
    store = mail_harness.gateway.rpc._downloads  # noqa: SLF001 - test hook
    assert isinstance(store, MemoryDownloadStore)
    items = store._items  # noqa: SLF001 - test hook
    (key,) = items
    items[key] = dataclasses.replace(items[key], app_id="another-app")
    response = (await mail_harness.rpc("egress.send", _send(attachments=[export_id]))).json()
    assert response["ok"] is False, response
    assert response["error"]["reason_codes"] == ["attachment_unknown"]
    assert not relay[0].messages
