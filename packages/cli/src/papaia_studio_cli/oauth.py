"""OAuth 2.0 device authorization grant (RFC 8628) against the papaia Studio gateway.

The gateway is the authorization server for the CLI and the builder MCP server
(spec section 8, ADR-0012). The CLI discovers the endpoints from the RFC 8414
metadata document, shows a short code and a link, and polls the token
endpoint until the person has confirmed the login in the browser.

Security properties:

* Endpoints from the metadata must share the origin of the configured server;
  a manipulated metadata document cannot redirect the token request elsewhere.
* Polling honours ``interval`` and ``slow_down`` and stops at ``expires_in``.
* Tokens are never printed.
* ``logout`` revokes the session at the server (RFC 7009) before the local
  copy is deleted, so a token that was copied off the machine stops working.

The gateway derives the ``ty_channel`` claim (``cli``) from the client id
``papaia-studio-cli``; the CLI cannot choose it. The control plane uses the
channel to refuse console-only actions such as publishing (ADR-0022).
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlsplit

import httpx

from papaia_studio_cli.credentials import StoredToken
from papaia_studio_cli.errors import EXIT_NEGATIVE, CliError

__all__ = [
    "DEFAULT_CLIENT_ID",
    "DEVICE_GRANT_TYPE",
    "DeviceAuthorization",
    "ServerMetadata",
    "discover",
    "poll_for_token",
    "refresh",
    "revoke",
    "start_device_authorization",
]

DEFAULT_CLIENT_ID: Final = "papaia-studio-cli"
DEVICE_GRANT_TYPE: Final = "urn:ietf:params:oauth:grant-type:device_code"
METADATA_PATH: Final = "/.well-known/oauth-authorization-server"
_DEFAULT_INTERVAL: Final = 5
_SLOW_DOWN_STEP: Final = 5
_MAX_INTERVAL: Final = 60
_HTTP_OK: Final = 200
_BEARER: Final = "bearer"  # noqa: S105 - OAuth token type name, not a credential
_HTTP_BAD_REQUEST: Final = 400

Sleeper = Callable[[float], Awaitable[None]]
Clock = Callable[[], float]


def client_id() -> str:
    """OAuth client id of the CLI (overridable for deployments with custom ids)."""
    return os.environ.get("PAPAIA_STUDIO_CLIENT_ID") or DEFAULT_CLIENT_ID


@dataclass(frozen=True, slots=True)
class ServerMetadata:
    """The subset of RFC 8414 metadata the CLI uses."""

    issuer: str
    token_endpoint: str
    device_authorization_endpoint: str
    revocation_endpoint: str | None = None


@dataclass(frozen=True, slots=True)
class DeviceAuthorization:
    """Response of the device authorization endpoint (RFC 8628 section 3.2)."""

    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None
    expires_in: int
    interval: int


def _same_origin(url: str, server: str) -> bool:
    a, b = urlsplit(url), urlsplit(server)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def _unreachable(server: str) -> CliError:
    return CliError(
        f"Cannot reach the papaia Studio server at {server}. Check the address and your network "
        "connection.",
        code="unreachable",
    )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


async def discover(client: httpx.AsyncClient, server: str) -> ServerMetadata:
    """Fetch and validate the authorization server metadata."""
    try:
        response = await client.get(server + METADATA_PATH)
    except httpx.HTTPError as exc:
        raise _unreachable(server) from exc
    data = _json(response)
    endpoints = {
        key: data.get(key) for key in ("issuer", "token_endpoint", "device_authorization_endpoint")
    }
    grants = data.get("grant_types_supported")
    if (
        response.status_code != _HTTP_OK
        or not all(isinstance(v, str) for v in endpoints.values())
        or (isinstance(grants, list) and DEVICE_GRANT_TYPE not in grants)
    ):
        raise CliError(
            "This server does not offer the command-line login. Check the address or ask the "
            "platform team whether command-line access is enabled.",
            code="device_login_unavailable",
        )
    revocation = data.get("revocation_endpoint")
    checked = [*endpoints.values(), *([revocation] if isinstance(revocation, str) else [])]
    for url in checked[1:]:
        if not _same_origin(str(url), server):
            raise CliError(
                "The server's login configuration points to a different address. Login was "
                "stopped for your safety; please inform the platform team.",
                code="foreign_endpoint",
            )
    return ServerMetadata(
        issuer=str(endpoints["issuer"]),
        token_endpoint=str(endpoints["token_endpoint"]),
        device_authorization_endpoint=str(endpoints["device_authorization_endpoint"]),
        revocation_endpoint=revocation if isinstance(revocation, str) else None,
    )


async def start_device_authorization(
    client: httpx.AsyncClient, metadata: ServerMetadata, scope: str | None = None
) -> DeviceAuthorization:
    """Request a device code and the user code to show."""
    form = {"client_id": client_id()}
    if scope:
        form["scope"] = scope
    try:
        response = await client.post(metadata.device_authorization_endpoint, data=form)
    except httpx.HTTPError as exc:
        raise _unreachable(metadata.issuer) from exc
    data = _json(response)
    try:
        if response.status_code != _HTTP_OK:
            raise KeyError("status")
        return DeviceAuthorization(
            device_code=str(data["device_code"]),
            user_code=str(data["user_code"]),
            verification_uri=str(data["verification_uri"]),
            verification_uri_complete=(
                str(data["verification_uri_complete"])
                if isinstance(data.get("verification_uri_complete"), str)
                else None
            ),
            expires_in=int(data["expires_in"]),
            interval=int(data.get("interval", _DEFAULT_INTERVAL)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise CliError(
            "The server refused to start the login. Ask the platform team whether "
            "command-line access is enabled for you."
        ) from exc


def _token_from(data: dict[str, Any], now: float) -> StoredToken:
    access = data.get("access_token")
    token_type = str(data.get("token_type", "")).lower()
    if not isinstance(access, str) or not access or token_type != _BEARER:
        raise CliError("The server sent an unusable login answer. Please try again.")
    expires_in = data.get("expires_in")
    refresh_token = data.get("refresh_token")
    return StoredToken(
        access_token=access,
        expires_at=now + float(expires_in) if isinstance(expires_in, int | float) else None,
        refresh_token=refresh_token if isinstance(refresh_token, str) else None,
    )


async def poll_for_token(
    client: httpx.AsyncClient,
    metadata: ServerMetadata,
    authorization: DeviceAuthorization,
    *,
    sleep: Sleeper = asyncio.sleep,
    clock: Clock = time.monotonic,
    wall_clock: Clock = time.time,
) -> StoredToken:
    """Poll the token endpoint until the login is confirmed, denied or expired."""
    interval = max(1, authorization.interval)
    deadline = clock() + authorization.expires_in
    form = {
        "grant_type": DEVICE_GRANT_TYPE,
        "device_code": authorization.device_code,
        "client_id": client_id(),
    }
    while True:
        await sleep(interval)
        if clock() >= deadline:
            raise CliError(
                "The login code has expired. Run 'papaia-studio login' again.", EXIT_NEGATIVE
            )
        try:
            response = await client.post(metadata.token_endpoint, data=form)
        except httpx.TransportError:
            # A short network hiccup must not end a login the person is completing.
            continue
        data = _json(response)
        if response.status_code == _HTTP_OK:
            return _token_from(data, wall_clock())
        error = data.get("error") if response.status_code == _HTTP_BAD_REQUEST else None
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval = min(_MAX_INTERVAL, interval + _SLOW_DOWN_STEP)
            continue
        if error == "access_denied":
            raise CliError("The login was declined in the browser.", EXIT_NEGATIVE)
        if error == "expired_token":
            raise CliError(
                "The login code has expired. Run 'papaia-studio login' again.", EXIT_NEGATIVE
            )
        raise CliError(
            "The server refused the login. You may not be allowed to use the command line; "
            "ask the platform team.",
            EXIT_NEGATIVE,
        )


async def refresh(
    client: httpx.AsyncClient,
    metadata: ServerMetadata,
    token: StoredToken,
    *,
    wall_clock: Clock = time.time,
) -> StoredToken | None:
    """Renew an expired session with its refresh token; ``None`` if not possible."""
    if token.refresh_token is None:
        return None
    form = {
        "grant_type": "refresh_token",
        "refresh_token": token.refresh_token,
        "client_id": client_id(),
    }
    try:
        response = await client.post(metadata.token_endpoint, data=form)
    except httpx.HTTPError:
        return None
    if response.status_code != _HTTP_OK:
        return None
    renewed = _token_from(_json(response), wall_clock())
    if renewed.refresh_token is None:
        # Servers that do not rotate refresh tokens keep the old one valid.
        renewed = StoredToken(renewed.access_token, renewed.expires_at, token.refresh_token)
    return renewed


async def revoke(client: httpx.AsyncClient, metadata: ServerMetadata, token: StoredToken) -> bool:
    """Revoke refresh and access token (RFC 7009); ``True`` when the server confirmed.

    Revoking the refresh token first ends the whole session; the access token
    is revoked as well because some servers treat them independently. A
    failure is reported to the caller, which still deletes the local copy.
    """
    if metadata.revocation_endpoint is None:
        return False
    pairs = [(token.refresh_token, "refresh_token"), (token.access_token, "access_token")]
    confirmed = True
    for value, hint in pairs:
        if not value:
            continue
        form = {"token": value, "token_type_hint": hint, "client_id": client_id()}
        try:
            response = await client.post(metadata.revocation_endpoint, data=form)
        except httpx.HTTPError:
            return False
        confirmed = confirmed and response.status_code == _HTTP_OK
    return confirmed
