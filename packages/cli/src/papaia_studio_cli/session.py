"""Authenticated API access for CLI commands.

Loads the stored session for the configured server, renews it with the
refresh token when it has expired, and otherwise tells the person to log in
again. Keeping this in one place means every command handles an expired
session identically.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx

from papaia_studio_cli import oauth
from papaia_studio_cli.api import ApiClient
from papaia_studio_cli.credentials import CredentialStore
from papaia_studio_cli.errors import CliError

__all__ = ["SessionContext", "open_api"]


@dataclass(frozen=True, slots=True)
class SessionContext:
    """Where commands send requests."""

    server: str
    store: CredentialStore


@asynccontextmanager
async def open_api(
    context: SessionContext, http: httpx.AsyncClient | None = None
) -> AsyncIterator[ApiClient]:
    """Yield an :class:`ApiClient` with a valid session token."""
    owned = http is None
    client = http if http is not None else ApiClient.new_http_client()
    try:
        token = context.store.load(context.server)
        if token is None:
            raise CliError(
                f"You are not logged in to {context.server}. Run 'papaia-studio login' first.",
                code="not_logged_in",
            )
        if token.is_expired(time.time()):
            metadata = await oauth.discover(client, context.server)
            renewed = await oauth.refresh(client, metadata, token)
            if renewed is None:
                raise CliError(
                    "Your sign-in has expired. Run 'papaia-studio login' and try again.",
                    code="session_expired",
                )
            context.store.save(context.server, renewed)
            token = renewed
        yield ApiClient(context.server, token.access_token, client)
    finally:
        if owned:
            await client.aclose()
