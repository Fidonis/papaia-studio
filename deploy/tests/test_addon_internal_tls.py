"""Internal TLS of the papAIa add-on from the suite PKI (ADR-0073).

The Compose file is rendered twice, as Compose would: without ``PAPAIA_PKI_DIR``
(everything as before) and with it (TLS on every internal link). The rendered
environments are then handed to the services' own settings loaders, so the
test proves that the add-on passes the ``kritis`` start checks with the suite
PKI, not just that some strings changed.
"""

from __future__ import annotations

import base64
import http.server
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml
from deploy_helpers import ADDON_DIR, interpolate

REPO = ADDON_DIR.parents[1]
TLS_MOUNT = "/etc/papaia-studio/tls"
PKI = "/srv/papaia/pki"
KEY = base64.b64encode(b"k" * 32).decode()

BASE_ENV = {
    "PAPAIA_CONFIG_DIR": "/srv/papaia/config",
    "OIDC_ISSUER": "https://id.example.test/realms/papaia",
    "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.test",
    "PAPAIA_STUDIO_USERCONTENT_URL": "https://example-apps.test",
    "PAPAIA_STUDIO_POSTGRES_PASSWORD": "pg",
    "PAPAIA_STUDIO_CONTROL_PLANE_DB_PASSWORD": "cp",
    "PAPAIA_STUDIO_GATEWAY_DB_PASSWORD": "gw",
    "PAPAIA_STUDIO_INTERNAL_SECRET": "i" * 40,
    "PAPAIA_STUDIO_APP_HOST_INTERNAL_SECRET": "a" * 40,
    "PAPAIA_STUDIO_OIDC_CLIENT_SECRET": "oidc",
    "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET": "builder",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY,
    "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY,
    "PAPAIA_STUDIO_TRAIL_PSEUDONYM_KEY": base64.b64encode(b"t" * 32).decode(),
    "PAPAIA_STUDIO_TRAIL_MAPPING_KEY": base64.b64encode(b"m" * 32).decode(),
    "PAPAIA_STUDIO_ATTRIBUTE_SIGNING_KEY": base64.b64encode(b"s" * 32).decode(),
    "PAPAIA_STUDIO_DATA_ENCRYPTION_KEY": base64.b64encode(b"d" * 32).decode(),
    "PAPAIA_STUDIO_LITELLM_API_KEY": "llm",
}
TLS_SERVICES = {
    "papaia-studio-gateway",
    "papaia-studio-control-plane",
    "papaia-studio-migrate",
    "papaia-studio-app-host",
    "papaia-studio-postgres",
}


CONTROL_PLANE = "papaia-studio-control-plane"
CP_TLS = ("PAPAIA_STUDIO_CP_TLS_CERT_FILE", "PAPAIA_STUDIO_CP_TLS_CA_FILE")


def _render(**extra: str) -> dict[str, Any]:
    text = (ADDON_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    rendered: dict[str, Any] = yaml.safe_load(interpolate(text, BASE_ENV | extra))
    services: dict[str, Any] = rendered["services"]
    return services


def _env(service: dict[str, Any]) -> dict[str, str]:
    return {k: "" if v is None else str(v) for k, v in service.get("environment", {}).items()}


def _tls_mounts(service: dict[str, Any]) -> list[tuple[str, str]]:
    found = []
    for volume in service.get("volumes", []):
        source, _, rest = str(volume).partition(":")
        target, _, mode = rest.partition(":")
        if target == TLS_MOUNT:
            found.append((source, mode))
    return found


@pytest.fixture(scope="module")
def plain() -> dict[str, Any]:
    return _render()


@pytest.fixture(scope="module")
def tls() -> dict[str, Any]:
    return _render(PAPAIA_PKI_DIR=PKI, PAPAIA_SECURITY_PROFILE="kritis")


def test_without_the_pki_nothing_changes(plain: dict[str, Any]) -> None:
    """No PKI: plain links and shared secrets, as before ADR-0073."""
    gateway, cp = _env(plain["papaia-studio-gateway"]), _env(plain["papaia-studio-control-plane"])
    app_host = _env(plain["papaia-studio-app-host"])
    assert gateway["PAPAIA_STUDIO_CONTROL_PLANE_URL"] == "http://papaia-studio-control-plane:8080"
    assert app_host["PAPAIA_STUDIO_CONTROL_PLANE_URL"] == "http://papaia-studio-control-plane:8080"
    assert gateway["PAPAIA_STUDIO_DATABASE_URL"].endswith("/papaia_studio")
    assert cp["PAPAIA_STUDIO_CP_DATABASE_URL"].endswith("/papaia_studio")
    assert cp["PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE"] == ""
    for env in (gateway, cp, app_host):
        assert not [k for k, v in env.items() if v.startswith(TLS_MOUNT)], env
    command = plain["papaia-studio-postgres"]["command"]
    assert command[-1] == "config_file=/etc/papaia-studio/postgres/postgresql.conf"


def test_certificates_are_mounted_read_only_per_service(tls: dict[str, Any]) -> None:
    """Each service sees only its own directory of the PKI, read-only; no CA key anywhere."""
    for name, service in tls.items():
        mounts = _tls_mounts(service)
        volumes = " ".join(str(v) for v in service.get("volumes", []))
        assert "ca.key" not in volumes and not any(
            str(v).split(":")[0].rstrip("/") == PKI for v in service.get("volumes", [])
        ), name
        if name not in TLS_SERVICES:
            assert mounts == [], name
            continue
        # The migration, a one-shot of the control plane, reads its CA bundle (database TLS).
        own = "papaia-studio-control-plane" if name == "papaia-studio-migrate" else name
        assert mounts == [(f"{PKI}/papaia-studio/{own}", "ro")], name


def test_every_internal_link_uses_tls(tls: dict[str, Any]) -> None:
    gateway, cp = _env(tls["papaia-studio-gateway"]), _env(tls["papaia-studio-control-plane"])
    app_host = _env(tls["papaia-studio-app-host"])
    assert gateway["PAPAIA_STUDIO_CONTROL_PLANE_URL"] == "https://papaia-studio-control-plane:8080"
    assert app_host["PAPAIA_STUDIO_CONTROL_PLANE_URL"] == "https://papaia-studio-control-plane:8080"
    assert cp["PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL"].startswith(
        "https://papaia-studio-gateway:8081/"
    )
    assert gateway["PAPAIA_STUDIO_DATABASE_URL"].endswith(
        "?sslmode=verify-full&sslrootcert=/etc/papaia-studio/tls/ca.crt"
    )
    assert cp["PAPAIA_STUDIO_CP_DATABASE_URL"].endswith("?ssl=verify-full")
    assert cp["PGSSLROOTCERT"] == f"{TLS_MOUNT}/ca.crt"
    assert cp["PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE"] == "mtls"
    for env in (gateway, app_host):
        assert env["PAPAIA_STUDIO_INTERNAL_MTLS_CERT"] == f"{TLS_MOUNT}/client.crt"
        assert env["PAPAIA_STUDIO_INTERNAL_MTLS_CA"] == f"{TLS_MOUNT}/ca.crt"
    command = tls["papaia-studio-postgres"]["command"]
    assert command[-1] == "config_file=/etc/papaia-studio/postgres/postgresql-tls.conf"
    conf = (ADDON_DIR / "postgres/conf/postgresql-tls.conf").read_text(encoding="utf-8")
    assert "ssl = on" in conf and "TLSv1.3" in conf and "pg_hba-tls.conf" in conf
    hba = (ADDON_DIR / "postgres/conf/pg_hba-tls.conf").read_text(encoding="utf-8")
    rules = [line.split()[0] for line in hba.splitlines() if line and not line.startswith("#")]
    assert set(rules) == {"local", "hostssl"}


def test_the_rendered_services_pass_kritis_with_the_pki(
    tls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The add-on's own configuration is accepted by every start check under kritis."""
    from papaia_studio_app_host.config import Settings as AppHostSettings  # noqa: PLC0415
    from papaia_studio_app_host.hardening import (  # noqa: PLC0415
        security_findings as app_host_findings,
    )
    from papaia_studio_control_plane.hardening import (  # noqa: PLC0415
        security_findings as cp_findings,
    )
    from papaia_studio_control_plane.settings import Settings as CpSettings  # noqa: PLC0415
    from papaia_studio_gateway.config import load_settings  # noqa: PLC0415
    from papaia_studio_gateway.hardening import (  # noqa: PLC0415
        security_findings as gateway_findings,
    )

    # The platform value reaches every service as its own profile setting.
    kritis = {"PAPAIA_SECURITY_PROFILE": "kritis"}
    assert _env(tls["papaia-studio-gateway"])["PAPAIA_STUDIO_SECURITY_PROFILE"] == "kritis"
    gateway = load_settings(_env(tls["papaia-studio-gateway"]) | kritis)
    tls_names = {
        "PAPAIA_STUDIO_CONTROL_PLANE_URL",
        "PAPAIA_STUDIO_INTERNAL_MTLS_CERT",
        "PAPAIA_STUDIO_DATABASE_URL",
        "PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT",
    }
    assert not {f.setting for f in gateway_findings(gateway)} & tls_names
    for key, value in (_env(tls["papaia-studio-control-plane"]) | kritis).items():
        monkeypatch.setenv(key, value)
    cp = CpSettings()  # type: ignore[call-arg]
    assert cp_findings(cp) == []
    app_host = AppHostSettings.from_env(_env(tls["papaia-studio-app-host"]) | kritis)
    names = {f.setting for f in app_host_findings(app_host)}
    assert not names & {"PAPAIA_STUDIO_CONTROL_PLANE_URL", "PAPAIA_STUDIO_INTERNAL_MTLS_CERT"}


def _subject_alt_names(cert: Path) -> str:
    """The subjectAltName line of ``cert``.

    Read from ``-text`` rather than ``-ext subjectAltName``: LibreSSL (the
    ``openssl`` of macOS) has no ``-ext``, and both print the extension the same
    way below its ``X509v3 Subject Alternative Name:`` heading.
    """
    lines = _openssl("x509", "-in", str(cert), "-noout", "-text").splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("X509v3 Subject Alternative Name"):
            return lines[index + 1].strip()
    return ""


def test_dev_pki_matches_the_manifest_request(tmp_path: Path) -> None:
    """scripts/dev-pki.sh issues what papaia-app.yaml asks the suite PKI for."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl is not installed")
    manifest = yaml.safe_load((ADDON_DIR / "papaia-app.yaml").read_text(encoding="utf-8"))
    requested = {entry["name"]: entry for entry in manifest["pki"]["services"]}
    pki = tmp_path / "pki"
    subprocess.run(["bash", str(REPO / "scripts/dev-pki.sh"), str(pki)], check=True)  # noqa: S603, S607
    assert not (pki / "ca.key").exists() and (tmp_path / "pki.ca" / "ca.key").exists()
    bundle = pki / "ca-bundle.crt"
    for name, entry in requested.items():
        directory = pki / "papaia-studio" / name
        expected = {"ca.crt", "generation"}
        if entry.get("server"):
            expected |= {"tls.crt", "tls.key"}
        if entry.get("client"):
            expected |= {"client.crt", "client.key"}
        assert {p.name for p in directory.iterdir()} == expected, name
        for key in directory.glob("*.key"):
            assert key.stat().st_mode & 0o777 == 0o400, key
        if entry.get("server"):
            _verify(bundle, directory / "tls.crt", "sslserver")
            san = _subject_alt_names(directory / "tls.crt")
            for dns in entry["server"]["dns"]:
                assert f"DNS:{dns}" in san, (name, dns)
        if entry.get("client"):
            _verify(bundle, directory / "client.crt", "sslclient")
            # RFC 2253 output is the same across OpenSSL releases ("CN=name").
            subject = _openssl(
                "x509", "-in", str(directory / "client.crt"), "-noout", "-subject",
                "-nameopt", "RFC2253",
            )  # fmt: skip
            assert subject.strip().endswith(f"CN={name}"), subject
    # Running it again renews the leaves and keeps the CA.
    before = (pki / "papaia-studio/papaia-studio-gateway/tls.crt").read_bytes()
    subprocess.run(["bash", str(REPO / "scripts/dev-pki.sh"), str(pki)], check=True)  # noqa: S603, S607
    assert (pki / "papaia-studio/papaia-studio-gateway/tls.crt").read_bytes() != before
    assert (pki / "papaia-studio/papaia-studio-gateway/generation").read_text().strip() == "2"
    assert bundle.read_bytes() == (tmp_path / "pki.ca" / "ca.crt").read_bytes()


def _openssl(*args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["openssl", *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _verify(bundle: Path, cert: Path, purpose: str) -> None:
    _openssl("verify", "-CAfile", str(bundle), "-purpose", purpose, str(cert))


def test_postgres_with_the_tls_configuration_accepts_only_verified_tls(
    tmp_path: Path, postgres_image: str
) -> None:
    """A throwaway PostgreSQL with the add-on's TLS files: verify-full works, plain is refused."""
    import psycopg  # noqa: PLC0415

    pki = tmp_path / "pki"
    subprocess.run(["bash", str(REPO / "scripts/dev-pki.sh"), str(pki)], check=True)  # noqa: S603, S607
    # Readable copies for uid 70: the key of the development PKI belongs to this account.
    source = tmp_path / "copies"
    source.mkdir()
    for path in (pki / "papaia-studio" / "papaia-studio-postgres").iterdir():
        copy = source / path.name
        copy.write_bytes(path.read_bytes())
        copy.chmod(0o644)
    source.chmod(0o755)
    name = f"papaia-studio-tls-test-{uuid.uuid4().hex[:8]}"
    # The server copies them into a tmpfs of its own, so that the key belongs to
    # uid 70, as the suite PKI does on the host (bind-mount ownership differs per platform).
    script = (
        "cp /src/* /etc/papaia-studio/tls/ "
        "&& chmod 0400 /etc/papaia-studio/tls/tls.key "
        "&& exec docker-entrypoint.sh postgres "
        "-c config_file=/etc/papaia-studio/postgres/postgresql-tls.conf"
    )
    run = [
        "docker", "run", "-d", "--rm", "--name", name,
        "-e", "POSTGRES_PASSWORD=pw", "-e", "PGDATA=/var/lib/postgresql/data/pgdata",
        "-v", f"{source}:/src:ro",
        "-v", f"{ADDON_DIR}/postgres/conf:/etc/papaia-studio/postgres:ro",
        "--tmpfs", "/etc/papaia-studio/tls:uid=70,gid=70,mode=0700",
        "-p", "127.0.0.1::5432", "--entrypoint", "sh", postgres_image, "-c", script,
    ]  # fmt: skip
    subprocess.run(run, check=True, capture_output=True)  # noqa: S603
    try:
        port = (
            subprocess.run(  # noqa: S603
                ["docker", "port", name, "5432/tcp"],  # noqa: S607
                check=True,
                capture_output=True,
                text=True,
            )
            .stdout.split(":")[-1]
            .strip()
        )
        verified = (
            f"host=localhost port={port} user=postgres password=pw dbname=postgres "
            f"sslmode=verify-full sslrootcert={pki / 'ca-bundle.crt'}"
        )
        deadline = time.monotonic() + 60
        while True:
            try:
                with psycopg.connect(verified, connect_timeout=3) as conn:
                    row = conn.execute(
                        "SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
                    ).fetchone()
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        assert row == (True, "TLSv1.3")
        plain = f"host=localhost port={port} user=postgres password=pw sslmode=disable"
        with pytest.raises(psycopg.OperationalError, match="no encryption|pg_hba"):
            psycopg.connect(plain, connect_timeout=3)
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)  # noqa: S603, S607


def _probe(service: dict[str, Any]) -> str:
    """The Python one-liner of a service's healthcheck (`CMD python -c ...`)."""
    test = [str(part) for part in service.get("healthcheck", {}).get("test", [])]
    return test[3] if test[:3] == ["CMD", "python", "-c"] else ""


def test_tls_healthchecks_check_a_name_of_the_certificate(tls: dict[str, Any]) -> None:
    """A healthcheck that speaks TLS verifies the certificate against a name the manifest
    asks the suite PKI for. The certificate names no other host, `localhost` included."""
    manifest = yaml.safe_load((ADDON_DIR / "papaia-app.yaml").read_text(encoding="utf-8"))
    dns = {
        entry["name"]: set(entry.get("server", {}).get("dns", []))
        for entry in manifest["pki"]["services"]
    }
    probing = [name for name, service in tls.items() if "ssl." in _probe(service)]
    assert CONTROL_PLANE in probing
    for name in probing:
        probe = _probe(tls[name])
        assert "localhost" not in probe, name
        assert "check_hostname" not in probe and "CERT_NONE" not in probe, name
        assert "server_hostname=" in probe, name
        assert set(re.findall(r"'([a-z0-9.-]+)'", probe)) & dns.get(name, set()), name


class _Ready(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - stdlib name
        self.send_response(200 if self.path == "/readyz" else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: Any) -> None:  # noqa: ANN401 - stdlib signature
        return


def _run_probe(probe: str, context: ssl.SSLContext | None, env: dict[str, str]) -> int:
    """Run the probe against a stand-in listener on 127.0.0.1 (a free port for 8080)."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Ready)
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    port = int(server.socket.getsockname()[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert probe.count("8080") == 2, probe
        clean = {k: v for k, v in os.environ.items() if k not in CP_TLS}
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-c", probe.replace("8080", str(port))],
            env=clean | env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return result.returncode
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl is not installed")
def test_control_plane_healthcheck_accepts_its_own_certificate_only(
    plain: dict[str, Any], tls: dict[str, Any], tmp_path: Path
) -> None:
    """The rendered probe passes against the certificate the manifest request yields
    (scripts/dev-pki.sh) and fails against the certificate of another service."""
    pki = tmp_path / "pki"
    subprocess.run(["bash", str(REPO / "scripts/dev-pki.sh"), str(pki)], check=True)  # noqa: S603, S607
    own = pki / "papaia-studio" / CONTROL_PLANE
    rendered = _env(tls[CONTROL_PLANE])
    env = {key: rendered[key].replace(TLS_MOUNT, str(own)) for key in CP_TLS}
    assert env == {
        "PAPAIA_STUDIO_CP_TLS_CERT_FILE": str(own / "tls.crt"),
        "PAPAIA_STUDIO_CP_TLS_CA_FILE": str(own / "ca.crt"),
    }
    for served, expected in ((CONTROL_PLANE, 0), ("papaia-studio-postgres", 1)):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        directory = pki / "papaia-studio" / served
        context.load_cert_chain(directory / "tls.crt", directory / "tls.key")
        assert _run_probe(_probe(tls[CONTROL_PLANE]), context, env) == expected, served
    # Without the PKI the same probe asks the listener in plain HTTP.
    without = {key: _env(plain[CONTROL_PLANE])[key] for key in CP_TLS}
    assert without == dict.fromkeys(CP_TLS, "")
    assert _run_probe(_probe(plain[CONTROL_PLANE]), None, without) == 0


def test_contract_example_is_the_manifest_request() -> None:
    """docs/contracts/examples/platform-pki.request.example.yaml shows the real request."""
    example = REPO / "docs/contracts/examples/platform-pki.request.example.yaml"
    manifest = yaml.safe_load((ADDON_DIR / "papaia-app.yaml").read_text(encoding="utf-8"))
    assert yaml.safe_load(example.read_text(encoding="utf-8"))["pki"] == manifest["pki"]
    names = {entry["name"] for entry in manifest["pki"]["services"]}
    assert names == TLS_SERVICES - {"papaia-studio-migrate"}
