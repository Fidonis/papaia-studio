"""Which block runtime an app carries, and how it gets the current one (ADR-0119).

Every block app vendors the block runtime and the SDK (``vendor/papaia-studio-blocks/``,
``vendor/papaia-studio-sdk/``). A draft keeps the copy it was built with, so a fix of the
runtime reaches an existing app only when its owners bring the new copy in.

Two lists in ``papaia_studio_core/vetted/`` name the runtime by the SHA-384 of its code:

* ``block-runtime.json``: the runtime of each version, the newest being the one this
  release ships (ADR-0089; ``shows_only`` relies on it);
* ``block-runtime-history.json``: earlier builds the repository replaced, and the lines
  of ``packages/blocks/CHANGELOG.md`` per version.

:func:`runtime_state` compares the code of a bundle with both: the current copy, an
earlier vetted copy ("outdated"), or code nobody vetted ("unknown"). :func:`upgrade`
swaps an outdated copy for the current one and leaves every other file alone. The new
files come from the catalog that ships with Studio (every bundle there carries the
current runtime) and are verified against ``block-runtime.json`` before they are used.
Nothing here commits or releases; the control plane makes the result a draft commit
that goes through the checks and the review as every other change.
"""

from __future__ import annotations

import functools
import hashlib
import io
import json
import re
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from typing import Final

__all__ = [
    "BLOCKS_PREFIX",
    "RUNTIME_PREFIXES",
    "SDK_PREFIX",
    "UNRELEASED",
    "Build",
    "RuntimeState",
    "RuntimeStatus",
    "RuntimeUpgradeError",
    "build_id",
    "changes_since",
    "current_build",
    "current_files",
    "known_builds",
    "runtime_state",
    "upgrade",
]

BLOCKS_PREFIX: Final = "vendor/papaia-studio-blocks/"
SDK_PREFIX: Final = "vendor/papaia-studio-sdk/"
#: Folders of the block runtime and the SDK inside a bundle.
RUNTIME_PREFIXES: Final = (BLOCKS_PREFIX, SDK_PREFIX)
#: A vetted library folder (``vendor/<name>@<version>/``); the runtime brings its own.
_LIBRARY: Final = re.compile(
    r"^vendor/(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*@\d+\.\d+\.\d+/"
)
_VERSION: Final = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
#: Section of the change list for changes after the newest version.
UNRELEASED: Final = "Unreleased"
_MAX_CHANGES: Final = 40


class RuntimeStatus(StrEnum):
    """What runtime a bundle carries."""

    #: No runtime or SDK code at all (an app without the platform's packages).
    NONE = "none"
    #: The runtime this release ships.
    CURRENT = "current"
    #: An earlier runtime of this repository: vetted, but without the later fixes.
    OUTDATED = "outdated"
    #: Code in the runtime folders that matches no vetted build (changed by hand).
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Build:
    """One build of the runtime: its version and the SHA-384 of its code files."""

    version: str
    files: Mapping[str, str]

    @property
    def id(self) -> str:
        """Short, stable name of the build (see :func:`build_id`)."""
        return build_id(self.files)


@dataclass(frozen=True, slots=True)
class RuntimeState:
    """The runtime of one bundle compared with the current one."""

    status: RuntimeStatus
    #: Version of the bundle's runtime (its build's, else its ``VERSION`` file).
    version: str | None
    #: The vetted build the code equals, when it equals one.
    build: str | None
    current_version: str
    current_build: str
    #: Runtime files an upgrade would add, replace or remove.
    changed: tuple[str, ...] = ()

    @property
    def upgradable(self) -> bool:
        """Whether :func:`upgrade` applies."""
        return self.status is RuntimeStatus.OUTDATED


class RuntimeUpgradeError(ValueError):
    """The bundle cannot be upgraded; ``code`` names why."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def build_id(files: Mapping[str, str]) -> str:
    """First 12 hex digits of the SHA-256 over the sorted ``path digest`` lines."""
    text = "".join(f"{path} {files[path]}\n" for path in sorted(files))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _version_key(version: str) -> tuple[int, int, int]:
    match = _VERSION.match(version)
    return (int(match[1]), int(match[2]), int(match[3])) if match else (-1, -1, -1)


def _read(name: str) -> str:
    return resources.files("papaia_studio_core.vetted").joinpath(name).read_text(encoding="utf-8")


@functools.cache
def _record() -> tuple[tuple[Build, ...], tuple[Build, ...], Mapping[str, tuple[str, ...]]]:
    """Builds by version (oldest first), superseded builds and the change list."""
    releases: dict[str, dict[str, str]] = json.loads(_read("block-runtime.json"))
    history = json.loads(_read("block-runtime-history.json"))
    versions = tuple(
        Build(version, dict(files))
        for version, files in sorted(releases.items(), key=lambda kv: _version_key(kv[0]))
    )
    superseded = tuple(Build(str(b["version"]), dict(b["files"])) for b in history["superseded"])
    changes = {str(k): tuple(str(line) for line in v) for k, v in history["changes"].items()}
    return versions, superseded, changes


def current_build() -> Build:
    """The runtime this release ships (the newest version of ``block-runtime.json``)."""
    return _record()[0][-1]


def known_builds() -> tuple[Build, ...]:
    """Every vetted build, superseded ones first and the current one last."""
    versions, superseded, _ = _record()
    return (*superseded, *versions[:-1], versions[-1])


def _code(files: Mapping[str, bytes]) -> dict[str, str]:
    return {
        path: hashlib.sha384(content).hexdigest()
        for path, content in files.items()
        if path.startswith(RUNTIME_PREFIXES) and path.endswith(".js")
    }


def _prefixes(code: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(p for p in RUNTIME_PREFIXES if any(path.startswith(p) for path in code))


def _restricted(build: Build, prefixes: tuple[str, ...]) -> dict[str, str]:
    return {path: digest for path, digest in build.files.items() if path.startswith(prefixes)}


def _version_file(files: Mapping[str, bytes]) -> str | None:
    for prefix in RUNTIME_PREFIXES:
        raw = files.get(f"{prefix}VERSION")
        if raw is not None:
            text = raw.decode("utf-8", "replace").strip()
            if _VERSION.match(text):
                return text
    return None


def runtime_state(files: Mapping[str, bytes]) -> RuntimeState:
    """The runtime of ``files`` compared with the current and the earlier vetted builds."""
    current = current_build()
    code = _code(files)
    if not code:
        return RuntimeState(RuntimeStatus.NONE, None, None, current.version, current.id)
    prefixes = _prefixes(code)
    target = _restricted(current, prefixes)
    if code == target:
        return RuntimeState(
            RuntimeStatus.CURRENT, current.version, current.id, current.version, current.id
        )
    builds = known_builds()
    known: dict[str, set[str]] = {}
    for build in builds:
        for path, digest in build.files.items():
            known.setdefault(path, set()).add(digest)
    if not all(digest in known.get(path, ()) for path, digest in code.items()):
        return RuntimeState(
            RuntimeStatus.UNKNOWN, _version_file(files), None, current.version, current.id
        )
    match = next((b for b in reversed(builds) if _restricted(b, prefixes) == code), None)
    fresh = current_files()
    changed = sorted(
        {path for path in files if path.startswith(prefixes) and path not in fresh}
        | {
            path
            for path, content in fresh.items()
            if path.startswith(prefixes) and files.get(path) != content
        }
    )
    return RuntimeState(
        RuntimeStatus.OUTDATED,
        match.version if match is not None else _version_file(files),
        match.id if match is not None else None,
        current.version,
        current.id,
        tuple(changed),
    )


def _bundle_runtime(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {
            info.filename: archive.read(info)
            for info in archive.infolist()
            if not info.is_dir()
            and (info.filename.startswith(RUNTIME_PREFIXES) or _LIBRARY.match(info.filename))
        }


@functools.cache
def _current_files() -> tuple[tuple[str, bytes], ...]:
    # Imported here: the catalog module is large and only the upgrade needs it.
    from papaia_studio_core.app_catalog import (  # noqa: PLC0415
        builtin_bundle,
        builtin_index,
    )

    target = current_build().files
    for entry in builtin_index().apps:
        files = _bundle_runtime(builtin_bundle(entry))
        if _code(files) == target:
            return tuple(sorted(files.items()))
    raise RuntimeUpgradeError(
        "block_runtime_unavailable",
        "No bundle of the built-in catalog carries the current runtime.",
    )


def current_files() -> dict[str, bytes]:
    """Every file of the current runtime, the SDK and the libraries the runtime uses.

    Taken from a bundle of the built-in catalog whose code equals the current build.
    """
    return dict(_current_files())


def upgrade(files: Mapping[str, bytes]) -> dict[str, bytes]:
    """``files`` with the current runtime in place of an outdated one.

    Only the runtime folders the app already has are replaced (an app with the SDK alone
    gets no block runtime); old files there that the current runtime no longer has are
    removed. A block app also gets the library folders the current runtime uses. Every
    other file, the app's own code, screens and manifest included, stays as it is.
    """
    state = runtime_state(files)
    if state.status is RuntimeStatus.CURRENT:
        raise RuntimeUpgradeError("block_runtime_current", "The app has the current runtime.")
    if state.status is RuntimeStatus.NONE:
        raise RuntimeUpgradeError("block_runtime_none", "The app has no block runtime.")
    if state.status is RuntimeStatus.UNKNOWN:
        raise RuntimeUpgradeError(
            "block_runtime_unknown",
            "The runtime folders hold code that matches no vetted build; it is not replaced.",
        )
    prefixes = _prefixes(_code(files))
    fresh = current_files()
    result = {path: content for path, content in files.items() if not path.startswith(prefixes)}
    libraries = BLOCKS_PREFIX in prefixes
    for path, content in fresh.items():
        runtime = path.startswith(RUNTIME_PREFIXES)
        if path.startswith(prefixes) or (libraries and not runtime):
            result[path] = content
    return result


def changes_since(version: str | None) -> list[tuple[str, tuple[str, ...]]]:
    """Change lines of the runtime after ``version`` up to now, newest first.

    Every version above ``version`` up to the current one counts, and the changes not yet
    in a version. An unknown ``version`` gets the changes not yet in a version only.
    """
    _, _, changes = _record()
    current = _version_key(current_build().version)
    since = _version_key(version) if version is not None else current
    picked: list[tuple[str, tuple[str, ...]]] = []
    if changes.get(UNRELEASED):
        picked.append((UNRELEASED, changes[UNRELEASED]))
    for name in sorted((k for k in changes if k != UNRELEASED), key=_version_key, reverse=True):
        if since < _version_key(name) <= current and changes[name]:
            picked.append((name, changes[name]))
    total = 0
    bounded: list[tuple[str, tuple[str, ...]]] = []
    for name, lines in picked:
        room = _MAX_CHANGES - total
        if room <= 0:
            break
        bounded.append((name, lines[:room]))
        total += len(lines[:room])
    return bounded
