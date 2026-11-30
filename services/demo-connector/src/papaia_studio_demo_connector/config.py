"""Configuration from ``PAPAIA_STUDIO_*`` environment variables.

The open (unauthenticated) mode exists only for local development and needs
two explicit switches, ``PAPAIA_STUDIO_DEMO_AUTH_MODE=open`` *and*
``PAPAIA_STUDIO_DEMO_DEV_MODE=true``, so that a single wrong variable cannot
expose tools without token checks.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit

from papaia_studio_core.presets import SPEC_K_MIN
from papaia_studio_demo_connector.data import DEFAULT_SEED

__all__ = ["AuthMode", "ConfigError", "Settings"]

_CONNECTOR_ID: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_AUDIENCE: Final = re.compile(r"^[\x21-\x7e]{1,256}$")
_HOST_PATTERN: Final = re.compile(r"^[A-Za-z0-9.\-\[\]:*]{1,255}$")


class ConfigError(ValueError):
    """The environment does not describe a safe configuration."""


class AuthMode(StrEnum):
    """How tool calls are authenticated."""

    GATEWAY_STS = "gateway_sts"
    OPEN = "open"


def _http_url(name: str, value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ConfigError(f"{name} must be an absolute http(s) URL")
    return value


def _int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}")
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated demo-connector settings."""

    auth_mode: AuthMode
    connector_id: str = "demo"
    audience: str = "demo"
    issuer: str | None = None
    jwks_url: str | None = None
    resource_url: str = "http://localhost:8090/mcp"
    seed: int = DEFAULT_SEED
    k_min: int = SPEC_K_MIN
    host: str = "0.0.0.0"  # noqa: S104 - container default; the network policy decides reach
    port: int = 8090
    allowed_hosts: tuple[str, ...] = ()
    log_level: str = "info"
    log_format: str = "json"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        """Build settings from an environment mapping (usually ``os.environ``)."""
        try:
            mode = AuthMode(env.get("PAPAIA_STUDIO_DEMO_AUTH_MODE", AuthMode.GATEWAY_STS.value))
        except ValueError as exc:
            raise ConfigError("PAPAIA_STUDIO_DEMO_AUTH_MODE must be gateway_sts or open") from exc
        dev_mode = env.get("PAPAIA_STUDIO_DEMO_DEV_MODE", "false").lower()
        if dev_mode not in {"true", "false"}:
            raise ConfigError("PAPAIA_STUDIO_DEMO_DEV_MODE must be true or false")
        if mode is AuthMode.OPEN and dev_mode != "true":
            raise ConfigError(
                "open mode disables all token checks; "
                "it also requires PAPAIA_STUDIO_DEMO_DEV_MODE=true"
            )
        issuer = env.get("PAPAIA_STUDIO_GATEWAY_ISSUER") or None
        jwks_url = env.get("PAPAIA_STUDIO_GATEWAY_JWKS_URL") or None
        if mode is AuthMode.GATEWAY_STS:
            if issuer is None:
                raise ConfigError("PAPAIA_STUDIO_GATEWAY_ISSUER is required in gateway_sts mode")
            _http_url("PAPAIA_STUDIO_GATEWAY_ISSUER", issuer)
            jwks_url = _http_url(
                "PAPAIA_STUDIO_GATEWAY_JWKS_URL",
                jwks_url or issuer.rstrip("/") + "/.well-known/jwks.json",
            )
        connector_id = env.get("PAPAIA_STUDIO_DEMO_CONNECTOR_ID", "demo")
        if not _CONNECTOR_ID.match(connector_id):
            raise ConfigError("PAPAIA_STUDIO_DEMO_CONNECTOR_ID is not a valid connector id")
        audience = env.get("PAPAIA_STUDIO_DEMO_AUDIENCE", connector_id)
        if not _AUDIENCE.match(audience):
            raise ConfigError("PAPAIA_STUDIO_DEMO_AUDIENCE must be printable ASCII without spaces")
        hosts = tuple(h.strip() for h in env.get("PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS", "").split(","))
        hosts = tuple(h for h in hosts if h)
        if not all(_HOST_PATTERN.match(h) for h in hosts):
            raise ConfigError(
                "PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS must be a comma-separated host list"
            )
        log_level = env.get("PAPAIA_STUDIO_LOG_LEVEL", "info").lower()
        if log_level not in {"debug", "info", "warning", "error"}:
            raise ConfigError("PAPAIA_STUDIO_LOG_LEVEL must be debug, info, warning or error")
        log_format = env.get("PAPAIA_STUDIO_LOG_FORMAT", "json").lower()
        if log_format not in {"json", "text"}:
            raise ConfigError("PAPAIA_STUDIO_LOG_FORMAT must be json or text")
        return cls(
            auth_mode=mode,
            connector_id=connector_id,
            audience=audience,
            issuer=issuer,
            jwks_url=jwks_url,
            resource_url=_http_url(
                "PAPAIA_STUDIO_DEMO_PUBLIC_URL",
                env.get("PAPAIA_STUDIO_DEMO_PUBLIC_URL", "http://localhost:8090/mcp"),
            ),
            seed=_int(env, "PAPAIA_STUDIO_DEMO_SEED", DEFAULT_SEED, 0, 2**63 - 1),
            # Presets may raise k but never lower it below the spec minimum.
            k_min=_int(env, "PAPAIA_STUDIO_MIN_GROUP_SIZE", SPEC_K_MIN, SPEC_K_MIN, 1000),
            host=env.get("PAPAIA_STUDIO_DEMO_HOST", "0.0.0.0"),  # noqa: S104
            port=_int(env, "PAPAIA_STUDIO_DEMO_PORT", 8090, 1, 65535),
            allowed_hosts=hosts,
            log_level=log_level,
            log_format=log_format,
        )
