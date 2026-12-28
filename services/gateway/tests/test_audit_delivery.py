"""Delivery of the gateway's audit outbox with the core's audit certificate (Studio #15; GV-01).

The gateway delivers ``gateway.audit_outbox`` to ``papaia-audit`` with the audit
client certificate the core issues for the source ``papaia-studio`` from the
ingest CA of papaia-audit, from the folder ``PAPAIA_STUDIO_AUDIT_CLIENT_DIR``
that papaia-studio-audit-init fills at every start of the add-on. The files are
read at each delivery: while they are missing or unusable the rows wait in the
outbox and the gateway runs on; once they are there the next attempt delivers.
The kit's writer runs here on a file outbox, the same code that drives the
gateway's outbox in PostgreSQL. The handshake tests run against a local TLS
server that stands in for the ingest and keeps its rule that a row's writer
names the source of the client certificate.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import http.server
import ipaddress
import json
import logging
import re
import shutil
import ssl
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from papaia_kit.audit.outbox import outbox_ddl
from papaia_kit.audit.transport import INGEST_URL, IngestError
from papaia_kit.audit.writer import DeliveryResult, FileAuditWriter
from test_release02_units import BASE_ENV

from papaia_studio_gateway import platform_audit
from papaia_studio_gateway.bootstrap import _audit_transport
from papaia_studio_gateway.config import ConfigError, Settings, load_settings
from papaia_studio_gateway.platform_audit import (
    AUDIT_CLIENT_FILES,
    AUDIT_SOURCE,
    CLIENT_MISSING,
    CLIENT_UNUSABLE,
    OUTBOX_MIGRATION,
    WRITER,
    AuditClientTransport,
    AuditTarget,
    PostgresAuditRecorder,
    operation_event,
)

KIT_LOG = "papaia_kit.audit.writer"
NOW = dt.datetime.now(dt.UTC)
DATABASE = "postgresql://gateway:secret@papaia-studio-postgres:5432/papaia_studio"


def _settings(folder: Path | None, **more: str) -> Settings:
    env = dict(BASE_ENV, PAPAIA_STUDIO_DATABASE_URL=DATABASE)
    if folder is not None:
        env["PAPAIA_STUDIO_AUDIT_CLIENT_DIR"] = str(folder)
    return load_settings(env | more)


def _row() -> dict[str, Any]:
    target = AuditTarget(
        catalog_id="paperless.documents", operation="add_tag", effect="write", azp="papaia-studio"
    )
    return operation_event(
        target=target,
        correlation_id="0b9e8d7c-6a5b-4c3d-9e2f-1a0b9c8d7e6f",
        sub="3f1a2b4c-5d6e-4f70-8a9b-0c1d2e3f4a5b",
        app_id="app-1",
        result="allowed",
        error_code=None,
        now=NOW,
    )


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


class Ca:
    """A throwaway stand-in for the core's ingest CA of papaia-audit."""

    def __init__(self, cn: str = "papaia-audit ingest CA") -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cert = (
            x509.CertificateBuilder()
            .subject_name(_name(cn))
            .issuer_name(_name(cn))
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - dt.timedelta(minutes=1))
            .not_valid_after(NOW + dt.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(self.key.public_key()), critical=False
            )
            .sign(self.key, hashes.SHA256())
        )
        self.pem = self.cert.public_bytes(serialization.Encoding.PEM)

    def leaf(self, cn: str, *, server: bool) -> tuple[bytes, bytes, int]:
        """Certificate and key (PEM) and the serial number; a server is named by its IP."""
        key = ec.generate_private_key(ec.SECP256R1())
        usage = ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH
        builder = (
            x509.CertificateBuilder()
            .subject_name(_name(cn))
            .issuer_name(self.cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - dt.timedelta(minutes=1))
            .not_valid_after(NOW + dt.timedelta(days=1))
            .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key()),
                critical=False,
            )
        )
        if server:
            address = x509.IPAddress(ipaddress.ip_address(cn))
            builder = builder.add_extension(x509.SubjectAlternativeName([address]), critical=False)
        cert = builder.sign(self.key, hashes.SHA256())
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        return cert.public_bytes(serialization.Encoding.PEM), pem, cert.serial_number


def _client_folder(folder: Path, ca: Ca, ca_file: Ca | None = None) -> int:
    """The three files as the core issues them for papaia-studio (the key 0600), put
    in place as a whole the way papaia-studio-audit-init does: a new folder renamed
    over the old one. Returns the serial number of the certificate."""
    cert, key, serial = ca.leaf(AUDIT_SOURCE, server=False)
    staged = folder.with_name(folder.name + ".new")
    staged.mkdir()
    (staged / "ca.crt").write_bytes((ca_file or ca).pem)
    (staged / "client.crt").write_bytes(cert)
    (staged / "client.key").write_bytes(key)
    (staged / "client.key").chmod(0o600)
    if folder.exists():
        shutil.rmtree(folder)
    staged.rename(folder)
    return serial


class Ingest:
    """A stand-in for the ingest of papaia-audit on 127.0.0.1: a server certificate
    of the ingest CA, a client certificate of that CA required. Like papaia-audit
    it stores a row only while the part of its writer before the first "/" is the
    source of the client certificate, and acknowledges the stored rows in order."""

    def __init__(self, ca: Ca, folder: Path) -> None:
        cert, key, _ = ca.leaf("127.0.0.1", server=True)
        folder.mkdir()
        (folder / "server.crt").write_bytes(cert)
        (folder / "server.key").write_bytes(key)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        # As papaia-audit: no protocol version below TLS 1.3.
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(folder / "server.crt", folder / "server.key")
        context.load_verify_locations(cadata=ca.pem.decode("ascii"))
        context.verify_mode = ssl.CERT_REQUIRED
        self.stored: list[dict[str, Any]] = []
        # (common name, serial number) of the client certificate of each call.
        self.clients: list[tuple[str, int]] = []
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.url = f"https://127.0.0.1:{self.server.server_address[1]}/v1/ingest"

    def _handler(self) -> type[http.server.BaseHTTPRequestHandler]:
        ingest = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
                peer: dict[str, Any] = dict(
                    cast(ssl.SSLSocket, self.connection).getpeercert() or {}
                )
                subject = {key: value for part in peer["subject"] for key, value in part}
                source = str(subject["commonName"])
                ingest.clients.append((source, int(peer["serialNumber"], 16)))
                body = self.rfile.read(int(self.headers["Content-Length"]))
                acknowledged = []
                for line in body.splitlines():
                    row = json.loads(line)
                    if str(row["writer"]).split("/", 1)[0] != source:
                        break
                    ingest.stored.append(row)
                    acknowledged.append(
                        {"source_seq": row["source_seq"], "seq": len(ingest.stored)}
                    )
                answer = json.dumps({"acknowledged": acknowledged}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *_args: Any) -> None:
                return None

        return Handler

    @contextmanager
    def running(self) -> Iterator[Ingest]:
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        try:
            yield self
        finally:
            self.server.shutdown()
            self.server.server_close()
            thread.join()


class _Blocking:
    """The kit's blocking writer drives the same transport through ``send_now``."""

    def __init__(self, transport: AuditClientTransport) -> None:
        self._transport = transport

    def send(self, body: bytes) -> bytes:
        return self._transport.send_now(body)


def _outbox(tmp_path: Path, transport: AuditClientTransport) -> FileAuditWriter:
    return FileAuditWriter(tmp_path / "outbox" / "audit.sqlite", _Blocking(transport))


def _pending(outbox: FileAuditWriter) -> int:
    return outbox.status().depth


# -- settings -----------------------------------------------------------------------------


def test_without_the_folder_nothing_is_delivered(caplog: pytest.LogCaptureFixture) -> None:
    settings = _settings(None)
    assert (settings.audit_client_dir, settings.audit_ingest_url) == (None, None)
    with caplog.at_level(logging.WARNING):
        assert _audit_transport(settings) is None
    assert "audit rows wait in the outbox" in caplog.text


def test_the_folder_brings_the_ingest_of_papaia_audit_by_default(tmp_path: Path) -> None:
    settings = _settings(tmp_path / "audit")
    assert settings.audit_client_dir == str(tmp_path / "audit")
    assert settings.audit_ingest_url == INGEST_URL == "https://papaia-audit:8443/v1/ingest"
    other = _settings(tmp_path, PAPAIA_STUDIO_AUDIT_INGEST_URL="https://audit.internal/v1/ingest")
    assert other.audit_ingest_url == "https://audit.internal/v1/ingest"


@pytest.mark.parametrize(
    ("more", "message"),
    [
        ({"PAPAIA_STUDIO_AUDIT_INGEST_URL": "http://papaia-audit:8443/v1/ingest"}, "INGEST_URL"),
        ({"PAPAIA_STUDIO_AUDIT_INGEST_URL": "https://u@papaia-audit/v1/ingest"}, "user info"),
        ({"PAPAIA_STUDIO_AUDIT_CLIENT_DIR": "audit/client"}, "AUDIT_CLIENT_DIR"),
    ],
)
def test_a_wrong_address_or_a_relative_folder_stops_the_start(
    tmp_path: Path, more: dict[str, str], message: str
) -> None:
    """A mistake of the setup, not a state that heals."""
    with pytest.raises(ConfigError, match=message):
        _settings(tmp_path, **more)


def test_the_folder_needs_the_database_and_the_address_the_folder() -> None:
    with pytest.raises(ConfigError, match="needs database_url"):
        load_settings(BASE_ENV | {"PAPAIA_STUDIO_AUDIT_CLIENT_DIR": "/run/audit/client"})
    with pytest.raises(ConfigError, match="needs audit_client_dir"):
        load_settings(
            BASE_ENV
            | {
                "PAPAIA_STUDIO_DATABASE_URL": DATABASE,
                "PAPAIA_STUDIO_AUDIT_INGEST_URL": INGEST_URL,
            }
        )


def test_the_ingest_address_is_checked_by_the_transport_too(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="https"):
        AuditClientTransport(tmp_path, "http://papaia-audit:8443/v1/ingest")
    with pytest.raises(ValueError, match="query"):
        AuditClientTransport(tmp_path, "https://papaia-audit:8443/v1/ingest#x")


# -- delivery -----------------------------------------------------------------------------


def test_without_the_certificate_the_gateway_starts_and_the_rows_wait(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    # The start reads the folder and names the missing files at once.
    transport = _audit_transport(_settings(tmp_path / "audit"))
    assert transport is not None
    assert "ca.crt, client.crt, client.key" in caplog.text
    outbox = _outbox(tmp_path, transport)
    outbox.record(_row())
    outbox.record(_row())
    for _ in range(2):
        result: DeliveryResult = outbox.deliver_once()
        assert (result.error, result.acknowledged) == ("tls", 0)
    assert _pending(outbox) == 2
    # The kit's line names the missing certificate at every attempt, the gateway's once.
    kit = [r.getMessage() for r in caplog.records if r.name == KIT_LOG]
    assert kit == ["audit delivery failed: tls (2 rows, kept, audit_client_missing)"] * 2
    assert caplog.text.count("audit client certificate of papaia-studio missing") == 1
    with pytest.raises(IngestError) as failed:
        asyncio.run(transport.send(b"{}\n"))
    assert (failed.value.reason, failed.value.detail) == ("tls", CLIENT_MISSING)


def test_unusable_files_hold_the_rows_and_never_show_their_content(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    folder = tmp_path / "audit"
    folder.mkdir()
    for name in AUDIT_CLIENT_FILES:
        (folder / name).write_text("not a certificate", encoding="ascii")
    transport = _audit_transport(_settings(folder))
    assert transport is not None
    assert transport.check() == CLIENT_UNUSABLE
    outbox = _outbox(tmp_path, transport)
    outbox.record(_row())
    assert outbox.deliver_once().error == "tls"
    assert _pending(outbox) == 1
    assert CLIENT_UNUSABLE in caplog.text
    assert "not a certificate" not in caplog.text


def test_a_certificate_that_arrives_after_the_start_delivers_the_waiting_rows(
    tmp_path: Path,
) -> None:
    """The core issues the certificate later and papaia-studio-audit-init copies it
    at the next start of the add-on, while the gateway keeps running: the next
    attempt reads the files."""
    ca = Ca()
    ingest = Ingest(ca, tmp_path / "server")
    folder = tmp_path / "audit"
    transport = _audit_transport(_settings(folder, PAPAIA_STUDIO_AUDIT_INGEST_URL=ingest.url))
    assert transport is not None
    outbox = _outbox(tmp_path, transport)
    outbox.record(_row())
    outbox.record(_row())
    with ingest.running():
        assert outbox.deliver_once().error == "tls"
        serial = _client_folder(folder, ca)
        assert transport.check() is None
        result = outbox.deliver_once()
    assert (result.error, result.sent, result.acknowledged) == (None, 2, 2)
    assert _pending(outbox) == 0
    # The source is the certificate's, and every row names it before its component.
    assert ingest.clients == [(AUDIT_SOURCE, serial)]
    assert [row["writer"] for row in ingest.stored] == [WRITER, WRITER]
    assert [row["source_seq"] for row in ingest.stored] == [1, 2]


def test_a_replaced_certificate_is_presented_without_a_restart(tmp_path: Path) -> None:
    """`audit cert` replaces the certificate; the old one stops working at
    papaia-audit, so the next delivery presents the new files."""
    ca = Ca()
    ingest = Ingest(ca, tmp_path / "server")
    folder = tmp_path / "audit"
    first = _client_folder(folder, ca)
    transport = AuditClientTransport(folder, ingest.url)
    outbox = _outbox(tmp_path, transport)
    outbox.record(_row())
    with ingest.running():
        assert outbox.deliver_once().acknowledged == 1
        second = _client_folder(folder, ca)
        outbox.record(_row())
        assert outbox.deliver_once().acknowledged == 1
    assert first != second
    assert ingest.clients == [(AUDIT_SOURCE, first), (AUDIT_SOURCE, second)]


def test_the_server_is_checked_against_the_ingest_ca_of_the_folder(tmp_path: Path) -> None:
    """A server whose certificate does not chain to `ca.crt` of the folder gets no
    row; the rows wait."""
    ca = Ca()
    ingest = Ingest(ca, tmp_path / "server")
    folder = tmp_path / "audit"
    _client_folder(folder, ca, ca_file=Ca("another CA"))
    transport = AuditClientTransport(folder, ingest.url)
    outbox = _outbox(tmp_path, transport)
    outbox.record(_row())
    with ingest.running():
        with pytest.raises(IngestError) as refused:
            transport.send_now(b"{}\n")
        result = outbox.deliver_once()
    assert refused.value.reason == "tls"
    assert result.error == "tls"
    assert _pending(outbox) == 1
    assert ingest.stored == []


def test_every_writer_of_the_gateway_names_the_audit_source() -> None:
    """papaia-audit stores a row only when the part of its writer before the first
    "/" is the source of the client certificate; one row of another writer would
    hold back every later one in the outbox."""
    assert WRITER.split("/", 1)[0] == AUDIT_SOURCE == "papaia-studio"
    package = Path(platform_audit.__file__).parent
    uses: list[str] = []
    for path in sorted(package.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        uses += re.findall(r'(?:"writer":|\bwriter=)\s*([^,\s)]+)', text)
    assert uses
    assert set(uses) == {"WRITER"}, uses


# -- the kit's writer without the option ``source`` ---------------------------------------


class _Refusing:
    """papaia-audit refuses the first row for good, as it does with an invalid one."""

    def __init__(self) -> None:
        self.calls = 0

    def send(self, body: bytes) -> bytes:
        self.calls += 1
        raise IngestError("rejected", "422", status=422, code="audit.invalid_submission")


def test_a_row_refused_for_good_still_holds_the_outbox(tmp_path: Path) -> None:
    """The gateway's writer sets no ``source``, so kit 0.4 quarantines nothing and needs
    none of its two new tables: the rows stay in order in the outbox, as before."""
    transport = _Refusing()
    outbox = FileAuditWriter(tmp_path / "audit.sqlite", transport)
    outbox.record(_row())
    outbox.record(_row())
    for _ in range(2):
        result = outbox.deliver_once()
        assert (result.acknowledged, result.quarantined) == (0, 0)
        assert result.error is not None
    status = outbox.status()
    assert (status.depth, status.quarantined, status.quarantine_waiting) == (2, 0, 0)
    assert transport.calls == 2


def test_the_writer_of_the_gateway_sets_no_source() -> None:
    recorder = PostgresAuditRecorder(cast(Any, object()))
    assert recorder._writer._core.source is None  # noqa: SLF001 - the option under test


def test_the_released_outbox_migration_never_changes() -> None:
    """Gateway migration 8 is the text released with it, whatever the vendored kit lists."""
    digest = hashlib.sha256(OUTBOX_MIGRATION.encode("utf-8")).hexdigest()
    assert digest == "9dfd033b890eb120119fc5be87a7cd82f157a2c966b3d8e22502066f9c64161e"
    # The tables the kit's writer uses without ``source`` are still those of the migration.
    kit = [s.replace("audit_outbox", "gateway.audit_outbox") for s in outbox_ddl("postgres")]
    needed = [s for s in kit if "_quarantine" not in s and "_breaker" not in s]
    assert ";\n".join(needed) == OUTBOX_MIGRATION
