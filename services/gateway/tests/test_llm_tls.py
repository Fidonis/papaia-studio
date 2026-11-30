"""TLS towards the language-model backends: private CA, client certificate, TLS 1.3 (ADR-0068)."""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import ssl
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from papaia_studio_core.tlsclient import ClientTls
from papaia_studio_gateway.config import load_settings
from papaia_studio_gateway.hardening import security_findings

KEY = "A" * 43 + "="


def _certificate(directory: Path, name: str) -> tuple[Path, Path]:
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


@asynccontextmanager
async def _backend(
    server: tuple[Path, Path], client_ca: Path, *, max_version: ssl.TLSVersion | None = None
) -> AsyncIterator[str]:
    """A model backend that requires a client certificate and answers ``{}``."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(*server)
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(client_ca)
    if max_version is not None:
        context.maximum_version = max_version

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n"
                b"content-length: 2\r\nconnection: close\r\n\r\n{}"
            )
            await writer.drain()
        except (ssl.SSLError, ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    listener = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=context)
    port = listener.sockets[0].getsockname()[1]
    try:
        yield f"https://127.0.0.1:{port}/v1/chat/completions"
    finally:
        listener.close()


@pytest.fixture
def pki(tmp_path: Path) -> Callable[[str], tuple[Path, Path]]:
    return lambda name: _certificate(tmp_path, name)


async def _status(tls: ClientTls, url: str, *, strict: bool) -> int:
    async with httpx.AsyncClient(verify=tls.context(strict=strict)) as client:
        return (await client.post(url, json={})).status_code


async def test_private_ca_and_client_certificate(pki: Callable[[str], tuple[Path, Path]]) -> None:
    server, client = pki("llm"), pki("gateway")
    tls = ClientTls(ca_file=server[0], client_cert=client[0], client_key=client[1])
    async with _backend(server, client[0]) as url:
        assert await _status(tls, url, strict=True) == 200  # noqa: PLR2004
        # Without the client certificate the backend ends the handshake.
        with pytest.raises(httpx.TransportError):
            await _status(ClientTls(ca_file=server[0]), url, strict=False)
        with pytest.raises(httpx.ConnectError):
            await _status(ClientTls(), url, strict=False)


async def test_kritis_refuses_a_backend_without_tls_1_3(
    pki: Callable[[str], tuple[Path, Path]],
) -> None:
    server, client = pki("llm"), pki("gateway")
    tls = ClientTls(ca_file=server[0], client_cert=client[0], client_key=client[1])
    async with _backend(server, client[0], max_version=ssl.TLSVersion.TLSv1_2) as url:
        assert await _status(tls, url, strict=False) == 200  # noqa: PLR2004
        with pytest.raises(httpx.ConnectError):
            await _status(tls, url, strict=True)


def test_settings_validate_the_files_and_name_tls_1_2_under_kritis(
    pki: Callable[[str], tuple[Path, Path]], tmp_path: Path
) -> None:
    cert, key = pki("gateway")
    base = {
        "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com",
        "PAPAIA_STUDIO_OIDC_ISSUER": "https://idp.example.com/realms/acme",
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
        "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY,
        "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY,
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": "https://cp.internal",
    }
    settings = load_settings(
        base
        | {
            "PAPAIA_STUDIO_LLM_TLS_CLIENT_CERT": str(cert),
            "PAPAIA_STUDIO_LLM_TLS_CLIENT_KEY": str(key),
            "PAPAIA_STUDIO_LLM_TLS_MIN_VERSION": "1.2",
        }
    )
    assert settings.llm_tls.effective_min_version(strict=True) == "1.3"
    assert "PAPAIA_STUDIO_LLM_TLS_MIN_VERSION" in {f.setting for f in security_findings(settings)}
    with pytest.raises(ValueError, match="needs its key"):
        load_settings(base | {"PAPAIA_STUDIO_LLM_TLS_CLIENT_CERT": str(cert)})
    with pytest.raises(ValueError, match="readable file"):
        load_settings(base | {"PAPAIA_STUDIO_LLM_TLS_CA_FILE": str(tmp_path / "missing.pem")})
