"""Release bundles: normalised archive, content digest and the bundle store.

The release digest is the SHA-256 of a **normalised tar** of the bundle:
POSIX pax format, entries sorted by path, regular files only, mode 0644,
uid/gid 0, empty user/group names and mtime 0. The same files therefore
always produce the same digest, on any machine and with any checkout time,
and the digest can be recomputed from an exported archive by third parties
with standard tools.

The app-host serves bundles from ``<bundle_root>/<tenant>/<digest>/<path>``.
Writes are atomic: files go to a temporary sibling directory that is renamed
into place, so the app-host never serves a half-written release. Content is
addressed by digest, so an existing directory is never overwritten.
"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import tarfile
import tempfile
from collections.abc import Mapping
from pathlib import Path

from papaia_studio_core.checks.bundle import normalize_bundle_path

__all__ = ["BundleStore", "normalized_tar", "release_digest"]


def normalized_tar(files: Mapping[str, bytes]) -> bytes:
    """Deterministic tar archive of ``files``."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(files):
            normalized = normalize_bundle_path(path)
            if normalized is None or normalized != path:
                raise ValueError("bundle paths must be normalised")
            data = files[path]
            info = tarfile.TarInfo(name=path)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.type = tarfile.REGTYPE
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def release_digest(files: Mapping[str, bytes]) -> str:
    """SHA-256 (hex) of :func:`normalized_tar`."""
    return hashlib.sha256(normalized_tar(files)).hexdigest()


class BundleStore:
    """Filesystem bundle store shared with the app-host (read-only there)."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def path(self, tenant: str, digest: str) -> Path:
        """Directory of one release bundle."""
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):  # noqa: PLR2004
            raise ValueError("invalid digest")
        return self._root / tenant / digest

    def exists(self, tenant: str, digest: str) -> bool:
        """True when the bundle directory is present."""
        return self.path(tenant, digest).is_dir()

    def write(self, tenant: str, digest: str, files: Mapping[str, bytes]) -> Path:
        """Write a bundle atomically; verifies the digest before publishing it."""
        if release_digest(files) != digest:
            raise ValueError("bundle content does not match its digest")
        target = self.path(tenant, digest)
        if target.is_dir():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{digest[:12]}-", dir=target.parent))
        try:
            for path, data in files.items():
                destination = staging / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                with open(destination, "xb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                destination.chmod(0o444)
            try:
                # Rename while still writable: moving a directory updates its
                # ".." entry, which some filesystems refuse for 0555 directories.
                staging.rename(target)
            except OSError:
                # Another replica published the same content first.
                if not target.is_dir():
                    raise
            else:
                for directory, _, _ in os.walk(target, topdown=False):
                    Path(directory).chmod(0o555)
        finally:
            if staging.exists():
                staging.chmod(0o755)
                for directory, _, _ in os.walk(staging):
                    Path(directory).chmod(0o755)
                shutil.rmtree(staging, ignore_errors=True)
        return target

    def remove(self, tenant: str, digest: str) -> bool:
        """Delete a bundle for good; ``False`` when it was not there.

        The directory is first renamed away (one atomic step, so the app-host
        never serves half a bundle), then made writable and removed.
        """
        target = self.path(tenant, digest)
        if not target.is_dir():
            return False
        doomed = target.parent / f".{digest[:12]}-erased-{os.urandom(4).hex()}"
        target.chmod(0o755)
        target.rename(doomed)
        _remove_tree(doomed)
        return True

    def read(self, tenant: str, digest: str) -> dict[str, bytes]:
        """Read a bundle back (for exports and verification)."""
        base = self.path(tenant, digest)
        result: dict[str, bytes] = {}
        for directory, _, names in os.walk(base):
            for name in names:
                full = Path(directory) / name
                result[full.relative_to(base).as_posix()] = full.read_bytes()
        return result


def _remove_tree(root: Path) -> None:
    """Remove a tree whose directories were made read-only on publishing."""
    for directory, _, _ in os.walk(root):
        Path(directory).chmod(0o755)
    shutil.rmtree(root)
