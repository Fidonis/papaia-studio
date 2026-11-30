"""Request path parsing and the content-type allowlist.

The app-host only ever serves ``/a/<tenant>/<digest>/<path>``. Paths are
parsed from the *raw* request target, before any percent-decoding, against a
strict character set. Rejecting ``%`` outright means encoded traversal
(``%2e%2e%2f``), double encoding (``%252e``), encoded separators and every
Unicode look-alike (full-width dots, overlong forms) never reach the
filesystem layer: there is no decoding step that could turn them into ``..``.
Bundle paths are already restricted to this character set by the manifest
and the check pipeline, so legitimate files are unaffected.

The extension allowlist is the only source of ``Content-Type``: the server
never sniffs content and never serves a file whose type it cannot name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

__all__ = [
    "MAX_PATH_SEGMENTS",
    "MAX_RAW_PATH_LENGTH",
    "BundlePath",
    "ContentKind",
    "ContentType",
    "content_type_for",
    "parse_bundle_path",
]

MAX_RAW_PATH_LENGTH: Final = 1024
MAX_PATH_SEGMENTS: Final = 16

_PREFIX = "/a/"
_TENANT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
# Same alphabet as bundle paths in the manifest (core PATH_PATTERN), applied
# per segment; a leading dot (hidden files, "." and "..") is never served.
_SEGMENT = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$")
# Vetted libraries live under vendor/<name>@<version>/ or, for a scoped
# package, vendor/@<scope>/<name>@<version>/ (core ``papaia_studio_core.vetted``).
# The "@" is allowed only in exactly those folder segments.
_VENDOR_SCOPE = re.compile(r"^@[a-z0-9][a-z0-9._-]{0,63}$")
_LIBRARY_AT: Final = 1
_SCOPED_LIBRARY_AT: Final = 2
_VENDOR_LIBRARY = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}@\d{1,6}\.\d{1,6}\.\d{1,6}$")


class ContentKind:
    """How a content type is treated beyond its ``Content-Type`` value."""

    DOCUMENT: Final = "document"  # HTML: revalidated so kill switches take effect
    SVG: Final = "svg"  # scripts possible: dedicated restrictive CSP
    STATIC: Final = "static"  # everything else: immutable


@dataclass(frozen=True, slots=True)
class ContentType:
    """Response ``Content-Type`` and handling kind for one extension."""

    media_type: str
    kind: str = ContentKind.STATIC


_TEXT = "; charset=utf-8"
_TYPES: Final[dict[str, ContentType]] = {
    "html": ContentType("text/html" + _TEXT, ContentKind.DOCUMENT),
    "js": ContentType("text/javascript" + _TEXT),
    "mjs": ContentType("text/javascript" + _TEXT),
    "css": ContentType("text/css" + _TEXT),
    "json": ContentType("application/json"),
    "svg": ContentType("image/svg+xml", ContentKind.SVG),
    "png": ContentType("image/png"),
    "jpg": ContentType("image/jpeg"),
    "jpeg": ContentType("image/jpeg"),
    "webp": ContentType("image/webp"),
    "woff2": ContentType("font/woff2"),
    "ico": ContentType("image/vnd.microsoft.icon"),
    "txt": ContentType("text/plain" + _TEXT),
    "md": ContentType("text/markdown" + _TEXT),
}


def content_type_for(path: str) -> ContentType | None:
    """Content type for a bundle path, or ``None`` when the extension is not allowed.

    Matching is case-sensitive on purpose: bundles are produced by tooling
    that writes lowercase extensions, and accepting ``INDEX.HTML`` would only
    add aliases.
    """
    name = path.rsplit("/", 1)[-1]
    if "." not in name:
        return None
    return _TYPES.get(name.rsplit(".", 1)[-1])


@dataclass(frozen=True, slots=True)
class BundlePath:
    """A validated request for one file of one release."""

    tenant: str
    digest: str
    segments: tuple[str, ...]

    @property
    def file_path(self) -> str:
        """The path inside the bundle, ``/``-separated."""
        return "/".join(self.segments)


def parse_bundle_path(raw_path: bytes) -> BundlePath | None:  # noqa: PLR0911 - guard clauses
    """Parse a raw request path; ``None`` for anything that is not a servable file.

    Callers answer ``None`` with 404 so that the reason for a rejection is not
    observable from outside.
    """
    if len(raw_path) > MAX_RAW_PATH_LENGTH:
        return None
    try:
        path = raw_path.decode("ascii")
    except UnicodeDecodeError:
        return None
    if not path.startswith(_PREFIX):
        return None
    parts = path[len(_PREFIX) :].split("/")
    if len(parts) < 3 or len(parts) - 2 > MAX_PATH_SEGMENTS:  # noqa: PLR2004 - tenant, digest, file
        return None
    tenant, digest, *segments = parts
    if not _TENANT.match(tenant) or not _DIGEST.match(digest):
        return None
    if not _segments_valid(segments):
        return None
    return BundlePath(tenant, digest, tuple(segments))


def _segments_valid(segments: list[str]) -> bool:
    """Every segment matches the bundle alphabet, except a vetted library's folder."""
    allowed = [_SEGMENT.match(segment) is not None for segment in segments]
    # vendor/<library>/<file...> or vendor/@<scope>/<library>/<file...>
    if len(segments) > _LIBRARY_AT + 1 and segments[0] == "vendor":
        if _VENDOR_LIBRARY.match(segments[_LIBRARY_AT]):
            allowed[_LIBRARY_AT] = True
        elif (
            len(segments) > _SCOPED_LIBRARY_AT + 1
            and _VENDOR_SCOPE.match(segments[_LIBRARY_AT])
            and _VENDOR_LIBRARY.match(segments[_SCOPED_LIBRARY_AT])
        ):
            allowed[_LIBRARY_AT] = allowed[_SCOPED_LIBRARY_AT] = True
    return all(allowed)
