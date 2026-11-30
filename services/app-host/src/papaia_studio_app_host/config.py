"""Configuration from ``PAPAIA_STUDIO_*`` environment variables.

All validation happens here, at start-up, so that a misconfiguration stops
the process instead of weakening responses at request time. Secrets may be
passed as ``<NAME>_FILE`` (see docs/operations/configuration.md).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Final
from urllib.parse import urlsplit

from papaia_studio_app_host.csp import DEFAULT_TEMPLATE, CspError, build_policy, validate_origin
from papaia_studio_app_host.store import DEFAULT_MAX_FILE_BYTES

__all__ = ["ConfigError", "Settings"]

_TENANT: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_MAX_TEMPLATES_FILE_BYTES: Final = 1024 * 1024
_LOG_LEVELS: Final = frozenset({"debug", "info", "warning", "error"})


class ConfigError(ValueError):
    """The environment does not describe a safe configuration."""


def _value(env: Mapping[str, str], name: str) -> str | None:
    """Read ``name`` or ``name_FILE``; giving both is ambiguous and rejected."""
    direct = env.get(name)
    file_name = env.get(f"{name}_FILE")
    if direct and file_name:
        raise ConfigError(f"set either {name} or {name}_FILE, not both")
    if file_name:
        try:
            return Path(file_name).read_text(encoding="utf-8").strip() or None
        except OSError as exc:
            raise ConfigError(f"{name}_FILE is not readable") from exc
    return direct.strip() if direct and direct.strip() else None


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number") from exc
    if not value > 0:
        raise ConfigError(f"{name} must be positive")
    return value


def _int(env: Mapping[str, str], name: str, default: int, *, maximum: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not 0 < value <= maximum:
        raise ConfigError(f"{name} must be between 1 and {maximum}")
    return value


def _bool(env: Mapping[str, str], name: str) -> bool:
    raw = (env.get(name) or "false").strip().lower()
    if raw not in {"true", "false", "1", "0"}:
        raise ConfigError(f"{name} must be true or false")
    return raw in {"true", "1"}


def _shell_origin(env: Mapping[str, str]) -> str:
    raw = env.get("PAPAIA_STUDIO_SHELL_ORIGIN") or env.get("PAPAIA_STUDIO_PUBLIC_URL")
    if not raw:
        raise ConfigError("PAPAIA_STUDIO_SHELL_ORIGIN or PAPAIA_STUDIO_PUBLIC_URL is required")
    parts = urlsplit(raw)
    # PAPAIA_STUDIO_PUBLIC_URL may carry a path; frame-ancestors needs the origin.
    origin = f"{parts.scheme}://{parts.netloc}"
    try:
        return validate_origin(origin)
    except CspError as exc:
        raise ConfigError(f"invalid shell origin: {exc}") from exc


def _tenant_templates(env: Mapping[str, str]) -> Mapping[str, str]:
    path = env.get("PAPAIA_STUDIO_CSP_TEMPLATES_FILE")
    if not path:
        return MappingProxyType({})
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise ConfigError("PAPAIA_STUDIO_CSP_TEMPLATES_FILE is not readable") from exc
    if len(raw) > _MAX_TEMPLATES_FILE_BYTES:
        raise ConfigError("PAPAIA_STUDIO_CSP_TEMPLATES_FILE is too large")
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError("PAPAIA_STUDIO_CSP_TEMPLATES_FILE is not valid JSON") from exc
    if not isinstance(data, dict) or not all(
        isinstance(k, str) and _TENANT.match(k) and isinstance(v, str) for k, v in data.items()
    ):
        raise ConfigError(
            "PAPAIA_STUDIO_CSP_TEMPLATES_FILE must map tenant ids to template strings"
        )
    return MappingProxyType(dict(data))


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated app-host settings."""

    bundle_path: Path
    shell_origin: str
    csp_template: str = DEFAULT_TEMPLATE
    tenant_csp_templates: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    control_plane_url: str | None = None
    internal_secret: str | None = field(default=None, repr=False)
    mtls_cert: tuple[str, str] | None = None
    mtls_ca: str | None = None
    killlist_file: Path | None = None
    poll_interval: float = 1.0
    max_staleness: float = 30.0
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    host: str = "0.0.0.0"  # noqa: S104 - container default; the network policy decides reach
    port: int = 8080
    log_level: str = "info"
    log_format: str = "json"
    #: Serve app documents to requests without ``Sec-Fetch-Dest`` (old
    #: browsers, tests with plain HTTP clients). Off by default: every
    #: supported browser sends fetch metadata over HTTPS.
    allow_missing_fetch_metadata: bool = False
    #: Bearer token that reads ``/metrics`` (ADR-0069); unset, ``/metrics`` answers 404.
    metrics_token: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if (self.control_plane_url is None) == (self.killlist_file is None):
            raise ConfigError(
                "configure exactly one kill list source: PAPAIA_STUDIO_CONTROL_PLANE_URL "
                "or PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE"
            )
        if self.max_staleness < self.poll_interval:
            raise ConfigError("kill list staleness bound must be at least the poll interval")
        # Validate every template now; the app builds the same policies again.
        try:
            build_policy(self.csp_template, self.shell_origin)
            for template in self.tenant_csp_templates.values():
                build_policy(template, self.shell_origin)
        except CspError as exc:
            raise ConfigError(f"invalid CSP template: {exc}") from exc

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        """Build settings from an environment mapping (usually ``os.environ``)."""
        storage = env.get("PAPAIA_STUDIO_BUNDLE_STORAGE", "filesystem")
        if storage == "s3":
            raise NotImplementedError(
                "PAPAIA_STUDIO_BUNDLE_STORAGE=s3 is not implemented in the app-host yet; "
                "use the filesystem store (shared volume)"
            )
        if storage != "filesystem":
            raise ConfigError("PAPAIA_STUDIO_BUNDLE_STORAGE must be 'filesystem' or 's3'")
        control_plane = env.get("PAPAIA_STUDIO_CONTROL_PLANE_URL") or None
        if control_plane is not None:
            scheme = urlsplit(control_plane).scheme
            if scheme not in {"http", "https"}:
                raise ConfigError("PAPAIA_STUDIO_CONTROL_PLANE_URL must be an http(s) URL")
        cert = env.get("PAPAIA_STUDIO_INTERNAL_MTLS_CERT")
        key = env.get("PAPAIA_STUDIO_INTERNAL_MTLS_KEY")
        if bool(cert) != bool(key):
            raise ConfigError("PAPAIA_STUDIO_INTERNAL_MTLS_CERT and _KEY must be set together")
        log_level = env.get("PAPAIA_STUDIO_LOG_LEVEL", "info").lower()
        if log_level not in _LOG_LEVELS:
            raise ConfigError("PAPAIA_STUDIO_LOG_LEVEL must be debug, info, warning or error")
        log_format = env.get("PAPAIA_STUDIO_LOG_FORMAT", "json").lower()
        if log_format not in {"json", "text"}:
            raise ConfigError("PAPAIA_STUDIO_LOG_FORMAT must be json or text")
        killlist_file = env.get("PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE")
        return cls(
            bundle_path=Path(
                env.get("PAPAIA_STUDIO_BUNDLE_PATH", "/var/lib/papaia-studio/bundles")
            ),
            shell_origin=_shell_origin(env),
            csp_template=env.get("PAPAIA_STUDIO_CSP_TEMPLATE") or DEFAULT_TEMPLATE,
            tenant_csp_templates=_tenant_templates(env),
            control_plane_url=control_plane,
            internal_secret=_value(env, "PAPAIA_STUDIO_INTERNAL_SECRET"),
            mtls_cert=(cert, key) if cert and key else None,
            mtls_ca=env.get("PAPAIA_STUDIO_INTERNAL_MTLS_CA") or None,
            killlist_file=Path(killlist_file) if killlist_file else None,
            poll_interval=_float(env, "PAPAIA_STUDIO_KILLSWITCH_POLL_INTERVAL", 1.0),
            max_staleness=_float(env, "PAPAIA_STUDIO_APP_HOST_KILLLIST_MAX_STALENESS", 30.0),
            max_file_bytes=_int(
                env,
                "PAPAIA_STUDIO_APP_HOST_MAX_FILE_BYTES",
                DEFAULT_MAX_FILE_BYTES,
                maximum=100 * 1024 * 1024,
            ),
            host=env.get("PAPAIA_STUDIO_APP_HOST_HOST", "0.0.0.0"),  # noqa: S104
            port=_int(env, "PAPAIA_STUDIO_APP_HOST_PORT", 8080, maximum=65535),
            log_level=log_level,
            log_format=log_format,
            allow_missing_fetch_metadata=_bool(
                env, "PAPAIA_STUDIO_APP_HOST_ALLOW_MISSING_FETCH_METADATA"
            ),
            metrics_token=_value(env, "PAPAIA_STUDIO_METRICS_TOKEN"),
        )
