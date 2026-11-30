"""Entry point: ``papaia-studio-builder-mcp`` / ``python -m papaia_studio_builder_mcp``.

Reads the settings from the environment, refuses to start when they are
incomplete (fail closed) and serves the MCP endpoint with uvicorn. Logs go to
stderr as JSON lines (``PAPAIA_STUDIO_LOG_FORMAT=text`` for plain text); they
contain tool names and outcomes, never file contents, patches, tokens or
client addresses (no HTTP access log).
"""

from __future__ import annotations

import os
import sys

from papaia_studio_builder_mcp.hardening import security_findings
from papaia_studio_builder_mcp.settings import BuilderSettings, SettingsError
from papaia_studio_core.observability import configure_logging
from papaia_studio_core.security_profile import enforce, resolve_profile
from papaia_studio_core.serving import drain_timings

__all__ = ["main"]


def main() -> int:
    """Start the server; returns a process exit code on configuration errors."""
    configure_logging(
        os.environ.get("PAPAIA_STUDIO_LOG_LEVEL", "info"),
        os.environ.get("PAPAIA_STUDIO_LOG_FORMAT", "json"),
    )
    try:
        settings = BuilderSettings.from_env()
        delay, shutdown_timeout = drain_timings(os.environ)
        profile = resolve_profile(os.environ, "PAPAIA_STUDIO_SECURITY_PROFILE")
        enforce(profile, security_findings(settings), service="builder-mcp")
    except (SettingsError, ValueError) as exc:
        print(f"papaia-studio-builder-mcp: configuration error: {exc}", file=sys.stderr)
        return 2

    import asyncio  # noqa: PLC0415

    from papaia_studio_builder_mcp.server import create_app  # noqa: PLC0415
    from papaia_studio_core.serving import serve  # noqa: PLC0415

    serving = serve(
        create_app(settings),
        delay=delay,
        shutdown_timeout=shutdown_timeout,
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        # Trust X-Forwarded-* only from the reverse proxy (comma-separated addresses).
        forwarded_allow_ips=os.environ.get(
            "PAPAIA_STUDIO_BUILDER_FORWARDED_ALLOW_IPS", "127.0.0.1"
        ),
        log_level="info",
        server_header=False,
        # No HTTP access log: it would record each builder's client address.
        access_log=False,
        log_config=None,
    )
    asyncio.run(serving)
    return 0


if __name__ == "__main__":
    sys.exit(main())
