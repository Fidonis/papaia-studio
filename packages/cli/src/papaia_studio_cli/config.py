"""Local CLI configuration: which papaia Studio server to talk to and where to keep state.

Resolution order for the server URL (first wins): explicit ``--server``
option, ``PAPAIA_STUDIO_SERVER`` environment variable, the server remembered by
the last ``papaia-studio login``. The configuration directory is
``PAPAIA_STUDIO_CONFIG_DIR`` or ``$XDG_CONFIG_HOME/papaia-studio`` (default
``~/.config/papaia-studio``) on every operating system, so that documentation and
support answers are the same everywhere.

Server URLs must use ``https``. Plain ``http`` is accepted only for loopback
hosts, because a bearer token sent over plain HTTP to another host could be
read on the network.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit, urlunsplit

from papaia_studio_cli.errors import CliError

__all__ = [
    "CONFIG_FILENAME",
    "Settings",
    "atomic_write_private",
    "config_dir",
    "normalize_server_url",
    "resolve_server",
]

CONFIG_FILENAME: Final = "config.json"
_LOOPBACK_NAMES: Final = frozenset({"localhost"})


def config_dir() -> Path:
    """Directory for CLI configuration and the credential fallback file."""
    explicit = os.environ.get("PAPAIA_STUDIO_CONFIG_DIR")
    if explicit:
        return Path(explicit)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "papaia-studio"


def _is_loopback(host: str) -> bool:
    if host in _LOOPBACK_NAMES or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def normalize_server_url(raw: str) -> str:
    """Validate a server URL and return it without trailing slash, query or fragment."""
    parts = urlsplit(raw.strip())
    host = parts.hostname or ""
    if parts.scheme not in {"https", "http"} or not host:
        raise CliError(
            "The server address must look like https://tools.example.com. Check the address "
            "and try again."
        )
    if parts.scheme == "http" and not _is_loopback(host):
        raise CliError(
            "The server address must use https. Plain http is only allowed for a server on "
            "this computer (localhost)."
        )
    if parts.username or parts.password:
        raise CliError("The server address must not contain a user name or password.")
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


@dataclass(frozen=True, slots=True)
class Settings:
    """Persisted CLI settings (no secrets; tokens live in the credential store)."""

    server: str | None = None

    @classmethod
    def load(cls, directory: Path | None = None) -> Settings:
        """Read settings; a missing or unreadable file yields defaults."""
        path = (directory or config_dir()) / CONFIG_FILENAME
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        server = data.get("server") if isinstance(data, dict) else None
        return cls(server=server if isinstance(server, str) else None)

    def save(self, directory: Path | None = None) -> None:
        """Write settings atomically with owner-only permissions."""
        atomic_write_private(
            (directory or config_dir()) / CONFIG_FILENAME,
            json.dumps({"server": self.server}, indent=2) + "\n",
        )


def resolve_server(option: str | None, directory: Path | None = None) -> str:
    """Server URL from option, environment or settings; fails with guidance if unknown."""
    candidate = option or os.environ.get("PAPAIA_STUDIO_SERVER") or Settings.load(directory).server
    if not candidate:
        raise CliError(
            "No papaia Studio server is configured. Run 'papaia-studio login --server "
            "https://tools.example.com' or set PAPAIA_STUDIO_SERVER."
        )
    return normalize_server_url(candidate)


def atomic_write_private(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically; the file is readable by the owner only.

    The temporary file is created with mode 0600 from the start (never widened
    afterwards), and the directory with 0700, so that no other local user can
    read a token even for a moment.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise
