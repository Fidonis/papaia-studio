"""Process entry point.

Run as ``python -m papaia_studio_demo_connector`` or ``papaia-studio-demo-connector``.
"""

from __future__ import annotations

import os
import sys

import uvicorn

from papaia_studio_demo_connector.config import ConfigError, Settings
from papaia_studio_demo_connector.logs import configure_logging
from papaia_studio_demo_connector.server import build_app

__all__ = ["main"]


def main() -> None:
    """Validate configuration and serve."""
    try:
        settings = Settings.from_env(os.environ)
    except ConfigError as exc:
        print(f"papaia-studio-demo-connector: configuration error: {exc}", file=sys.stderr)  # noqa: T201
        raise SystemExit(2) from exc
    app = build_app(settings)
    # After build_app: the MCP SDK installs its own handlers when the server is created.
    configure_logging(settings.log_level, settings.log_format)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=False,
        timeout_keep_alive=5,
        limit_concurrency=512,
        lifespan="on",
    )


if __name__ == "__main__":  # pragma: no cover
    main()
