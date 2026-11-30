"""In-memory app bundles and the only filesystem access of the core.

The check pipeline itself is pure and works on :class:`Bundle` (a mapping of
normalised relative paths to bytes). :meth:`Bundle.from_directory` exists so
that the CLI and the server run *the same* loader with the same limits: it
never follows symlinks, rejects paths that would escape the bundle and stops
reading once the size limits are clearly exceeded, so a hostile directory
cannot exhaust memory.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import MappingProxyType

from papaia_studio_core.checks.findings import CheckCode, Finding, Severity

__all__ = ["Bundle", "SizeLimits", "check_size", "normalize_bundle_path"]

_MAX_PATH_LENGTH = 512


@dataclass(frozen=True, slots=True)
class SizeLimits:
    """Bundle size limits (defaults suit static apps)."""

    max_file_bytes: int = 2 * 1024 * 1024
    max_total_bytes: int = 10 * 1024 * 1024
    max_files: int = 500


def normalize_bundle_path(path: str) -> str | None:
    """Normalised POSIX relative path, or ``None`` if the path is not acceptable."""
    if not path or "\x00" in path or "\\" in path or path.startswith("/"):
        return None
    raw_parts = path.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        return None
    parts = PurePosixPath(path).parts
    if len(path) > _MAX_PATH_LENGTH:
        return None
    return "/".join(parts)


@dataclass(frozen=True, slots=True)
class Bundle:
    """An immutable set of files plus findings raised while loading it."""

    files: Mapping[str, bytes] = field(default_factory=lambda: MappingProxyType({}))
    load_findings: tuple[Finding, ...] = ()

    @classmethod
    def from_mapping(cls, files: Mapping[str, bytes | str]) -> Bundle:
        """Build a bundle from ``{path: content}``; invalid paths become findings."""
        accepted: dict[str, bytes] = {}
        findings: list[Finding] = []
        for raw_path, content in files.items():
            path = normalize_bundle_path(raw_path)
            if path is None:
                findings.append(
                    Finding(Severity.BLOCK, CheckCode.BUNDLE_INVALID_PATH, raw_path[:200])
                )
                continue
            accepted[path] = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        return cls(MappingProxyType(accepted), tuple(findings))

    @classmethod
    def from_directory(
        cls, root: str | os.PathLike[str], limits: SizeLimits | None = None
    ) -> Bundle:
        """Read a directory tree without following symlinks.

        Reading stops early once twice the file-count or total-size limit is
        reached; the size check then reports the bundle as too large.
        """
        limits = limits or SizeLimits()
        base = Path(root)
        if not base.is_dir():
            raise NotADirectoryError(str(base))
        accepted: dict[str, bytes] = {}
        findings: list[Finding] = []
        total = 0
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            current = Path(dirpath)
            for name in list(dirnames):
                if (current / name).is_symlink():
                    rel = (current / name).relative_to(base).as_posix()
                    findings.append(Finding(Severity.BLOCK, CheckCode.BUNDLE_SYMLINK, rel))
                    dirnames.remove(name)
            dirnames.sort()
            for name in sorted(filenames):
                full = current / name
                rel = full.relative_to(base).as_posix()
                info = full.lstat()
                if stat.S_ISLNK(info.st_mode):
                    findings.append(Finding(Severity.BLOCK, CheckCode.BUNDLE_SYMLINK, rel))
                    continue
                if not stat.S_ISREG(info.st_mode):
                    findings.append(Finding(Severity.BLOCK, CheckCode.BUNDLE_INVALID_PATH, rel))
                    continue
                if len(accepted) >= 2 * limits.max_files or total >= 2 * limits.max_total_bytes:
                    findings.append(Finding(Severity.BLOCK, CheckCode.SIZE_BUNDLE_TOO_LARGE, None))
                    return cls(MappingProxyType(accepted), tuple(findings))
                if info.st_size > limits.max_file_bytes:
                    # Record the size without reading the whole file.
                    findings.append(Finding(Severity.BLOCK, CheckCode.SIZE_FILE_TOO_LARGE, rel))
                    continue
                path = normalize_bundle_path(rel)
                if path is None:
                    findings.append(
                        Finding(Severity.BLOCK, CheckCode.BUNDLE_INVALID_PATH, rel[:200])
                    )
                    continue
                data = full.read_bytes()
                total += len(data)
                accepted[path] = data
        return cls(MappingProxyType(accepted), tuple(findings))

    @property
    def digest(self) -> str:
        """Content digest: sha256 over sorted ``path\\0sha256(content)\\n`` lines."""
        hasher = hashlib.sha256()
        for path in sorted(self.files):
            hasher.update(path.encode("utf-8"))
            hasher.update(b"\x00")
            hasher.update(hashlib.sha256(self.files[path]).hexdigest().encode("ascii"))
            hasher.update(b"\n")
        return hasher.hexdigest()

    def text(self, path: str) -> str | None:
        """Decoded text of a file, or ``None`` for binary or missing files."""
        data = self.files.get(path)
        if data is None or b"\x00" in data[:8192]:
            return None
        return data.decode("utf-8", errors="replace")

    def __contains__(self, path: object) -> bool:
        return path in self.files


def check_size(bundle: Bundle, limits: SizeLimits) -> list[Finding]:
    """Per-file size, total size and file count limits."""
    findings: list[Finding] = []
    total = 0
    for path, data in bundle.files.items():
        total += len(data)
        if len(data) > limits.max_file_bytes:
            findings.append(Finding(Severity.BLOCK, CheckCode.SIZE_FILE_TOO_LARGE, path))
    if total > limits.max_total_bytes:
        findings.append(Finding(Severity.BLOCK, CheckCode.SIZE_BUNDLE_TOO_LARGE))
    if len(bundle.files) > limits.max_files:
        findings.append(Finding(Severity.BLOCK, CheckCode.SIZE_TOO_MANY_FILES))
    return findings
