"""Turning an uploaded ZIP archive or a set of files into a bundle (M5, ADR-0038).

People who build an app with a chat assistant end up with a folder or a single
HTML file. The control plane (``POST /api/v1/apps:import``) and the CLI
(``papaia-studio import``) use this module so both apply the same limits and
produce the same bundle from the same upload.

An archive is hostile input until proven otherwise. The reader therefore

* never trusts the sizes in the archive directory: it counts bytes while
  decompressing and stops at the limit (zip bombs, ``import_too_large``);
* refuses a compression ratio above 100 for any entry
  (``import_compression_ratio``);
* refuses absolute paths, ``..``, drive letters, backslashes, symlinks,
  devices and encrypted entries (``import_path_invalid``);
* normalises names to NFC and refuses names that collide case-insensitively
  (``import_duplicate_path``), because the bundle store and some file
  systems would otherwise merge or overwrite them;
* drops ``.git/``, ``node_modules/`` and ``__MACOSX/`` with an info finding.

After reading, :func:`prepare_import` strips a single top-level folder, turns
a single HTML file into ``index.html`` and writes a minimal private manifest
when none exists. Every regular check of the pipeline then runs on the result;
an import is an ordinary commit and never a release.
"""

from __future__ import annotations

import io
import re
import stat
import unicodedata
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Final, Literal

import yaml

from papaia_studio_core.checks.bundle import normalize_bundle_path
from papaia_studio_core.checks.findings import CheckCode, Finding, Severity
from papaia_studio_core.manifest import API_VERSION, MANIFEST_FILENAME, SLUG_PATTERN

__all__ = [
    "DROPPED_DIRECTORIES",
    "ImportLimits",
    "ImportRefusedError",
    "ImportProblemCode",
    "ManifestDefaults",
    "PreparedImport",
    "UploadedFiles",
    "minimal_manifest_text",
    "prepare_import",
    "read_archive",
    "read_files",
]

ImportProblemCode = Literal[
    "import_too_large",
    "import_too_many_files",
    "import_compression_ratio",
    "import_path_invalid",
    "import_duplicate_path",
]

#: Folders that never belong into an app and are left out with an info finding.
DROPPED_DIRECTORIES: Final = frozenset({".git", "node_modules", "__MACOSX"})
_DROPPED_FOLDED: Final = frozenset(d.casefold() for d in DROPPED_DIRECTORIES)
#: Names Windows maps to devices; a file named like this cannot be written
#: or checked out there, and some tools treat it as the device (RT-14).
_WINDOWS_RESERVED: Final = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
_CHUNK: Final = 64 * 1024
_HTML_SUFFIXES: Final = frozenset({".html", ".htm"})


class ImportRefusedError(ValueError):
    """The upload is refused; ``code`` is the problem code of the API."""

    def __init__(self, code: ImportProblemCode, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code: ImportProblemCode = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ImportLimits:
    """Upload limits (contract M5). The bundle limits of the pipeline apply afterwards."""

    max_compressed_bytes: int = 10 * 1024 * 1024
    max_uncompressed_bytes: int = 25 * 1024 * 1024
    max_entries: int = 500
    max_ratio: int = 100


@dataclass(frozen=True, slots=True)
class UploadedFiles:
    """Files read from an upload, before the single-folder and manifest rules."""

    files: Mapping[str, bytes]
    dropped: tuple[str, ...] = ()


def _unsafe_part(part: str) -> bool:
    """A path segment that some file system or tool would read differently.

    Control characters hide parts of a name in reviews and logs; Windows
    silently strips trailing dots and spaces (``index.html.`` becomes
    ``index.html``, a second file of the same name) and maps reserved device
    names, with or without an extension (RT-14, third review round).
    """
    if any(unicodedata.category(c) in {"Cc", "Cf"} for c in part):
        return True
    if part != part.rstrip(". ") and part not in {".", ".."}:
        return True
    return part.split(".", 1)[0].casefold() in _WINDOWS_RESERVED


def _check_name(raw: str) -> str:
    """NFC-normalised relative path or :class:`ImportRefusedError`."""
    name = unicodedata.normalize("NFC", raw)
    if (
        "\\" in name
        or (len(name) >= 2 and name[1] == ":")  # noqa: PLR2004 - drive letter "C:"
        or normalize_bundle_path(name.rstrip("/")) is None
        or any(_unsafe_part(part) for part in name.rstrip("/").split("/"))
    ):
        raise ImportRefusedError("import_path_invalid", "a file name is not a safe relative path")
    return name


def _dropped_part(name: str) -> str | None:
    """The first dropped directory in ``name``, compared case-insensitively.

    ``.GIT/config`` or ``Node_Modules/x`` are the same directories on
    case-insensitive file systems and must not slip through (RT-14).
    """
    return next((p for p in name.split("/") if p.casefold() in _DROPPED_FOLDED), None)


def _dropped(name: str) -> bool:
    return _dropped_part(name) is not None


class _Collector:
    """Applies the duplicate, count and size rules shared by archives and file lists."""

    def __init__(self, limits: ImportLimits) -> None:
        self.limits = limits
        self.files: dict[str, bytes] = {}
        self.folded: set[str] = set()
        self.dropped: set[str] = set()
        self.total = 0

    def add(self, name: str, data: bytes) -> None:
        if _dropped(name):
            first = _dropped_part(name)
            if first is not None:
                self.dropped.add(first)
            return
        key = name.casefold()
        if key in self.folded:
            raise ImportRefusedError("import_duplicate_path", "two files differ only in case")
        self.folded.add(key)
        if len(self.files) >= self.limits.max_entries:
            raise ImportRefusedError("import_too_many_files", "the upload has too many files")
        self.total += len(data)
        if self.total > self.limits.max_uncompressed_bytes:
            raise ImportRefusedError("import_too_large", "the unpacked upload is too large")
        self.files[name] = data

    def result(self) -> UploadedFiles:
        return UploadedFiles(dict(sorted(self.files.items())), tuple(sorted(self.dropped)))


def _is_symlink_or_device(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    if stat.S_IFMT(mode) == 0:
        return False  # many writers store permission bits only
    return not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))


def _read_entry(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo, budget: int, limits: ImportLimits
) -> bytes:
    """Decompress one entry, counting real bytes against the remaining budget."""
    chunks: list[bytes] = []
    size = 0
    with archive.open(info) as handle:
        while True:
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > budget:
                raise ImportRefusedError("import_too_large", "the unpacked upload is too large")
            compressed = max(info.compress_size, 1)
            if size > limits.max_ratio * compressed and size > _CHUNK:
                raise ImportRefusedError(
                    "import_compression_ratio", "an entry is compressed suspiciously well"
                )
            chunks.append(chunk)
    return b"".join(chunks)


def read_archive(data: bytes, limits: ImportLimits | None = None) -> UploadedFiles:
    """Read a ZIP archive under the import limits (see the module docstring)."""
    limits = limits or ImportLimits()
    if len(data) > limits.max_compressed_bytes:
        raise ImportRefusedError("import_too_large", "the archive is too large")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ImportRefusedError(
            "import_path_invalid", "the file is not a readable ZIP archive"
        ) from exc
    collector = _Collector(limits)
    with archive:
        entries = archive.infolist()
        if len(entries) > 2 * limits.max_entries:
            raise ImportRefusedError("import_too_many_files", "the upload has too many files")
        for info in entries:
            if info.flag_bits & 0x1:
                raise ImportRefusedError(
                    "import_path_invalid", "encrypted entries are not supported"
                )
            if _is_symlink_or_device(info):
                raise ImportRefusedError("import_path_invalid", "links and devices are not allowed")
            name = _check_name(info.filename)
            if info.is_dir():
                continue
            if _dropped(name):
                collector.add(name, b"")
                continue
            budget = limits.max_uncompressed_bytes - collector.total
            try:
                content = _read_entry(archive, info, budget, limits)
            except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError) as exc:
                raise ImportRefusedError("import_path_invalid", "an entry cannot be read") from exc
            collector.add(name, content)
    return collector.result()


def read_files(
    parts: Iterable[tuple[str, bytes]], limits: ImportLimits | None = None
) -> UploadedFiles:
    """Read a multi-file (folder) upload; each part's name is its relative path."""
    limits = limits or ImportLimits()
    collector = _Collector(limits)
    for raw, content in parts:
        collector.add(_check_name(raw), content)
    return collector.result()


# ---------------------------------------------------------------------------
# Preparing the bundle
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ManifestDefaults:
    """What a generated manifest says: a private app without data access."""

    slug: str
    name: str
    team: str
    purpose: str | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(SLUG_PATTERN, self.slug):
            raise ValueError("slug does not match the manifest slug pattern")
        if not 1 <= len(self.name) <= 120:  # noqa: PLR2004 - manifest name length
            raise ValueError("name must have 1 to 120 characters")


def minimal_manifest_text(defaults: ManifestDefaults, entry: str = "index.html") -> str:
    """A minimal manifest: reach ``private``, no permissions (contract M5)."""
    metadata: dict[str, object] = {
        "slug": defaults.slug,
        "name": defaults.name,
        "team": defaults.team,
    }
    if defaults.purpose:
        metadata["purpose"] = defaults.purpose
    document = {
        "apiVersion": API_VERSION,
        "kind": "App",
        "metadata": metadata,
        "spec": {"entry": entry, "visibility": {"reach": "private"}, "permissions": []},
    }
    header = (
        "# Generated on import: the app is private and declares no data access.\n"
        "# Add a purpose and the permissions it needs before you share it.\n"
    )
    return header + yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


@dataclass(frozen=True, slots=True)
class PreparedImport:
    """The bundle files of an import plus what was done to them."""

    files: Mapping[str, bytes]
    entry: str
    manifest_generated: bool
    findings: tuple[Finding, ...] = field(default_factory=tuple)


def _strip_single_folder(files: Mapping[str, bytes]) -> dict[str, bytes]:
    tops = {name.split("/", 1)[0] for name in files}
    if len(tops) == 1 and all("/" in name for name in files):
        prefix = next(iter(tops)) + "/"
        return {name[len(prefix) :]: data for name, data in files.items()}
    return dict(files)


def _entry(files: Mapping[str, bytes]) -> str:
    if "index.html" in files:
        return "index.html"
    html = sorted(n for n in files if PurePosixPath(n).suffix.lower() in _HTML_SUFFIXES)
    return html[0] if html else "index.html"


def prepare_import(upload: UploadedFiles, defaults: ManifestDefaults) -> PreparedImport:
    """Apply the import rules of the contract (section 4, M5) to an upload."""
    findings: list[Finding] = [
        Finding(Severity.INFO, CheckCode.IMPORT_DROPPED, None, None, folder)
        for folder in upload.dropped
    ]
    files = _strip_single_folder(upload.files)
    if len(files) == 1:
        (only,) = files
        if PurePosixPath(only).suffix.lower() in _HTML_SUFFIXES and only != "index.html":
            files = {"index.html": files[only]}
            findings.append(Finding(Severity.INFO, CheckCode.IMPORT_SINGLE_HTML, "index.html"))
    entry = _entry(files)
    generated = MANIFEST_FILENAME not in files
    if generated:
        files[MANIFEST_FILENAME] = minimal_manifest_text(defaults, entry).encode("utf-8")
        findings.append(
            Finding(Severity.INFO, CheckCode.IMPORT_MANIFEST_GENERATED, MANIFEST_FILENAME)
        )
    return PreparedImport(dict(sorted(files.items())), entry, generated, tuple(findings))
