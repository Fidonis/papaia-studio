"""Settings: open mode needs two switches, everything else fails early."""

from __future__ import annotations

import pytest

from papaia_studio_demo_connector.config import AuthMode, ConfigError, Settings

STS = {"PAPAIA_STUDIO_GATEWAY_ISSUER": "https://tools.example.com/gw"}


def test_sts_defaults() -> None:
    settings = Settings.from_env(STS)
    assert settings.auth_mode is AuthMode.GATEWAY_STS
    assert settings.jwks_url == "https://tools.example.com/gw/.well-known/jwks.json"
    assert settings.audience == "demo"
    assert settings.k_min == 5


def test_custom_values() -> None:
    settings = Settings.from_env(
        {
            **STS,
            "PAPAIA_STUDIO_GATEWAY_JWKS_URL": "http://gateway:8000/.well-known/jwks.json",
            "PAPAIA_STUDIO_DEMO_CONNECTOR_ID": "sandbox",
            "PAPAIA_STUDIO_DEMO_AUDIENCE": "urn:papaia-studio:connector:sandbox",
            "PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS": "demo-connector:8090, localhost:*",
            "PAPAIA_STUDIO_MIN_GROUP_SIZE": "10",
            "PAPAIA_STUDIO_DEMO_PORT": "9000",
        }
    )
    assert settings.connector_id == "sandbox"
    assert settings.audience == "urn:papaia-studio:connector:sandbox"
    assert settings.allowed_hosts == ("demo-connector:8090", "localhost:*")
    assert settings.k_min == 10
    assert settings.port == 9000


def test_open_mode_needs_dev_flag() -> None:
    with pytest.raises(ConfigError, match="DEV_MODE"):
        Settings.from_env({"PAPAIA_STUDIO_DEMO_AUTH_MODE": "open"})
    settings = Settings.from_env(
        {"PAPAIA_STUDIO_DEMO_AUTH_MODE": "open", "PAPAIA_STUDIO_DEMO_DEV_MODE": "true"}
    )
    assert settings.auth_mode is AuthMode.OPEN
    assert settings.issuer is None


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"PAPAIA_STUDIO_DEMO_AUTH_MODE": "none"},
        {"PAPAIA_STUDIO_DEMO_AUTH_MODE": "open", "PAPAIA_STUDIO_DEMO_DEV_MODE": "yes"},
        {"PAPAIA_STUDIO_GATEWAY_ISSUER": "gateway"},
        {**STS, "PAPAIA_STUDIO_GATEWAY_JWKS_URL": "file:///etc/jwks"},
        {**STS, "PAPAIA_STUDIO_DEMO_CONNECTOR_ID": "bad id"},
        {**STS, "PAPAIA_STUDIO_DEMO_AUDIENCE": "has space"},
        {**STS, "PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS": "a/b"},
        {**STS, "PAPAIA_STUDIO_MIN_GROUP_SIZE": "4"},
        {**STS, "PAPAIA_STUDIO_MIN_GROUP_SIZE": "five"},
        {**STS, "PAPAIA_STUDIO_DEMO_PORT": "0"},
        {**STS, "PAPAIA_STUDIO_DEMO_PUBLIC_URL": "demo"},
        {**STS, "PAPAIA_STUDIO_LOG_LEVEL": "loud"},
        {**STS, "PAPAIA_STUDIO_LOG_FORMAT": "xml"},
    ],
)
def test_invalid(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env(env)
