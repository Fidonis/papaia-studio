"""Settings from the environment: fail at start-up, never at request time."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from papaia_studio_app_host.__main__ import build_app
from papaia_studio_app_host.config import ConfigError, Settings
from papaia_studio_app_host.killlist import FileKillListSource, HttpKillListSource

BASE = {"PAPAIA_STUDIO_SHELL_ORIGIN": "https://tools.example.com"}


def _env(**extra: str) -> dict[str, str]:
    env = dict(BASE)
    env.update(extra)
    return env


def test_minimal_http_configuration() -> None:
    settings = Settings.from_env(_env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp:8000"))
    assert settings.shell_origin == "https://tools.example.com"
    assert settings.poll_interval == 1.0
    assert settings.max_staleness == 30.0
    app = build_app(settings)
    assert isinstance(app._monitor.source, HttpKillListSource)


def test_file_source_configuration(tmp_path: Path) -> None:
    settings = Settings.from_env(
        _env(PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE=str(tmp_path / "k.json"))
    )
    assert isinstance(build_app(settings)._monitor.source, FileKillListSource)


def test_shell_origin_from_public_url() -> None:
    settings = Settings.from_env(
        {
            "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com/console/",
            "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp",
        }
    )
    assert settings.shell_origin == "https://tools.example.com"


def test_secret_from_file(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("abc\n")
    settings = Settings.from_env(
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp",
            PAPAIA_STUDIO_INTERNAL_SECRET_FILE=str(secret),
        )
    )
    assert settings.internal_secret == "abc"
    assert "abc" not in repr(settings)


def test_tenant_templates_file(tmp_path: Path) -> None:
    path = tmp_path / "csp.json"
    path.write_text(json.dumps({"acme": "img-src 'self'"}))
    settings = Settings.from_env(
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_CSP_TEMPLATES_FILE=str(path)
        )
    )
    assert settings.tenant_csp_templates == {"acme": "img-src 'self'"}


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp"},
        _env(),
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE="/k"
        ),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="file:///etc"),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_CSP_TEMPLATE="img-src *"),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_BUNDLE_STORAGE="ftp"),
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_KILLSWITCH_POLL_INTERVAL="0"
        ),
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_KILLSWITCH_POLL_INTERVAL="x"
        ),
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp",
            PAPAIA_STUDIO_KILLSWITCH_POLL_INTERVAL="10",
            PAPAIA_STUDIO_APP_HOST_KILLLIST_MAX_STALENESS="5",
        ),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_APP_HOST_PORT="70000"),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_APP_HOST_PORT="x"),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_LOG_LEVEL="trace"),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_LOG_FORMAT="xml"),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_INTERNAL_MTLS_CERT="/c"),
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp",
            PAPAIA_STUDIO_INTERNAL_SECRET="a",
            PAPAIA_STUDIO_INTERNAL_SECRET_FILE="/f",
        ),
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_INTERNAL_SECRET_FILE="/nope"
        ),
        _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_CSP_TEMPLATES_FILE="/nope"),
        {
            "PAPAIA_STUDIO_SHELL_ORIGIN": "http://tools.example.com",
            "PAPAIA_STUDIO_CONTROL_PLANE_URL": "x",
        },
    ],
)
def test_invalid_configurations(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env(env)


@pytest.mark.parametrize(
    "content",
    [
        b"[]",
        b"{bad",
        json.dumps({"bad tenant": "img-src 'self'"}).encode(),
        b"x" * (1024 * 1024 + 1),
    ],
)
def test_invalid_tenant_templates(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "csp.json"
    path.write_bytes(content)
    with pytest.raises(ConfigError):
        Settings.from_env(
            _env(
                PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp",
                PAPAIA_STUDIO_CSP_TEMPLATES_FILE=str(path),
            )
        )


def test_s3_storage_is_explicitly_deferred() -> None:
    with pytest.raises(NotImplementedError, match="s3"):
        Settings.from_env(
            _env(PAPAIA_STUDIO_CONTROL_PLANE_URL="http://cp", PAPAIA_STUDIO_BUNDLE_STORAGE="s3")
        )


def test_kritis_findings_of_a_hardened_and_a_weak_app_host() -> None:
    from papaia_studio_app_host.hardening import security_findings  # noqa: PLC0415

    hardened = Settings.from_env(
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="https://cp.internal",
            PAPAIA_STUDIO_INTERNAL_MTLS_CERT="/run/c.pem",
            PAPAIA_STUDIO_INTERNAL_MTLS_KEY="/run/c.key",
        )
    )
    assert security_findings(hardened) == []
    weak = Settings.from_env(
        _env(
            PAPAIA_STUDIO_CONTROL_PLANE_URL="https://cp.internal",
            PAPAIA_STUDIO_INTERNAL_MTLS_CERT="/run/c.pem",
            PAPAIA_STUDIO_INTERNAL_MTLS_KEY="/run/c.key",
            PAPAIA_STUDIO_CSP_TEMPLATE="default-src 'none'; script-src 'self'",
        )
    )
    assert [f.setting for f in security_findings(weak)] == ["PAPAIA_STUDIO_CSP_TEMPLATE"]


@pytest.mark.parametrize("origin", ["http://localhost:8080", "http://studio.localhost"])
def test_kritis_refuses_a_plain_http_shell_origin(origin: str) -> None:
    """Plain ``http`` on loopback is for development; ``kritis`` refuses it (STUDIO-011)."""
    from papaia_studio_app_host.hardening import security_findings  # noqa: PLC0415

    settings = Settings.from_env(
        _env(
            PAPAIA_STUDIO_SHELL_ORIGIN=origin,
            PAPAIA_STUDIO_CONTROL_PLANE_URL="https://cp.internal",
            PAPAIA_STUDIO_INTERNAL_MTLS_CERT="/run/c.pem",
            PAPAIA_STUDIO_INTERNAL_MTLS_KEY="/run/c.key",
        )
    )
    assert settings.shell_origin == origin
    assert [f.setting for f in security_findings(settings)] == ["PAPAIA_STUDIO_SHELL_ORIGIN"]
