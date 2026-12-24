"""Kill list parsing, sources and the freshness rules of the monitor."""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import json
import ssl
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from papaia_studio_app_host.killlist import (
    MAX_DOCUMENT_BYTES,
    FileKillListSource,
    HttpKillListSource,
    KillList,
    KillListError,
    KillListMonitor,
    parse_kill_list,
)

DIGEST = "d" * 64


def test_parse_valid_document() -> None:
    killed = parse_kill_list(
        {"version": 7, "tenants": ["t1"], "releases": [{"tenant": "t2", "digest": DIGEST}]}
    )
    assert killed.version == 7
    assert killed.is_killed("t1", "e" * 64)
    assert killed.is_killed("t2", DIGEST)
    assert not killed.is_killed("t2", "e" * 64)


@pytest.mark.parametrize(
    "document",
    [
        [],
        {"version": -1},
        {"version": True},
        {"version": "1"},
        {"tenants": []},
        {"version": 1, "extra": 1},
        {"version": 1, "tenants": "t1"},
        {"version": 1, "tenants": ["bad tenant"]},
        {"version": 1, "tenants": [1]},
        {"version": 1, "releases": {}},
        {"version": 1, "releases": [{"tenant": "t"}]},
        {"version": 1, "releases": [{"tenant": "t", "digest": DIGEST, "x": 1}]},
        {"version": 1, "releases": [{"tenant": "t", "digest": "short"}]},
        {"version": 1, "releases": [{"tenant": "t", "digest": DIGEST.upper()}]},
        {"version": 1, "releases": [{"tenant": "../x", "digest": DIGEST}]},
        {"version": 1, "releases": ["t"]},
    ],
)
def test_parse_rejects_malformed(document: Any) -> None:
    with pytest.raises(KillListError):
        parse_kill_list(document)


def _http_source(handler: Any) -> HttpKillListSource:
    client = httpx.AsyncClient(
        base_url="https://control-plane.internal", transport=httpx.MockTransport(handler)
    )
    return HttpKillListSource(client)


async def test_http_source_refetches_only_on_version_change() -> None:
    seen: list[str] = []
    version = {"value": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/internal/v1/killswitch/version":
            return httpx.Response(200, json={"version": version["value"]})
        return httpx.Response(
            200,
            json={"version": version["value"], "tenants": [], "releases": []},
        )

    source = _http_source(handler)
    first = await source.fetch(None)
    assert first.version == 1
    same = await source.fetch(first)
    assert same is first
    version["value"] = 2
    second = await source.fetch(first)
    assert second.version == 2
    assert seen == [
        "/internal/v1/killswitch/version",
        "/internal/v1/killswitch/releases",
        "/internal/v1/killswitch/version",
        "/internal/v1/killswitch/version",
        "/internal/v1/killswitch/releases",
    ]
    await source.aclose()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(401),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=[1]),
        httpx.Response(200, json={"version": "x"}),
        httpx.Response(200, content=b"x" * (MAX_DOCUMENT_BYTES + 1)),
    ],
)
async def test_http_source_errors(response: httpx.Response) -> None:
    source = _http_source(lambda request: response)
    with pytest.raises(KillListError):
        await source.fetch(None)


async def test_http_source_sends_secret() -> None:
    source = HttpKillListSource.create(
        "https://cp.internal", secret="s3cret", mtls_cert=None, mtls_ca=None, timeout=1.0
    )
    assert source._client.headers["authorization"] == "Bearer s3cret"
    await source.aclose()
    anonymous = HttpKillListSource.create(
        "https://cp.internal", secret=None, mtls_cert=None, mtls_ca=None, timeout=1.0
    )
    assert "authorization" not in anonymous._client.headers
    await anonymous.aclose()


def _certificate(directory: Path, name: str) -> tuple[Path, Path]:
    """A self-signed certificate with the subject CN ``name``, valid for 127.0.0.1."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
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
    cert_path, key_path = directory / f"{name}.pem", directory / f"{name}.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


async def test_http_source_presents_the_client_certificate(tmp_path: Path) -> None:
    # Under mTLS the control plane tells the app-host by the subject CN of its
    # client certificate. The stand-in requires one and records the CN.
    server = _certificate(tmp_path, "papaia-studio-control-plane")
    client = _certificate(tmp_path, "papaia-studio-app-host")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(*server)
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(client[0])
    seen: list[str] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            peer = writer.get_extra_info("peercert") or {}
            seen.extend(
                value
                for rdn in peer.get("subject", ())
                for key, value in rdn
                if key == "commonName"
            )
            body = json.dumps(
                {"version": 3}
                if head.startswith(b"GET /internal/v1/killswitch/version ")
                else {"version": 3, "tenants": ["t1"], "releases": []}
            ).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n"
                + f"content-length: {len(body)}\r\nconnection: close\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        except (ssl.SSLError, ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    listener = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=context)
    port = listener.sockets[0].getsockname()[1]
    source = HttpKillListSource.create(
        f"https://127.0.0.1:{port}",
        secret=None,
        mtls_cert=(str(client[0]), str(client[1])),
        mtls_ca=str(server[0]),
        timeout=5.0,
    )
    try:
        killed = await source.fetch(None)
    finally:
        await source.aclose()
        listener.close()
    assert killed.tenants == {"t1"}
    assert seen == ["papaia-studio-app-host", "papaia-studio-app-host"]


async def test_file_source(tmp_path: Path) -> None:
    path = tmp_path / "kill.json"
    source = FileKillListSource(path)
    with pytest.raises(KillListError):
        await source.fetch(None)
    path.write_text(json.dumps({"version": 2, "tenants": ["t"], "releases": []}))
    assert (await source.fetch(None)).tenants == {"t"}
    path.write_text("{broken")
    with pytest.raises(KillListError):
        await source.fetch(None)
    await source.aclose()


class _Sequence:
    def __init__(self, *results: KillList | Exception) -> None:
        self.results = list(results)

    async def fetch(self, current: KillList | None) -> KillList:
        del current
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def aclose(self) -> None:
        return None


async def test_monitor_ignores_older_versions() -> None:
    now = [0.0]
    monitor = KillListMonitor(
        _Sequence(KillList(version=5), KillList(version=3), httpx.ConnectError("x")),
        clock=lambda: now[0],
    )
    assert not monitor.fresh()
    assert await monitor.refresh()
    assert await monitor.refresh()
    assert monitor.current == KillList(version=5)
    assert not await monitor.refresh()
    assert monitor.fresh()
    now[0] = 31.0
    assert not monitor.fresh()


def test_monitor_validates_intervals() -> None:
    source = _Sequence()
    with pytest.raises(ValueError, match="positive"):
        KillListMonitor(source, poll_interval=0)
    with pytest.raises(ValueError, match="at least"):
        KillListMonitor(source, poll_interval=5, max_staleness=1)
