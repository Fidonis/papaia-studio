"""Process entry point: ``python -m papaia_studio_app_host`` or ``papaia-studio-app-host``."""

from __future__ import annotations

import asyncio
import os
import sys

from papaia_studio_app_host.app import MAX_HEADER_BYTES, AppHost
from papaia_studio_app_host.config import ConfigError, Settings
from papaia_studio_app_host.hardening import security_findings
from papaia_studio_app_host.killlist import (
    FileKillListSource,
    HttpKillListSource,
    KillListMonitor,
    KillListSource,
)
from papaia_studio_app_host.logs import configure_logging
from papaia_studio_app_host.store import FilesystemBundleStore
from papaia_studio_core.security_profile import enforce, resolve_profile
from papaia_studio_core.serving import drain_timings, serve

__all__ = ["MAX_HEADER_BYTES", "build_app", "main"]


def build_app(settings: Settings) -> AppHost:
    """Wire store, kill list monitor and application from settings."""
    source: KillListSource
    if settings.killlist_file is not None:
        source = FileKillListSource(settings.killlist_file)
    else:
        assert settings.control_plane_url is not None  # noqa: S101 - guaranteed by Settings
        source = HttpKillListSource.create(
            settings.control_plane_url,
            secret=settings.internal_secret,
            mtls_cert=settings.mtls_cert,
            mtls_ca=settings.mtls_ca,
            timeout=max(0.5, min(5.0, settings.poll_interval * 2)),
        )
    monitor = KillListMonitor(
        source, poll_interval=settings.poll_interval, max_staleness=settings.max_staleness
    )
    store = FilesystemBundleStore(settings.bundle_path, max_file_bytes=settings.max_file_bytes)
    return AppHost(
        store=store,
        monitor=monitor,
        shell_origin=settings.shell_origin,
        csp_template=settings.csp_template,
        tenant_csp_templates=settings.tenant_csp_templates,
        allow_missing_fetch_metadata=settings.allow_missing_fetch_metadata,
        metrics_token=settings.metrics_token,
    )


def main() -> None:
    """Validate configuration and serve."""
    try:
        settings = Settings.from_env(os.environ)
        delay, shutdown_timeout = drain_timings(os.environ)
        profile = resolve_profile(os.environ, "PAPAIA_STUDIO_SECURITY_PROFILE")
        enforce(profile, security_findings(settings), service="app-host")
    except (ConfigError, ValueError) as exc:
        print(f"papaia-studio-app-host: configuration error: {exc}", file=sys.stderr)  # noqa: T201
        raise SystemExit(2) from exc
    configure_logging(settings.log_level, settings.log_format)
    serving = serve(
        build_app(settings),
        delay=delay,
        shutdown_timeout=shutdown_timeout,
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=False,
        h11_max_incomplete_event_size=MAX_HEADER_BYTES,
        timeout_keep_alive=5,
        limit_concurrency=1024,
        lifespan="on",
    )
    asyncio.run(serving)


if __name__ == "__main__":  # pragma: no cover
    main()
