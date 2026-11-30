"""Internal TLS of the papAIa add-on from the suite PKI (ADR-0073).

The Compose file is rendered twice, as Compose would: without ``PAPAIA_PKI_DIR``
(everything as before) and with it (TLS on every internal link). The rendered
environments are then handed to the services' own settings loaders, so the
test proves that the add-on passes the ``kritis`` start checks with the suite
PKI, not just that some strings changed.
"""

from __future__ import annotations

import base64
import shutil
import subprocess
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
            san = _openssl(
                "x509", "-in", str(directory / "tls.crt"), "-noout", "-ext", "subjectAltName"
            )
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


def _docker_reachable() -> bool:
    docker = shutil.which("docker")
    if docker is None:
        return False
    info = subprocess.run([docker, "info"], capture_output=True, check=False)  # noqa: S603
    return info.returncode == 0


@pytest.mark.skipif(
    not _docker_reachable(),
    reason="starts a throwaway PostgreSQL container; Docker is not reachable",
)
def test_postgres_with_the_tls_configuration_accepts_only_verified_tls(tmp_path: Path) -> None:
    """A throwaway PostgreSQL with the add-on's TLS files: verify-full works, plain is refused."""
    import psycopg  # noqa: PLC0415

    pki = tmp_path / "pki"
    subprocess.run(["bash", str(REPO / "scripts/dev-pki.sh"), str(pki)], check=True)  # noqa: S603, S607
    image = BASE_ENV.get(
        "PAPAIA_STUDIO_POSTGRES_IMAGE",
        "docker.io/library/postgres:16.16-alpine"
        "@sha256:1d5b02d3a9941fbd52437db4107f8c52d6297dac553ca1e5c299ebb3756b4857",
    )
    name = f"papaia-studio-tls-test-{uuid.uuid4().hex[:8]}"
    # The test copies the files into a tmpfs and hands them to uid 70, as the
    # suite PKI does on the host (bind-mount ownership differs per platform).
    script = (
        "cp /src/* /etc/papaia-studio/tls/ && chown 70:70 /etc/papaia-studio/tls/* "
        "&& chmod 0400 /etc/papaia-studio/tls/tls.key "
        "&& exec docker-entrypoint.sh postgres "
        "-c config_file=/etc/papaia-studio/postgres/postgresql-tls.conf"
    )
    run = [
        "docker", "run", "-d", "--rm", "--name", name,
        "-e", "POSTGRES_PASSWORD=pw", "-e", "PGDATA=/var/lib/postgresql/data/pgdata",
        "-v", f"{pki}/papaia-studio/papaia-studio-postgres:/src:ro",
        "-v", f"{ADDON_DIR}/postgres/conf:/etc/papaia-studio/postgres:ro",
        "--tmpfs", "/etc/papaia-studio/tls",
        "-p", "127.0.0.1::5432", "--entrypoint", "sh", image, "-c", script,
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


def test_contract_example_is_the_manifest_request() -> None:
    """docs/contracts/examples/platform-pki.request.example.yaml shows the real request."""
    example = REPO / "docs/contracts/examples/platform-pki.request.example.yaml"
    manifest = yaml.safe_load((ADDON_DIR / "papaia-app.yaml").read_text(encoding="utf-8"))
    assert yaml.safe_load(example.read_text(encoding="utf-8"))["pki"] == manifest["pki"]
    names = {entry["name"] for entry in manifest["pki"]["services"]}
    assert names == TLS_SERVICES - {"papaia-studio-migrate"}
