"""``papaia-studio doctor``: find out why the CLI cannot do its job, in one run.

Every check is independent and returns ``ok``, ``warn``, ``fail`` or
``skip`` with a plain-language explanation and, where something is wrong, the
next step. The checks only read: nothing is written to the server, and the
token is never printed. The order follows the path a command takes:
installation, configuration, network, login metadata, credential storage,
session, API access, local development prerequisites.
"""

from __future__ import annotations

import os
import platform
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any, Final

import httpx
import keyring

from papaia_studio_cli import __version__, oauth
from papaia_studio_cli.api import ApiClient
from papaia_studio_cli.config import resolve_server
from papaia_studio_cli.credentials import CredentialStore
from papaia_studio_cli.errors import ApiError, CliError, plain_message_for
from papaia_studio_cli.session import SessionContext, open_api
from papaia_studio_cli.templates import find_templates_dir

__all__ = ["Check", "Status", "run_doctor"]

_CLOCK_SKEW_WARN_SECONDS: Final = 120
_HTTP_OK: Final = 200
_PROBE_TIMEOUT: Final = httpx.Timeout(5.0)


class Status(StrEnum):
    """Outcome of one check."""

    OK = "ok"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


@dataclass(frozen=True, slots=True)
class Check:
    """One diagnostic result."""

    name: str
    status: Status
    message: str
    hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """JSON form for ``--json`` output."""
        return {
            "name": self.name,
            "status": self.status.value,
            "message": self.message,
            "hint": self.hint,
        }


def _environment() -> list[Check]:
    checks = [
        Check(
            "version",
            Status.OK,
            f"papaia-studio {__version__} on Python {platform.python_version()} "
            f"({platform.system()})",
        )
    ]
    templates = find_templates_dir()
    checks.append(
        Check("templates", Status.OK, f"Starter templates found in {templates}.")
        if templates is not None
        else Check(
            "templates",
            Status.WARN,
            "No starter templates found; 'papaia-studio init' will not work.",
            "Set PAPAIA_STUDIO_TEMPLATES_DIR to a directory with templates.",
        )
    )
    try:
        from papaia_studio_cli.dev.server import find_sdk_dist  # noqa: PLC0415 - optional part

        checks.append(
            Check("sdk", Status.OK, f"SDK build for 'papaia-studio dev': {find_sdk_dist()}")
        )
    except CliError as exc:
        checks.append(
            Check("sdk", Status.WARN, "SDK build for 'papaia-studio dev' not found.", exc.message)
        )
    return checks


def _keyring_check(store: CredentialStore) -> Check:
    try:
        backend = keyring.get_keyring()
        priority = float(getattr(backend, "priority", 0))
    except Exception:  # noqa: BLE001 - any keyring failure means "no keyring"
        priority = 0.0
        backend = None
    name = type(backend).__name__ if backend is not None else "none"
    if priority > 0:
        return Check("keyring", Status.OK, f"Tokens are stored in the system keychain ({name}).")
    return Check(
        "keyring",
        Status.WARN,
        f"No system keychain available; tokens go to {store.file_path} (owner-only file).",
        "On a shared or unencrypted machine prefer a keychain, or use PAPAIA_STUDIO_TOKEN in CI.",
    )


def _file_check(store: CredentialStore) -> Check | None:
    path = store.file_path
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        return Check(
            "credentials-file",
            Status.FAIL,
            f"{path} is readable by other users or not a regular file; it is ignored.",
            f"Delete it, or run: chmod 600 {path}",
        )
    return Check("credentials-file", Status.OK, f"{path} is readable by you only.")


async def _network(
    client: httpx.AsyncClient, server: str, clock: Callable[[], float]
) -> tuple[list[Check], bool]:
    try:
        response = await client.get(server + "/healthz", timeout=_PROBE_TIMEOUT)
    except httpx.HTTPError:
        return [
            Check(
                "reachable",
                Status.FAIL,
                f"Cannot reach {server}.",
                "Check the address, VPN and proxy settings (HTTPS_PROXY).",
            )
        ], False
    checks = [
        Check("reachable", Status.OK, f"{server} answers (HTTP {response.status_code}).")
        if response.status_code == _HTTP_OK
        else Check(
            "reachable",
            Status.WARN,
            f"{server} answers, but its health check returned HTTP {response.status_code}.",
            "The platform may be starting or degraded; ask the platform team.",
        )
    ]
    date = response.headers.get("Date")
    if date:
        try:
            skew = abs(parsedate_to_datetime(date).timestamp() - clock())
        except (TypeError, ValueError):
            skew = 0.0
        if skew > _CLOCK_SKEW_WARN_SECONDS:
            checks.append(
                Check(
                    "clock",
                    Status.WARN,
                    f"Your clock differs from the server by {int(skew)} seconds.",
                    "Enable automatic time synchronisation; sign-ins may expire early otherwise.",
                )
            )
        else:
            checks.append(Check("clock", Status.OK, "Clock is in sync with the server."))
    return checks, True


async def _login_metadata(client: httpx.AsyncClient, server: str) -> Check:
    try:
        await oauth.discover(client, server)
    except CliError as exc:
        return Check("login", Status.FAIL, exc.message)
    return Check("login", Status.OK, "The server offers the command-line login (device code).")


async def _session(
    client: httpx.AsyncClient, server: str, store: CredentialStore, clock: Callable[[], float]
) -> list[Check]:
    token = store.load(server)
    if token is None:
        return [
            Check(
                "session",
                Status.FAIL,
                f"You are not logged in to {server}.",
                "Run 'papaia-studio login'.",
            )
        ]
    origin = "PAPAIA_STUDIO_TOKEN" if os.environ.get("PAPAIA_STUDIO_TOKEN") else "stored session"
    checks = [
        Check(
            "session",
            Status.WARN if token.is_expired(clock()) else Status.OK,
            f"Signed in ({origin})"
            + (", access expired; it will be renewed." if token.is_expired(clock()) else "."),
        )
    ]
    try:
        async with open_api(SessionContext(server, store), client) as api:
            me = await api.me()
    except ApiError as exc:
        checks.append(
            Check("api", Status.FAIL, plain_message_for(exc), f"reason: {exc.effective_code}")
        )
        return checks
    except CliError as exc:
        checks.append(Check("api", Status.FAIL, exc.message))
        return checks
    qualification = me.get("qualification")
    level = qualification.get("level") if isinstance(qualification, dict) else None
    raw_roles = me.get("roles")
    roles: list[Any] = raw_roles if isinstance(raw_roles, list) else []
    checks.append(
        Check(
            "api",
            Status.OK,
            f"API access works (qualification {level or 'unknown'}, "
            f"{len(roles)} platform role(s)).",
        )
    )
    return checks


async def run_doctor(
    server_option: str | None,
    store: CredentialStore,
    client: httpx.AsyncClient | None = None,
    clock: Callable[[], float] = time.time,
) -> list[Check]:
    """Run all checks; never raises for an expected problem."""
    checks = _environment()
    checks.append(_keyring_check(store))
    file_check = _file_check(store)
    if file_check is not None:
        checks.append(file_check)
    try:
        server = resolve_server(server_option)
    except CliError as exc:
        checks.append(Check("server", Status.FAIL, exc.message))
        return checks
    checks.append(Check("server", Status.OK, f"Server: {server}"))
    owned = client is None
    http = client if client is not None else ApiClient.new_http_client()
    try:
        network, reachable = await _network(http, server, clock)
        checks.extend(network)
        if not reachable:
            checks.append(Check("login", Status.SKIP, "Skipped: server not reachable."))
            return checks
        checks.append(await _login_metadata(http, server))
        checks.extend(await _session(http, server, store, clock))
    finally:
        if owned:
            await http.aclose()
    return checks
