"""Command-line entry point: ``papaia-studio-gateway`` / ``python -m papaia_studio_gateway``.

Reads ``PAPAIA_STUDIO_*`` settings, builds the gateway and serves it with uvicorn.
Listen address and port come from ``PAPAIA_STUDIO_LISTEN_HOST`` (default
``0.0.0.0``) and ``PAPAIA_STUDIO_LISTEN_PORT`` (default ``8080``); TLS is
terminated by the reverse proxy in front of the gateway. The first stop
signal drains (``/readyz`` answers ``503 draining``) before the listener
closes (:mod:`papaia_studio_core.serving`).

``PAPAIA_STUDIO_FORWARDED_ALLOW_IPS`` names the proxies whose ``X-Forwarded-For``
the gateway believes (comma-separated addresses or networks, ``*`` for any
peer). Rate limits keyed by client address (device sign-in) depend on it:
with the default, only a proxy on the same host is believed, and behind a
proxy in another container every client would share one bucket (SR-05).

``PAPAIA_STUDIO_INTERNAL_LISTENER_PORT`` opens a second listener for the
control plane (ADR-0073). It answers only the STS keys and the probes, never
trusts forwarding headers and speaks TLS 1.3 with
``PAPAIA_STUDIO_INTERNAL_LISTENER_TLS_CERT``/``_KEY`` from the suite PKI.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Mapping
from typing import Any

from papaia_studio_core.internaltls import server_tls_options
from papaia_studio_core.observability import configure_logging
from papaia_studio_core.security_profile import enforce
from papaia_studio_core.serving import drain_timings, serve
from papaia_studio_gateway.app import create_app
from papaia_studio_gateway.bootstrap import build_gateway, console_frame
from papaia_studio_gateway.config import ConfigError, Settings, load_settings
from papaia_studio_gateway.db import MigrationError
from papaia_studio_gateway.hardening import security_findings

__all__ = ["internal_listeners", "internal_routes_only", "main", "server_options"]

#: Exit status of a start refused by a failed migration.
EXIT_MIGRATION_FAILED = 3

#: The only paths the internal listener answers; everything else is 404.
INTERNAL_PATHS = frozenset({"/.well-known/jwks.json", "/healthz", "/readyz"})

_Asgi = Any


def server_options(env: Mapping[str, str]) -> dict[str, Any]:
    """Listen and proxy options for uvicorn from the environment."""
    return {
        "host": env.get("PAPAIA_STUDIO_LISTEN_HOST", "0.0.0.0"),  # noqa: S104 - container
        "port": int(env.get("PAPAIA_STUDIO_LISTEN_PORT", "8080")),
        "proxy_headers": True,
        "forwarded_allow_ips": env.get("PAPAIA_STUDIO_FORWARDED_ALLOW_IPS", "127.0.0.1"),
    }


def internal_routes_only(app: _Asgi) -> _Asgi:
    """``app`` restricted to :data:`INTERNAL_PATHS` (GET); other requests get 404."""

    async def guarded(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and (
            scope.get("path") not in INTERNAL_PATHS or scope.get("method") not in {"GET", "HEAD"}
        ):
            await send({"type": "http.response.start", "status": 404, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        if scope["type"] not in {"http", "lifespan"}:
            return
        await app(scope, receive, send)

    return guarded


def internal_listeners(app: _Asgi, settings: Settings) -> list[tuple[_Asgi, dict[str, Any]]]:
    """The internal listener as an ``extra_listeners`` entry of ``serve``, if configured."""
    if settings.internal_listener_port is None:
        return []
    options: dict[str, Any] = {
        "port": settings.internal_listener_port,
        "proxy_headers": False,
    }
    if settings.internal_listener_tls_cert and settings.internal_listener_tls_key:
        options |= server_tls_options(
            settings.internal_listener_tls_cert, settings.internal_listener_tls_key
        )
    return [(internal_routes_only(app), options)]


def main() -> int:
    """Run the gateway until interrupted; returns the process exit code."""
    try:
        settings = load_settings(os.environ)
        delay, shutdown_timeout = drain_timings(os.environ)
        enforce(settings.security_profile, security_findings(settings), service="gateway")
        # The console manifest of the same build, or no start (ADR-0084).
        console = console_frame(settings)
    except (ConfigError, ValueError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    configure_logging(settings.log_level, settings.log_format)

    async def run() -> None:
        gateway = await build_gateway(settings, console=console)
        app = create_app(gateway)
        await serve(
            app,
            delay=delay,
            shutdown_timeout=shutdown_timeout,
            extra_listeners=internal_listeners(app, settings),
            **server_options(os.environ),
            server_header=False,
            access_log=False,
            log_config=None,  # keep the shared JSON format (configure_logging)
            log_level=settings.log_level,
        )

    try:
        asyncio.run(run())
    except MigrationError as exc:
        # The run was rolled back; the reason is one line, not a traceback (BE-12).
        sys.stderr.write(f"papaia-studio-gateway: start refused: {exc}\n")
        return EXIT_MIGRATION_FAILED
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
