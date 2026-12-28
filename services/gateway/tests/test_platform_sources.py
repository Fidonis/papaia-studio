"""Connectors from the platform services catalogue: policy engine and TLS trust (ADR-0070)."""

from __future__ import annotations

import asyncio
import datetime as dt
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from gateway_testkit import build_mcp_server, bundle_doc
from mcp.server.transport_security import TransportSecuritySettings

from papaia_studio_gateway.controlplane import PolicyBundle
from papaia_studio_gateway.mcp_client import (
    McpConnectorClient,
    McpError,
    _UsualRoots,
    platform_http,
    tool_schema_hash,
)

CORE_ORIGIN = "platform:core:rag/qdrant.collections@0.5.0"


def test_origin_and_missing_source_reach_the_catalog() -> None:
    doc = bundle_doc()
    doc["connectors"][0]["origin"] = "platform:paperless/paperless.docs@2.1.0"
    doc["connectors"][0]["source_missing"] = True
    catalog = PolicyBundle.model_validate(doc).catalog()
    entry = catalog.connectors[doc["connectors"][0]["id"]]
    assert entry.origin == "platform:paperless/paperless.docs@2.1.0"
    assert entry.source_missing is True


def test_connectors_without_origin_are_unchanged() -> None:
    doc = bundle_doc()
    entry = PolicyBundle.model_validate(doc).catalog().connectors[doc["connectors"][0]["id"]]
    assert entry.origin is None and entry.source_missing is False


def test_a_missing_core_source_keeps_its_origin() -> None:
    doc = bundle_doc()
    doc["connectors"][0]["origin"] = CORE_ORIGIN
    doc["connectors"][0]["source_missing"] = True
    entry = PolicyBundle.model_validate(doc).catalog().connectors[doc["connectors"][0]["id"]]
    assert entry.origin == CORE_ORIGIN
    assert entry.source_missing is True


# -- whom a connector's TLS trusts --------------------------------------------------------


class _Ca:
    """A throw-away CA that issues server certificates for one DNS name."""

    def __init__(self, directory: Path, name: str) -> None:
        self._directory, self._name = directory, name
        self._key = ec.generate_private_key(ec.SECP256R1())
        self._subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        self.path = directory / f"{name}.crt"
        cert = self._builder(self._subject, self._key).add_extension(
            x509.BasicConstraints(ca=True, path_length=0), critical=True
        )
        cert = cert.add_extension(
            x509.SubjectKeyIdentifier.from_public_key(self._key.public_key()), critical=False
        ).add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        signed = cert.sign(self._key, hashes.SHA256())
        self.path.write_bytes(signed.public_bytes(serialization.Encoding.PEM))

    def _builder(
        self, subject: x509.Name, key: ec.EllipticCurvePrivateKey
    ) -> x509.CertificateBuilder:
        now = dt.datetime.now(dt.UTC)
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self._subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(hours=1))
        )

    def issue(self, dns: str) -> tuple[Path, Path]:
        """Certificate and key of a server called ``dns``."""
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, dns)])
        cert = (
            self._builder(subject, key)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(dns)]), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self._key.public_key()),
                critical=False,
            )
            .sign(self._key, hashes.SHA256())
        )
        cert_path = self._directory / f"{self._name}-{dns}.pem"
        key_path = self._directory / f"{self._name}-{dns}.key"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        return cert_path, key_path


@asynccontextmanager
async def _tls_source(certificate: tuple[Path, Path]) -> AsyncIterator[tuple[int, str]]:
    """The test MCP server behind TLS on a local port: port and pin of its tool."""
    server = build_mcp_server()
    pin = next(
        tool_schema_hash(t.model_dump(by_alias=True, mode="json"))
        for t in await server.list_tools()
        if t.name == "search_documents"
    )
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    running = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            log_level="critical",
            ssl_certfile=str(certificate[0]),
            ssl_keyfile=str(certificate[1]),
        )
    )
    task = asyncio.create_task(running.serve())
    try:
        while not running.started:
            assert not task.done(), "the TLS server did not start"
            await asyncio.sleep(0.01)
        yield running.servers[0].sockets[0].getsockname()[1], pin
    finally:
        running.should_exit = True
        await task


async def _rows(
    client: McpConnectorClient, port: int, pin: str, origin: str | None, host: str = "localhost"
) -> int:
    result = await client.call(
        url=f"https://{host}:{port}/mcp",
        headers={},
        timeout_seconds=5,
        tool="search_documents",
        arguments={"query": "x"},
        pinned_hash=pin,
        max_rows=None,
        origin=origin,
    )
    return len(result.payload["rows"])


async def test_only_platform_connectors_trust_the_platform_ca(tmp_path: Path) -> None:
    ca = _Ca(tmp_path, "platform-ca")
    client = McpConnectorClient(platform_http_factory=platform_http(str(ca.path)))
    async with _tls_source(ca.issue("localhost")) as (port, pin):
        assert await _rows(client, port, pin, CORE_ORIGIN) == 10
        assert await _rows(client, port, pin, "platform:paperless/paperless.documents@0.2.0") == 10
        # Registered by hand, or an origin that is none: the usual roots only.
        for origin in (None, "", "registry:x", "platform:Core/x"):
            with pytest.raises(McpError):
                await _rows(client, port, pin, origin)


async def test_a_certificate_for_another_name_or_of_another_ca_is_refused(tmp_path: Path) -> None:
    ca, foreign = _Ca(tmp_path, "platform-ca"), _Ca(tmp_path, "foreign-ca")
    client = McpConnectorClient(platform_http_factory=platform_http(str(ca.path)))
    async with _tls_source(ca.issue("other-service")) as (port, pin):
        for origin in (CORE_ORIGIN, None):
            with pytest.raises(McpError):
                await _rows(client, port, pin, origin)
    async with _tls_source(ca.issue("localhost")) as (port, pin):
        with pytest.raises(McpError):
            await _rows(client, port, pin, CORE_ORIGIN, host="127.0.0.1")
    async with _tls_source(foreign.issue("localhost")) as (port, pin):
        with pytest.raises(McpError):
            await _rows(client, port, pin, CORE_ORIGIN)


async def test_a_missing_or_broken_ca_file_changes_nothing_and_a_renewed_one_counts(
    tmp_path: Path,
) -> None:
    assert platform_http(None) is None
    assert platform_http("") is None
    path = tmp_path / "ca.crt"
    client = McpConnectorClient(platform_http_factory=platform_http(str(path)))
    ca = _Ca(tmp_path, "platform-ca")
    async with _tls_source(ca.issue("localhost")) as (port, pin):
        with pytest.raises(McpError):
            await _rows(client, port, pin, CORE_ORIGIN)
        path.write_text("not a certificate", encoding="utf-8")
        with pytest.raises(McpError):
            await _rows(client, port, pin, CORE_ORIGIN)
        path.write_bytes(ca.path.read_bytes())
        assert await _rows(client, port, pin, CORE_ORIGIN) == 10


def test_the_usual_roots_are_read_once_a_minute_and_not_per_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads: list[ssl.SSLContext] = []
    create = httpx2.create_ssl_context

    def counted() -> ssl.SSLContext:
        reads.append(create())
        return reads[-1]

    monkeypatch.setattr(httpx2, "create_ssl_context", counted)
    now = [0.0]
    roots = _UsualRoots(monotonic=lambda: now[0])
    first = roots.context()
    now[0] = 59.0
    assert roots.context() is first
    assert first.verify_mode is ssl.CERT_REQUIRED
    assert first.check_hostname
    now[0] = 60.0
    assert roots.context() is not first
    assert len(reads) == 2
