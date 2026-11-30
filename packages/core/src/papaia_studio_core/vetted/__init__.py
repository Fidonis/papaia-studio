"""Vetted libraries (S3, ADR-0038).

People generate apps with chat assistants, and those apps load chart and UI
libraries from public CDNs, which the sandbox blocks. The platform therefore
offers a short list of libraries that are known to run in the app sandbox
under Trusted Types, with the exact files and their SHA-384 hashes
(``libraries.yaml`` next to this module).

An app vendors such a library under ``vendor/<name>@<version>/<file>``. The
check pipeline recognises an unchanged copy by its hash, reports it as
``dependency.vetted_library`` (info) and does not scan it again: the file is
byte for byte the copy that was reviewed, so scanning it would only repeat
findings nobody can act on. A file in such a folder with any other content
blocks the release (``dependency.vetted_hash_mismatch``), so the folder name
cannot be used to smuggle unreviewed code past the scans. Runtime protection
(CSP, sandbox, prelude) applies to vetted files exactly as to all others.

The vendored files themselves are not part of this package; they live under
``templates/vendor-libs/`` of the repository. :class:`DirectoryVendorStore`
reads them from there for the automatic CDN-to-vendor fix and verifies every
file against the hash before handing it out.
"""

from __future__ import annotations

import functools
import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, TypeAdapter

from papaia_studio_core._yaml import load_yaml_document

if TYPE_CHECKING:
    from papaia_studio_core.checks.findings import Finding

__all__ = [
    "VENDOR_PREFIX",
    "CdnReference",
    "DirectoryVendorStore",
    "VendorStore",
    "VettedFile",
    "VettedLibrary",
    "check_vendor_files",
    "find_library",
    "load_vetted_libraries",
    "parse_cdn_url",
    "vendor_path",
    "vetted_exempt_paths",
]

VENDOR_PREFIX: Final = "vendor/"
_LIBRARY_NAME: Final = r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*"
_VERSION: Final = r"\d+\.\d+\.\d+"
_VENDOR_PATH: Final = re.compile(
    rf"^vendor/(?P<name>{_LIBRARY_NAME})@(?P<version>{_VERSION})/(?P<file>.+)$"
)
#: Licence and notice files may sit next to a vendored library; they are text
#: and scanned like any other file, but they never count as a mismatch.
_LICENCE_FILE: Final = re.compile(r"(?i)^(?:licen[cs]e|notice|copying)(?:[._-].*)?$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VettedFile(_Model):
    """One file of a vetted library, relative to the library folder."""

    path: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*$")]
    source: Annotated[str, Field(min_length=1, max_length=200)]
    sha384: Annotated[str, Field(pattern=r"^[0-9a-f]{96}$")]


class VettedLibrary(_Model):
    """A library that may be vendored into apps unchanged."""

    name: Annotated[str, Field(pattern=rf"^{_LIBRARY_NAME}$")]
    version: Annotated[str, Field(pattern=rf"^{_VERSION}$")]
    license: Annotated[str, Field(min_length=1, max_length=64)]
    purpose: Annotated[str, Field(min_length=1, max_length=200)]
    trusted_types_safe: StrictBool
    files: tuple[VettedFile, ...] = Field(min_length=1)

    @property
    def folder(self) -> str:
        """Folder name inside ``vendor/`` and ``templates/vendor-libs/``."""
        return f"{self.name}@{self.version}"

    def file(self, path: str) -> VettedFile | None:
        """The listed file at ``path`` (relative to the library folder)."""
        for item in self.files:
            if item.path == path:
                return item
        return None

    def primary(self, suffix: str) -> VettedFile | None:
        """First listed file with ``suffix`` (``.js`` or ``.css``)."""
        for item in self.files:
            if item.path.endswith(suffix):
                return item
        return None

    def to_dict(self) -> dict[str, Any]:
        """JSON form for the prompt pack and the builder tool (``VettedLibraryOut``)."""
        return {
            "name": self.name,
            "version": self.version,
            "license": self.license,
            "purpose": self.purpose,
            "trusted_types_safe": self.trusted_types_safe,
            "files": [
                {"path": f"{VENDOR_PREFIX}{self.folder}/{f.path}", "sha384": f.sha384}
                for f in self.files
            ],
        }


_LIBRARIES: Final = TypeAdapter(tuple[VettedLibrary, ...])


@functools.cache
def load_vetted_libraries() -> tuple[VettedLibrary, ...]:
    """The built-in list (cached; it is part of the release)."""
    text = (
        resources.files("papaia_studio_core.vetted")
        .joinpath("libraries.yaml")
        .read_text(encoding="utf-8")
    )
    data, _ = load_yaml_document(text)
    libraries = _LIBRARIES.validate_python(data)
    keys = [(lib.name, lib.version) for lib in libraries]
    if len(set(keys)) != len(keys):
        raise ValueError("vetted libraries must not repeat a name and version")
    return libraries


def find_library(
    name: str, version: str | None, libraries: Iterable[VettedLibrary] | None = None
) -> VettedLibrary | None:
    """The vetted entry for ``name`` (any vetted version when ``version`` is ``None``)."""
    pool = tuple(libraries) if libraries is not None else load_vetted_libraries()
    for library in pool:
        if library.name == name and (version is None or library.version == version):
            return library
    return None


def vendor_path(library: VettedLibrary, file: VettedFile) -> str:
    """Bundle path of a vendored file."""
    return f"{VENDOR_PREFIX}{library.folder}/{file.path}"


def _sha384(data: bytes) -> str:
    return hashlib.sha384(data).hexdigest()


def check_vendor_files(
    files: Mapping[str, bytes], libraries: Iterable[VettedLibrary] | None = None
) -> tuple[list[Finding], frozenset[str]]:
    """Findings for files under ``vendor/<name>@<version>/`` and the exempt paths.

    Folders of libraries that are not on the list are ordinary app files and
    are not looked at here.
    """
    # Imported here: the check pipeline imports this module, so a module-level
    # import of the checks package would be circular for callers that load
    # this module first (prompt pack, builder tools).
    from papaia_studio_core.checks.findings import (  # noqa: PLC0415
        CheckCode,
        Finding,
        Severity,
    )

    pool = tuple(libraries) if libraries is not None else load_vetted_libraries()
    findings: list[Finding] = []
    exempt: set[str] = set()
    for path in sorted(files):
        match = _VENDOR_PATH.match(path)
        if match is None:
            continue
        library = find_library(match["name"], match["version"], pool)
        if library is None:
            continue
        inner = match["file"]
        listed = library.file(inner)
        if listed is None and _LICENCE_FILE.match(inner.rsplit("/", 1)[-1]):
            continue
        if listed is not None and _sha384(files[path]) == listed.sha384:
            findings.append(
                Finding(
                    Severity.INFO, CheckCode.DEPENDENCY_VETTED_LIBRARY, path, None, library.folder
                )
            )
            exempt.add(path)
        else:
            findings.append(
                Finding(
                    Severity.BLOCK,
                    CheckCode.DEPENDENCY_VETTED_HASH_MISMATCH,
                    path,
                    None,
                    library.folder,
                )
            )
    return findings, frozenset(exempt)


def vetted_exempt_paths(
    files: Mapping[str, bytes], libraries: Iterable[VettedLibrary] | None = None
) -> frozenset[str]:
    """Paths of unchanged vetted files (exempt from pattern scans)."""
    return check_vendor_files(files, libraries)[1]


# ---------------------------------------------------------------------------
# CDN references (for the automatic fix of M5)
# ---------------------------------------------------------------------------

#: Alternative spellings that CDNs and generated code use for a vetted name.
_ALIASES: Final[Mapping[str, str]] = {
    "chart.js": "chart.js",
    "chartjs": "chart.js",
    "uplot": "uplot",
    "preact": "preact",
    "htm": "htm",
    "@picocss/pico": "@picocss/pico",
    "picocss": "@picocss/pico",
    "pico": "@picocss/pico",
}
_NPM_CDN_HOSTS: Final = frozenset({"cdn.jsdelivr.net", "unpkg.com"})
_CDNJS_HOST: Final = "cdnjs.cloudflare.com"


@dataclass(frozen=True, slots=True)
class CdnReference:
    """A library reference parsed from a CDN URL."""

    name: str
    version: str | None
    suffix: str  # ".js" or ".css"


def _suffix(path: str) -> str:
    return ".css" if path.lower().endswith(".css") else ".js"


def parse_cdn_url(url: str) -> CdnReference | None:  # noqa: PLR0911 - one return per layout
    """Recognise ``jsdelivr``/``unpkg`` (npm) and ``cdnjs`` URLs of vetted libraries.

    Returns ``None`` for any other URL, including vetted names on other hosts:
    only these well-known layouts identify a package unambiguously.
    """
    try:
        parts = urlsplit(url if not url.startswith("//") else "https:" + url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    segments = [s for s in parts.path.split("/") if s]
    if host in _NPM_CDN_HOSTS:
        if host == "cdn.jsdelivr.net":
            if not segments or segments[0] != "npm":
                return None
            segments = segments[1:]
        if not segments:
            return None
        first = segments[0]
        if first.startswith("@") and len(segments) > 1:
            first = f"{first}/{segments[1]}"
            rest = segments[2:]
        else:
            rest = segments[1:]
        raw_name, _, version = (
            first.rpartition("@") if "@" in first.lstrip("@") else (first, "", "")
        )
        name = _ALIASES.get(raw_name.lower())
        if name is None:
            return None
        return CdnReference(name, version or None, _suffix("/".join(rest) or raw_name))
    if host == _CDNJS_HOST and len(segments) >= 4 and segments[:2] == ["ajax", "libs"]:  # noqa: PLR2004 - ajax/libs/<name>/<version>
        name = _ALIASES.get(segments[2].lower())
        if name is None:
            return None
        return CdnReference(name, segments[3], _suffix("/".join(segments[4:])))
    return None


class VendorStore(Protocol):
    """Source of vetted file contents for the automatic vendoring fix."""

    def read(self, library: VettedLibrary, file: VettedFile) -> bytes | None:
        """The verified content, or ``None`` when it is not available."""
        ...


class DirectoryVendorStore:
    """Reads ``<root>/<name>@<version>/<path>`` and returns it only if the hash matches.

    ``root`` is usually ``templates/vendor-libs`` of the repository. A missing
    or modified file is reported as unavailable, so the fix degrades to a
    guided one instead of vendoring something unvetted.
    """

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def read(self, library: VettedLibrary, file: VettedFile) -> bytes | None:
        """Verified content of one vetted file."""
        candidate = self._root / library.folder / file.path
        try:
            if candidate.is_symlink() or not candidate.is_file():
                return None
            data = candidate.read_bytes()
        except OSError:
            return None
        return data if _sha384(data) == file.sha384 else None
