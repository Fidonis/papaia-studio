"""Collect an app directory into a :class:`~papaia_studio_core.checks.Bundle`.

A working directory contains more than the app: version control metadata,
installed packages, editor files. The CLI therefore selects the files that
form the bundle and applies the same rules as the core loader to them (no
symlinks, regular files only, path normalisation, early stop at twice the
size limits). ``papaia-studio check`` and ``papaia-studio push`` use this function, so
the server receives and re-checks exactly the files that were checked
locally.

Excluded: every path segment starting with ``.`` (``.git``, ``.env``,
``.DS_Store``), ``node_modules`` and ``__pycache__``, plus glob patterns
from an optional ``.papaia-studioignore`` (one per line, ``#`` comments, matched
against the relative path and against each file name).
"""

from __future__ import annotations

import fnmatch
import os
import stat
from pathlib import Path
from types import MappingProxyType
from typing import Final

from papaia_studio_core.checks import Bundle, CheckCode, Finding, Severity, SizeLimits
from papaia_studio_core.checks.bundle import normalize_bundle_path

__all__ = ["ALWAYS_EXCLUDED", "IGNORE_FILE", "collect_bundle", "load_ignore_patterns"]

IGNORE_FILE: Final = ".papaia-studioignore"
ALWAYS_EXCLUDED: Final = frozenset({"node_modules", "__pycache__"})
_MAX_IGNORE_BYTES: Final = 64 * 1024


def load_ignore_patterns(app_dir: Path) -> tuple[str, ...]:
    """Patterns from ``.papaia-studioignore`` (empty when absent or unreadable)."""
    path = app_dir / IGNORE_FILE
    try:
        if path.is_symlink() or path.stat().st_size > _MAX_IGNORE_BYTES:
            return ()
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return ()
    return tuple(
        line.strip().rstrip("/")
        for line in lines
        if line.strip() and not line.lstrip().startswith("#")
    )


def _excluded(rel: str, name: str, patterns: tuple[str, ...]) -> bool:
    if name.startswith(".") or name in ALWAYS_EXCLUDED:
        return True
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(name, p) for p in patterns)


def collect_bundle(app_dir: Path, limits: SizeLimits | None = None) -> Bundle:
    """Read the bundle files of ``app_dir`` (see module docstring for the rules)."""
    limits = limits or SizeLimits()
    if not app_dir.is_dir():
        raise NotADirectoryError(str(app_dir))
    patterns = load_ignore_patterns(app_dir)
    files: dict[str, bytes] = {}
    findings: list[Finding] = []
    total = 0
    for dirpath, dirnames, filenames in os.walk(app_dir, followlinks=False):
        current = Path(dirpath)
        for name in sorted(dirnames):
            full = current / name
            rel = full.relative_to(app_dir).as_posix()
            if _excluded(rel, name, patterns):
                dirnames.remove(name)
            elif full.is_symlink():
                findings.append(Finding(Severity.BLOCK, CheckCode.BUNDLE_SYMLINK, rel))
                dirnames.remove(name)
        dirnames.sort()
        for name in sorted(filenames):
            full = current / name
            rel = full.relative_to(app_dir).as_posix()
            if _excluded(rel, name, patterns):
                continue
            info = full.lstat()
            if stat.S_ISLNK(info.st_mode):
                findings.append(Finding(Severity.BLOCK, CheckCode.BUNDLE_SYMLINK, rel))
                continue
            path = normalize_bundle_path(rel)
            if path is None or not stat.S_ISREG(info.st_mode):
                findings.append(Finding(Severity.BLOCK, CheckCode.BUNDLE_INVALID_PATH, rel[:200]))
                continue
            if len(files) >= 2 * limits.max_files or total >= 2 * limits.max_total_bytes:
                findings.append(Finding(Severity.BLOCK, CheckCode.SIZE_BUNDLE_TOO_LARGE))
                return Bundle(MappingProxyType(files), tuple(findings))
            if info.st_size > limits.max_file_bytes:
                findings.append(Finding(Severity.BLOCK, CheckCode.SIZE_FILE_TOO_LARGE, rel))
                continue
            data = full.read_bytes()
            total += len(data)
            files[path] = data
    return Bundle(MappingProxyType(files), tuple(findings))
