"""Storage of the CLI session token.

The token from ``papaia-studio login`` is an opaque, revocable gateway session token
limited to author actions (spec section 8, threat model TB10). It is stored in
the operating system's keyring (macOS Keychain, Windows Credential Locker,
Secret Service on Linux). Where no keyring is available, for example on a
headless build host, it falls back to ``credentials.json`` in the
configuration directory, written atomically with mode 0600.

``PAPAIA_STUDIO_TOKEN`` overrides the store for non-interactive use (CI). The token
value is never printed, logged or put into an error message.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final, Protocol

import keyring
import keyring.errors

from papaia_studio_cli.config import atomic_write_private, config_dir

__all__ = [
    "CREDENTIALS_FILENAME",
    "KEYRING_SERVICE",
    "CredentialStore",
    "StoredToken",
    "default_store",
]

KEYRING_SERVICE: Final = "papaia-studio"
CREDENTIALS_FILENAME: Final = "credentials.json"
_EXPIRY_MARGIN_SECONDS: Final = 30


@dataclass(frozen=True, slots=True)
class StoredToken:
    """A session token and what is needed to renew it."""

    access_token: str
    expires_at: float | None = None
    refresh_token: str | None = None

    def is_expired(self, now: float) -> bool:
        """True when the token expires within the safety margin."""
        return self.expires_at is not None and now >= self.expires_at - _EXPIRY_MARGIN_SECONDS

    def to_json(self) -> str:
        """Serialised form for the keyring or the fallback file."""
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def from_mapping(cls, data: Any) -> StoredToken | None:
        """Parse a stored token; anything malformed is treated as no token."""
        if not isinstance(data, dict):
            return None
        access = data.get("access_token")
        expires = data.get("expires_at")
        refresh = data.get("refresh_token")
        if not isinstance(access, str) or not access:
            return None
        if expires is not None and not isinstance(expires, int | float):
            return None
        if refresh is not None and not isinstance(refresh, str):
            return None
        return cls(access, float(expires) if expires is not None else None, refresh)


class _Keyring(Protocol):
    def get_password(self, service_name: str, username: str) -> str | None: ...
    def set_password(self, service_name: str, username: str, password: str) -> None: ...
    def delete_password(self, service_name: str, username: str) -> None: ...


class CredentialStore:
    """Keyring first, private file second.

    ``backend`` is injectable for tests; by default the ``keyring`` module is
    used. A keyring that is missing or fails is not an error: the store
    silently uses the file and :attr:`last_location` says where the token went,
    so ``papaia-studio login`` can tell the person.
    """

    def __init__(
        self,
        directory: Path | None = None,
        backend: _Keyring | None = None,
        environ: Callable[[str], str | None] = os.environ.get,
    ) -> None:
        self._directory = directory
        self._backend: _Keyring = backend if backend is not None else keyring
        self._environ = environ
        self.last_location: str | None = None

    @property
    def file_path(self) -> Path:
        """Location of the fallback file."""
        return (self._directory or config_dir()) / CREDENTIALS_FILENAME

    # -- keyring -----------------------------------------------------------
    def _keyring_get(self, server: str) -> str | None:
        try:
            return self._backend.get_password(KEYRING_SERVICE, server)
        except keyring.errors.KeyringError:
            return None

    def _keyring_set(self, server: str, value: str) -> bool:
        try:
            self._backend.set_password(KEYRING_SERVICE, server, value)
        except keyring.errors.KeyringError:
            return False
        return True

    def _keyring_delete(self, server: str) -> None:
        try:
            self._backend.delete_password(KEYRING_SERVICE, server)
        except keyring.errors.KeyringError:
            return

    # -- file --------------------------------------------------------------
    def _read_file(self) -> dict[str, Any]:
        path = self.file_path
        try:
            info = path.lstat()
        except FileNotFoundError:
            return {}
        # Never trust a file other local users could have written or read.
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_file(self, data: dict[str, Any]) -> None:
        if data:
            atomic_write_private(self.file_path, json.dumps(data, indent=2) + "\n")
        else:
            self.file_path.unlink(missing_ok=True)

    # -- public API --------------------------------------------------------
    def load(self, server: str) -> StoredToken | None:
        """Token for ``server``: environment override, keyring, then file."""
        override = self._environ("PAPAIA_STUDIO_TOKEN")
        if override:
            return StoredToken(override)
        raw = self._keyring_get(server)
        if raw is not None:
            try:
                return StoredToken.from_mapping(json.loads(raw))
            except ValueError:
                return None
        return StoredToken.from_mapping(self._read_file().get(server))

    def save(self, server: str, token: StoredToken) -> str:
        """Store the token; returns ``"keyring"`` or the fallback file path."""
        if self._keyring_set(server, token.to_json()):
            # A stale fallback copy must not outlive a newer keyring entry.
            data = self._read_file()
            if data.pop(server, None) is not None:
                self._write_file(data)
            self.last_location = "keyring"
        else:
            data = self._read_file()
            data[server] = json.loads(token.to_json())
            self._write_file(data)
            self.last_location = str(self.file_path)
        return self.last_location

    def delete(self, server: str) -> None:
        """Forget the token for ``server`` everywhere."""
        self._keyring_delete(server)
        data = self._read_file()
        if data.pop(server, None) is not None:
            self._write_file(data)


def default_store() -> CredentialStore:
    """Store bound to the configured directory and the system keyring."""
    return CredentialStore()
