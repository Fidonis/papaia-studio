"""Syslog over TLS with a private CA and a client certificate (ADR-0068)."""

from __future__ import annotations

import socket
import ssl
import threading
from pathlib import Path

from test_llm_tls import _certificate

from papaia_studio_core.tlsclient import ClientTls
from papaia_studio_gateway.audit import SyslogSink, build_sinks


def _tls_listener(
    server: tuple[Path, Path], client_ca: Path
) -> tuple[int, list[bytes], threading.Thread]:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(*server)
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(client_ca)
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(5)
    received: list[bytes] = []

    def serve() -> None:
        with listener:
            for _ in range(2):
                try:
                    raw, _ = listener.accept()
                except OSError:
                    return
                try:
                    with context.wrap_socket(raw, server_side=True) as conn:
                        conn.settimeout(5)
                        received.append(conn.recv(65536))
                except (ssl.SSLError, OSError):
                    received.append(b"")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return listener.getsockname()[1], received, thread


def test_syslog_tls_uses_the_private_ca_and_client_certificate(tmp_path: Path) -> None:
    server, client = _certificate(tmp_path, "siem"), _certificate(tmp_path, "gateway")
    port, received, thread = _tls_listener(server, client[0])
    tls = ClientTls(ca_file=server[0], client_cert=client[0], client_key=client[1])
    sink = SyslogSink(f"tcp+tls://127.0.0.1:{port}", hostname="gw1", tls=tls.context(strict=True))
    sink.emit("security", {"event": "csrf_failed"})
    sink.close()
    # Without the client certificate the SIEM refuses the link (the record is dropped).
    plain = SyslogSink(
        f"tcp+tls://127.0.0.1:{port}", hostname="gw1", tls=ClientTls(ca_file=server[0]).context()
    )
    plain.emit("security", {"event": "csrf_failed"})
    plain.close()
    thread.join(5)
    assert b"csrf_failed" in received[0] and b"papaia-studio-gateway" in received[0]
    assert b"csrf_failed" not in received[1]


def test_build_sinks_passes_the_context() -> None:
    context = ssl.create_default_context()
    sinks = build_sinks(syslog_target="tcp+tls://127.0.0.1:6514", otlp=None, tls=context)
    assert isinstance(sinks[1], SyslogSink)
    assert sinks[1]._tls is context  # noqa: SLF001
