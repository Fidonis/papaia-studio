"""``papaia-studio-control-plane``: run migrations, then serve.

Subcommands: ``serve`` (default), ``migrate`` (apply migrations and exit),
``openapi`` (print the OpenAPI document; no database needed) and
``erasure-replay`` (the module action ``papaia-ctl restore`` and ``rollback``
run before Studio starts: migrate, then apply the erasure journal again; the
trigger and correlation id come from ``PAPAIA_ERASURE_TRIGGER`` and
``PAPAIA_CORRELATION_ID``; ``PAPAIA_ERASURE_TARGET=none`` applies the local copy).

A failed migration refuses the start with exit status 3 and one line on
standard error naming the migration, its cause and the revision the database
is still at (BE-12). Status 4 names a key that does not fit the stored data
(ADR-0107).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.observability import configure_logging

__all__ = ["main"]

#: Exit status of a start refused by a failed migration.
EXIT_MIGRATION_FAILED = 3
#: Exit status of a start refused because a key does not fit the stored data.
EXIT_KEY_CHANGED = 4


async def _key_refusal(settings: Settings) -> str | None:
    from papaia_studio_control_plane.context import build_context  # noqa: PLC0415
    from papaia_studio_control_plane.key_check import refusal  # noqa: PLC0415

    ctx = build_context(settings)
    try:
        return await refusal(ctx)
    finally:
        await ctx.db.dispose()


async def _erasure_replay(settings: Settings) -> int:
    from papaia_studio_control_plane.context import build_context  # noqa: PLC0415
    from papaia_studio_control_plane.erasure import erasure_replay_command  # noqa: PLC0415

    ctx = build_context(settings)
    try:
        return await erasure_replay_command(
            ctx,
            trigger=os.environ.get("PAPAIA_ERASURE_TRIGGER", ""),
            correlation_id=os.environ.get("PAPAIA_CORRELATION_ID"),
            target=os.environ.get("PAPAIA_ERASURE_TARGET"),
        )
    finally:
        await ctx.db.dispose()


def _prepare_database(settings: Settings, *, migrate: bool) -> int | None:
    """Wait, migrate and check the keys; the exit status of a refused start, else ``None``."""
    from papaia_studio_control_plane.db import wait_for_database  # noqa: PLC0415
    from papaia_studio_control_plane.migrations import (  # noqa: PLC0415
        MigrationError,
        upgrade_head,
    )

    # A database that is restarting or failing over is waited for, not fatal.
    asyncio.run(wait_for_database(settings))
    # A restored database may predate the table of the applied seq, so
    # erasure-replay always migrates first.
    if migrate:
        try:
            upgrade_head(settings)
        except MigrationError as exc:
            sys.stderr.write(f"papaia-studio-control-plane: start refused: {exc}\n")
            return EXIT_MIGRATION_FAILED
    # Before anything is written with a key that does not fit (ADR-0107).
    if not settings.allow_changed_keys and (reason := asyncio.run(_key_refusal(settings))):
        sys.stderr.write(f"papaia-studio-control-plane: start refused: {reason}\n")
        return EXIT_KEY_CHANGED
    return None


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="papaia-studio-control-plane")
    parser.add_argument(
        "command",
        nargs="?",
        default="serve",
        choices=["serve", "migrate", "openapi", "erasure-replay"],
    )
    args = parser.parse_args(argv)

    if args.command == "openapi":
        from papaia_studio_control_plane.openapi import openapi_document  # noqa: PLC0415

        sys.stdout.write(json.dumps(openapi_document(), indent=2, sort_keys=True) + "\n")
        return 0

    settings = Settings()  # type: ignore[call-arg]
    configure_logging(settings.log_level, settings.log_format)
    from papaia_studio_control_plane.hardening import security_findings  # noqa: PLC0415
    from papaia_studio_core.security_profile import (  # noqa: PLC0415
        SecurityProfileError,
        enforce,
    )

    try:
        enforce(settings.security_profile, security_findings(settings), service="control plane")
    except SecurityProfileError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    refused = _prepare_database(
        settings, migrate=args.command in ("migrate", "erasure-replay") or settings.run_migrations
    )
    if refused is not None:
        return refused
    if args.command == "migrate":
        return 0
    if args.command == "erasure-replay":
        return asyncio.run(_erasure_replay(settings))

    from papaia_studio_control_plane.app import create_app  # noqa: PLC0415
    from papaia_studio_core.internaltls import server_tls_options  # noqa: PLC0415
    from papaia_studio_core.serving import serve  # noqa: PLC0415

    # Internal TLS (ADR-0073): with a CA bundle the listener verifies client
    # certificates and hands their subject to the internal routes (mode mtls).
    tls = (
        server_tls_options(settings.tls_cert_file, settings.tls_key_file, settings.tls_ca_file)
        if settings.tls_cert_file is not None and settings.tls_key_file is not None
        else {}
    )
    serving = serve(
        create_app(settings),
        delay=settings.drain_delay_s,
        shutdown_timeout=settings.shutdown_timeout_s,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        proxy_headers=False,
        server_header=False,
        # No HTTP access log: paths and query strings carry subject ids
        # (``/owners?sub=``); request outcomes are in the governance trail.
        access_log=False,
        log_config=None,
        **tls,
    )
    asyncio.run(serving)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
