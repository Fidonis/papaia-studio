"""Read-only access to the filesystem bundle store.

Layout: ``<root>/<tenant>/<digest>/<bundle files>``. Only the control plane
writes into the store; the app-host mounts it read-only.

Path validation in :mod:`papaia_studio_app_host.content` already excludes ``..``
and hidden names, but the store does not rely on it: files are opened by
walking the directory tree with ``openat``-style calls (``dir_fd``) and
``O_NOFOLLOW`` on every component, so a symlink anywhere below the root (for
example planted in a bundle by a compromised writer) is never followed and
nothing outside the root can be reached. Only regular files below a size
limit are returned, which also rules out directory listings, devices and
FIFOs.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

__all__ = [
    "DEFAULT_MAX_FILE_BYTES",
    "BundleFile",
    "BundleStore",
    "FilesystemBundleStore",
]

DEFAULT_MAX_FILE_BYTES: Final = 10 * 1024 * 1024

_DIR_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
_FILE_FLAGS: Final = (
    os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
)


@dataclass(frozen=True, slots=True)
class BundleFile:
    """File content plus the metadata needed for response headers."""

    content: bytes


class BundleStore(Protocol):
    """Source of bundle files. Implementations must never follow symlinks."""

    def read(self, components: Sequence[str]) -> BundleFile | None:
        """Return the file at ``components`` (tenant, digest, path...) or ``None``."""

    def readable(self) -> bool:
        """Whether the store can currently be read (readiness probe)."""


class FilesystemBundleStore:
    """Bundle store on a local or mounted filesystem."""

    def __init__(self, root: str | os.PathLike[str], *, max_file_bytes: int) -> None:
        if max_file_bytes <= 0:
            raise ValueError("max_file_bytes must be positive")
        # The root itself may be a symlink or mount point chosen by the
        # operator; it is resolved once. Everything below is untrusted.
        self._root = Path(root).resolve(strict=False)
        self._max_file_bytes = max_file_bytes

    @property
    def root(self) -> Path:
        """Resolved root directory."""
        return self._root

    def readable(self) -> bool:
        """True when the root is a directory that can be opened."""
        try:
            fd = os.open(self._root, _DIR_FLAGS)
        except OSError:
            return False
        os.close(fd)
        return True

    def read(self, components: Sequence[str]) -> BundleFile | None:
        """Read one regular file without following symlinks at any level."""
        if not components or any(c in {"", ".", ".."} or "/" in c for c in components):
            return None
        try:
            dir_fd = os.open(self._root, _DIR_FLAGS)
        except OSError:
            return None
        try:
            for name in components[:-1]:
                next_fd = os.open(name, _DIR_FLAGS, dir_fd=dir_fd)
                os.close(dir_fd)
                dir_fd = next_fd
            return self._read_file(components[-1], dir_fd)
        except OSError:
            # ENOENT, ENOTDIR and ELOOP/EMLINK (a symlink hit O_NOFOLLOW) all
            # mean "not servable"; other errors are equally a 404 to the client.
            return None
        finally:
            os.close(dir_fd)

    def _read_file(self, name: str, dir_fd: int) -> BundleFile | None:
        fd = os.open(name, _FILE_FLAGS, dir_fd=dir_fd)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > self._max_file_bytes:
                return None
            chunks: list[bytes] = []
            remaining = self._max_file_bytes + 1
            while remaining > 0:
                chunk = os.read(fd, min(remaining, 1024 * 1024))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            content = b"".join(chunks)
            # Re-check after reading: the file may have grown since fstat.
            if len(content) > self._max_file_bytes:
                return None
            return BundleFile(content)
        finally:
            os.close(fd)
