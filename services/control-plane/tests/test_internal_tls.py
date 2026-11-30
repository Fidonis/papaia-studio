"""Internal TLS of the control plane: certificates from the suite PKI (ADR-0073)."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import ipaddress
import os
import signal
import socket
import ssl
from collections.abc import Awaitable, Callable, MutableMapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pydantic import SecretStr, ValidationError

from papaia_studio_control_plane.auth import check_internal_caller
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.hardening import security_findings
from papaia_studio_control_plane.settings import InternalAuthMode, Settings
from papaia_studio_core.internaltls import CLIENT_IDENTITY_HEADER, server_tls_options
from papaia_studio_core.security_profile import SecurityProfile
from papaia_studio_core.serving import DrainState, serve

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]


# -- a throwaway PKI in the layout of docs/contracts/platform-pki.md ---------


def _key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _ca(cn: str) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    key = _key()
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(cn))
        .issuer_name(_name(cn))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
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
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _leaf(
    ca: tuple[ec.EllipticCurvePrivateKey, x509.Certificate],
    cn: str,
    *,
    server: bool,
) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    ca_key, ca_cert = ca
    key = _key()
    now = dt.datetime.now(dt.UTC)
    usage = ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(cn))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
    )
    if server:
        builder = builder.add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName(cn),
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                ]
            ),
            critical=False,
        )
    return key, builder.sign(ca_key, hashes.SHA256())


def _write(
    directory: Path, stem: str, pair: tuple[ec.EllipticCurvePrivateKey, x509.Certificate]
) -> tuple[Path, Path]:
    key, cert = pair
    cert_path, key_path = directory / f"{stem}.crt", directory / f"{stem}.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    os.chmod(key_path, 0o400)
    return cert_path, key_path


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("pki")
    ca = _ca("papaia suite internal CA (test)")
    foreign = _ca("some other CA")
    (root / "ca.crt").write_bytes(ca[1].public_bytes(serialization.Encoding.PEM))
    paths: dict[str, Path] = {"ca": root / "ca.crt"}
    paths["tls.crt"], paths["tls.key"] = _write(
        root, "tls", _leaf(ca, "papaia-studio-control-plane", server=True)
    )
    paths["gateway.crt"], paths["gateway.key"] = _write(
        root, "gateway", _leaf(ca, "papaia-studio-gateway", server=False)
    )
    paths["foreign.crt"], paths["foreign.key"] = _write(
        root, "foreign", _leaf(foreign, "papaia-studio-gateway", server=False)
    )
    return paths


def _settings(**overrides: Any) -> Settings:
    key = base64.b64encode(b"k" * 32).decode()
    values: dict[str, Any] = {
        "database_url": SecretStr("postgresql+asyncpg://cp:pw@db/cp?ssl=verify-full"),
        "principal_issuer": "https://studio.example.test",
        "principal_jwks_url": "https://papaia-studio-gateway:8081/.well-known/jwks.json",
        "internal_secret": SecretStr("s" * 40),
        "trail_pseudonym_key": SecretStr(key),
        "trail_mapping_key": SecretStr(base64.b64encode(b"m" * 32).decode()),
        "attribute_signing_key": SecretStr(base64.b64encode(b"a" * 32).decode()),
        "data_encryption_key": SecretStr(base64.b64encode(b"d" * 32).decode()),
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[call-arg]


# -- settings and authentication -------------------------------------------


def test_empty_tls_settings_mean_off(pki: dict[str, Path]) -> None:
    """The add-on leaves the values empty while internal TLS is off."""
    del pki
    plain = _settings(internal_auth_mode="", tls_cert_file="", tls_key_file="", tls_ca_file=" ")
    assert plain.internal_auth_mode is InternalAuthMode.SECRET
    assert plain.tls_cert_file is None and plain.tls_ca_file is None


def test_mtls_needs_the_listener_files(pki: dict[str, Path]) -> None:
    with pytest.raises(ValidationError, match="tls_cert_file and tls_ca_file"):
        _settings(internal_auth_mode="mtls")
    with pytest.raises(ValidationError, match="set together"):
        _settings(tls_cert_file=pki["tls.crt"])
    with pytest.raises(ValidationError, match="own client certificate identity"):
        _settings(
            internal_auth_mode="mtls",
            tls_cert_file=pki["tls.crt"],
            tls_key_file=pki["tls.key"],
            tls_ca_file=pki["ca"],
            internal_app_host_mtls_identities="papaia-studio-gateway",
        )


def test_mtls_mode_authenticates_by_the_certificate_identity(pki: dict[str, Path]) -> None:
    settings = _settings(
        internal_auth_mode="mtls",
        tls_cert_file=pki["tls.crt"],
        tls_key_file=pki["tls.key"],
        tls_ca_file=pki["ca"],
    )
    gateway = {CLIENT_IDENTITY_HEADER: "papaia-studio-gateway"}
    app_host = {CLIENT_IDENTITY_HEADER: "papaia-studio-app-host"}
    check_internal_caller(settings, gateway, path="/internal/v1/policy-bundle")
    check_internal_caller(settings, app_host, path="/internal/v1/killswitch/releases")
    for headers, path in (
        (app_host, "/internal/v1/policy-bundle"),
        ({CLIENT_IDENTITY_HEADER: "someone-else"}, "/internal/v1/policy-bundle"),
        # The shared secret opens nothing in this mode.
        ({"authorization": "Bearer " + "s" * 40}, "/internal/v1/policy-bundle"),
        ({}, "/internal/v1/killswitch/releases"),
    ):
        with pytest.raises(ProblemError):
            check_internal_caller(settings, headers, path=path)


def test_kritis_refuses_a_database_url_without_verify_full(pki: dict[str, Path]) -> None:
    hardened = {
        "internal_auth_mode": "mtls",
        "tls_cert_file": pki["tls.crt"],
        "tls_key_file": pki["tls.key"],
        "tls_ca_file": pki["ca"],
        "security_profile": SecurityProfile.KRITIS,
    }
    assert security_findings(_settings(**hardened)) == []
    for url in (
        "postgresql+asyncpg://cp:pw@db/cp",
        "postgresql+asyncpg://cp:pw@db/cp?ssl=require",
    ):
        names = {f.setting for f in security_findings(_settings(**hardened, database_url=url))}
        assert names == {"PAPAIA_STUDIO_CP_DATABASE_URL"}, url


# -- the TLS listener -------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _echo_identity(scope: Scope, receive: Receive, send: Send) -> None:
    del receive
    if scope["type"] != "http":
        return
    values = [v for k, v in scope["headers"] if k == CLIENT_IDENTITY_HEADER.encode()]
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"|".join(values)})


def _client(pki: dict[str, Path], cert: str | None) -> httpx.AsyncClient:
    context = ssl.create_default_context(cafile=str(pki["ca"]))
    if cert is not None:
        context.load_cert_chain(pki[f"{cert}.crt"], pki[f"{cert}.key"])
    return httpx.AsyncClient(verify=context, timeout=5)


async def test_listener_passes_the_verified_identity_and_drops_forged_ones(
    pki: dict[str, Path],
) -> None:
    port = _free_port()
    task = asyncio.create_task(
        serve(
            _echo_identity,
            delay=0,
            shutdown_timeout=2,
            state=DrainState(),
            host="127.0.0.1",
            port=port,
            log_config=None,
            lifespan="off",
            **server_tls_options(pki["tls.crt"], pki["tls.key"], pki["ca"]),
        )
    )
    url = f"https://localhost:{port}/"
    forged = {CLIENT_IDENTITY_HEADER: "papaia-studio-gateway"}
    try:
        async with _client(pki, None) as anonymous:
            for _ in range(100):
                try:
                    response = await anonymous.get(url, headers=forged)
                    break
                except httpx.ConnectError:
                    await asyncio.sleep(0.02)
            # No certificate: served, but the forged identity is removed.
            assert response.status_code == 200  # noqa: PLR2004
            assert response.content == b""
        async with _client(pki, "gateway") as gateway:
            response = await gateway.get(url, headers={CLIENT_IDENTITY_HEADER: "x"})
            assert response.content == b"papaia-studio-gateway"
        async with _client(pki, "foreign") as foreign:
            with pytest.raises(httpx.HTTPError):
                await foreign.get(url)
        legacy = ssl.create_default_context(cafile=str(pki["ca"]))
        legacy.maximum_version = ssl.TLSVersion.TLSv1_2
        async with httpx.AsyncClient(verify=legacy, timeout=5) as old:
            with pytest.raises(httpx.ConnectError):
                await old.get(url)
    finally:
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(task, 5)
