"""Runtime settings of the builder MCP server, read from ``PAPAIA_STUDIO_*`` variables.

* ``PAPAIA_STUDIO_PUBLIC_URL`` (required): shell origin; its gateway is the OAuth
  authorization server.
* ``PAPAIA_STUDIO_BUILDER_RESOURCE_URL`` (default ``<public>/builder/mcp``): this
  server's resource identifier, i.e. the token audience.
* ``PAPAIA_STUDIO_API_URL`` (default ``PAPAIA_STUDIO_PUBLIC_URL``): base URL of the
  control-plane API; ``/api/v1`` is appended.
* ``PAPAIA_STUDIO_BUILDER_CLIENT_ID`` (default ``papaia-studio-builder-mcp``) and
  ``PAPAIA_STUDIO_BUILDER_CLIENT_SECRET`` or ``_FILE`` (required): confidential
  client for token introspection and token exchange.
* ``PAPAIA_STUDIO_BUILDER_API_AUDIENCE`` (default ``papaia-studio-api``): audience
  requested in the token exchange.
* ``PAPAIA_STUDIO_BUILDER_HOST`` / ``_PORT`` (default ``127.0.0.1`` / ``8090``).
* ``PAPAIA_STUDIO_BUILDER_FORWARDED_ALLOW_IPS`` (default ``127.0.0.1``): proxies
  trusted for ``X-Forwarded-*`` headers.
* ``PAPAIA_STUDIO_TEMPLATES_DIR`` (default: packaged templates).
* ``PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN`` (optional): internal origin of the
  gateway, e.g. ``http://papaia-studio-gateway:8080`` in the papaia add-on.
  Calls to the Studio URL connect there with path and ``Host`` unchanged, so
  the server needs no route off the host (STU-13). Unset: the Studio URL is
  called directly.
* ``PAPAIA_STUDIO_BUILDER_PLATFORM_ISSUER`` (optional): issuer of the platform's
  identity provider. In the papaia stack the server names it to modules that call
  it by its service name (ADR-0094). Unset: such a call gets the public metadata.

Secrets may be given as ``<NAME>_FILE`` (Docker/Kubernetes secrets), like
every other papaia Studio component.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from papaia_studio_cli.config import normalize_server_url
from papaia_studio_cli.errors import CliError
from papaia_studio_core.backchannel import BackchannelError, parse_origin

__all__ = ["BuilderSettings", "SettingsError"]

_DEFAULT_PORT: Final = 8090
_MAX_PORT: Final = 65535


class SettingsError(ValueError):
    """The server is misconfigured; it refuses to start (fail closed)."""


def _secret(env: Mapping[str, str], name: str, read: Callable[[Path], str]) -> str | None:
    value = env.get(name)
    if value:
        return value
    path = env.get(f"{name}_FILE")
    if path:
        try:
            return read(Path(path)).strip() or None
        except OSError as exc:
            raise SettingsError(f"{name}_FILE cannot be read") from exc
    return None


def _url(value: str, name: str) -> str:
    try:
        return normalize_server_url(value)
    except CliError as exc:
        raise SettingsError(f"{name}: {exc.message}") from exc


def _origin(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return parse_origin(value, name="PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN")
    except BackchannelError as exc:
        raise SettingsError(str(exc)) from exc


@dataclass(frozen=True, slots=True)
class BuilderSettings:
    """Validated settings."""

    public_url: str
    resource_url: str
    api_url: str
    client_id: str
    client_secret: str
    api_audience: str
    host: str
    port: int
    #: Bearer token that reads ``/metrics`` (ADR-0069); unset, ``/metrics`` answers 404.
    metrics_token: str | None = field(default=None, repr=False)
    #: Internal origin of the gateway for calls to ``public_url`` (STU-13).
    gateway_origin: str | None = None
    #: Issuer named to modules that call the server by its service name (ADR-0094).
    platform_issuer: str | None = None

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        read: Callable[[Path], str] = lambda p: p.read_text(encoding="utf-8"),
    ) -> BuilderSettings:
        """Read and validate the environment; raises :class:`SettingsError`."""
        source = os.environ if env is None else env
        public = source.get("PAPAIA_STUDIO_PUBLIC_URL")
        if not public:
            raise SettingsError("PAPAIA_STUDIO_PUBLIC_URL is required")
        public_url = _url(public, "PAPAIA_STUDIO_PUBLIC_URL")
        secret = _secret(source, "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET", read)
        if not secret:
            raise SettingsError("PAPAIA_STUDIO_BUILDER_CLIENT_SECRET (or _FILE) is required")
        raw_port = source.get("PAPAIA_STUDIO_BUILDER_PORT", str(_DEFAULT_PORT))
        if not raw_port.isdigit() or not 0 < int(raw_port) <= _MAX_PORT:
            raise SettingsError("PAPAIA_STUDIO_BUILDER_PORT must be a TCP port number")
        issuer = source.get("PAPAIA_STUDIO_BUILDER_PLATFORM_ISSUER")
        return cls(
            public_url=public_url,
            resource_url=_url(
                source.get("PAPAIA_STUDIO_BUILDER_RESOURCE_URL") or f"{public_url}/builder/mcp",
                "PAPAIA_STUDIO_BUILDER_RESOURCE_URL",
            ),
            api_url=_url(
                source.get("PAPAIA_STUDIO_API_URL") or public_url, "PAPAIA_STUDIO_API_URL"
            ),
            client_id=source.get("PAPAIA_STUDIO_BUILDER_CLIENT_ID") or "papaia-studio-builder-mcp",
            client_secret=secret,
            api_audience=source.get("PAPAIA_STUDIO_BUILDER_API_AUDIENCE") or "papaia-studio-api",
            host=source.get("PAPAIA_STUDIO_BUILDER_HOST") or "127.0.0.1",
            port=int(raw_port),
            metrics_token=_secret(source, "PAPAIA_STUDIO_METRICS_TOKEN", read) or None,
            gateway_origin=_origin(source.get("PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN")),
            platform_issuer=(
                _url(issuer, "PAPAIA_STUDIO_BUILDER_PLATFORM_ISSUER") if issuer else None
            ),
        )
