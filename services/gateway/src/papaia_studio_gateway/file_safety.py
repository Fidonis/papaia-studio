"""Content checks of files an app takes through the shell (ADR-0117).

The type of a file is decided by its content, never by its name or by the
type the browser sends. Only these types pass:

* PDF (``%PDF-`` at the first byte), without active content: the names
  ``/JavaScript``, ``/JS``, ``/Launch``, ``/EmbeddedFile(s)``, ``/RichMedia``,
  ``/GoToE``, ``/ImportData``, ``/SubmitForm`` and ``/XFA`` are refused, also
  when spelt with ``#xx`` escapes or hidden in a compressed object stream; an
  encrypted PDF (``/Encrypt``) is refused, because its content cannot be read;
* PNG, JPEG and WebP pictures, decoded and encoded again: what is stored are the
  pixels of the first frame, without EXIF, GPS, XMP, comments or colour
  profiles; the orientation is applied first;
* plain text and CSV in UTF-8 or Windows-1252, stored as UTF-8; text that looks
  like markup (HTML, SVG, XML) is refused, because a browser would run it;
* Word, Excel and PowerPoint documents (``.docx``, ``.xlsx``, ``.pptx``): a zip
  archive whose ``[Content_Types].xml`` names the main part of one of them.
  Macro-enabled variants, VBA projects, ActiveX controls, OLE objects, links to
  outside templates or objects, DDE fields and links are refused.

Archives are opened with limits that do not trust the sizes the archive
declares: at most :data:`MAX_ZIP_ENTRIES` entries, every entry decompressed
with a byte budget, the whole at most :data:`MAX_UNPACKED_BYTES` and at most
:data:`MAX_RATIO` times the file. Entry names with ``..``, absolute paths,
backslashes, drive letters or control characters are refused, as are
encrypted entries. A Compound File (``D0 CF 11 E0``) is refused: it is either
an old Office file (often with macros) or an encrypted new one.

What these checks cannot see is written in ADR-0117: harmful content in a
permitted format (a phishing link in a PDF, a formula in a CSV cell, an exploit
of a reader's parser) is the scanner's and the reader's part.
"""

from __future__ import annotations

import io
import re
import unicodedata
import warnings
import xml.etree.ElementTree as ET  # noqa: S405 - parsed only after DOCTYPE and ENTITY are refused
import zipfile
import zlib
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from PIL import Image, ImageOps, UnidentifiedImageError, features

__all__ = [
    "DEFAULT_MAX_FILE_BYTES",
    "FILE_KINDS",
    "MAX_FILE_BYTES",
    "MAX_RATIO",
    "MAX_UNPACKED_BYTES",
    "MAX_ZIP_ENTRIES",
    "CheckedFile",
    "FileKind",
    "FileRefusedError",
    "FileSettings",
    "check_file",
    "download_name",
    "safe_name",
]

#: Default and highest configurable size of one file (``PAPAIA_STUDIO_FILE_MAX_BYTES``).
DEFAULT_MAX_FILE_BYTES: Final = 20 * 1024 * 1024
#: Upper bound of the setting; it stays below the default stream limit of clamd (100 MiB).
MAX_FILE_BYTES: Final = 64 * 1024 * 1024
#: Archive limits (zip bombs).
MAX_ZIP_ENTRIES: Final = 5_000
MAX_UNPACKED_BYTES: Final = 256 * 1024 * 1024
MAX_RATIO: Final = 100
#: Decompressed bytes always allowed before the ratio counts (small files compress well).
_RATIO_FLOOR: Final = 16 * 1024 * 1024
#: Largest XML part read for the structure checks.
_MAX_XML_PART: Final = 32 * 1024 * 1024
#: Nested Office documents are checked to this depth.
_MAX_DEPTH: Final = 2
#: Pictures: at most this many pixels and this long an edge.
MAX_PIXELS: Final = 50_000_000
MAX_PICTURE_EDGE: Final = 12_000
#: PDF: decompressed bytes of object streams read for names.
_MAX_PDF_INFLATE: Final = 64 * 1024 * 1024
_MAX_NAME: Final = 200


class FileKind(StrEnum):
    """Groups of permitted types; apps may narrow the dialog to some of them."""

    PDF = "pdf"
    IMAGE = "image"
    TEXT = "text"
    OFFICE = "office"


FILE_KINDS: Final = tuple(k.value for k in FileKind)


@dataclass(frozen=True, slots=True)
class FileSettings:
    """Platform settings of picked files (``PAPAIA_STUDIO_FILE_*``, ``_CLAMAV_*``)."""

    max_bytes: int = DEFAULT_MAX_FILE_BYTES
    #: No file without a scanner: the security profile ``kritis`` sets it.
    require_scanner: bool = False


class FileRefusedError(ValueError):
    """The file is not accepted; ``reason`` is the gateway reason code."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def _type_refused(detail: str) -> FileRefusedError:
    return FileRefusedError("file_type_refused", detail)


def _unsafe(detail: str) -> FileRefusedError:
    return FileRefusedError("file_unsafe", detail)


@dataclass(frozen=True, slots=True)
class CheckedFile:
    """A file that passed the content checks, ready for the scanner and storage."""

    data: bytes
    mime: str
    kind: FileKind
    extension: str
    width: int = 0
    height: int = 0

    @property
    def inline(self) -> bool:
        """Only pictures encoded again here may be shown in a page."""
        return self.kind is FileKind.IMAGE


def check_file(data: bytes, *, max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> CheckedFile:
    """Decide the type of ``data`` by content and check it; raises :class:`FileRefusedError`."""
    if len(data) > max_bytes:
        raise FileRefusedError("file_too_large", "file is larger than the limit")
    if not data:
        raise _type_refused("empty file")
    if data.startswith(b"%PDF-"):
        return _check_pdf(data)
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return _reencode(data, "PNG", max_bytes)
    if data.startswith(b"\xff\xd8\xff"):
        return _reencode(data, "JPEG", max_bytes)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _reencode(data, "WEBP", max_bytes)
    if data.startswith(b"PK\x03\x04"):
        return _check_office(data, depth=0)
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        raise _unsafe("old or encrypted Office file")
    if b"%PDF-" in data[:1024]:
        # Readers find a PDF header anywhere in the first kilobyte: a "text" with
        # one would open as a PDF that never went through the PDF checks.
        raise _type_refused("PDF header after other content")
    return _check_text(data, max_bytes)


# ---------------------------------------------------------------------- names


def safe_name(name: str) -> str:
    """The person's file name without folders, control or format characters."""
    base = re.split(r"[/\\]", name)[-1]
    cleaned = "".join(
        ch
        for ch in unicodedata.normalize("NFC", base)
        # Category C includes the direction overrides (Cf) that disguise an extension.
        if unicodedata.category(ch)[0] != "C"
    )
    cleaned = cleaned.strip().strip(".").strip()
    return cleaned[:_MAX_NAME] or "file"


def download_name(name: str, extension: str) -> str:
    """``name`` with the extension of the type found in the content."""
    stem = safe_name(name)
    head, dot, _tail = stem.rpartition(".")
    if dot and head:
        stem = head
    return f"{stem[: _MAX_NAME - len(extension) - 1]}.{extension}"


# ----------------------------------------------------------------------- text

_MARKUP: Final = re.compile(
    rb"<\s*(?:!doctype|html|head|body|script|svg|iframe|object|embed|\?xml|xml|meta|link|style)\b"
    rb"|javascript:",
    re.IGNORECASE,
)
_CP1252_UNDEFINED: Final = frozenset({0x81, 0x8D, 0x8F, 0x90, 0x9D})


def _check_text(data: bytes, max_bytes: int) -> CheckedFile:
    body = data.removeprefix(b"\xef\xbb\xbf")
    if b"\x00" in body:
        raise _type_refused("binary content of an unknown type")
    for byte in body:
        if byte < 0x20 and byte not in {0x09, 0x0A, 0x0C, 0x0D}:  # noqa: PLR2004
            raise _type_refused("binary content of an unknown type")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        if any(b in _CP1252_UNDEFINED for b in body):
            raise _type_refused("binary content of an unknown type") from None
        text = body.decode("cp1252")
    if _MARKUP.search(body) or text.lstrip().startswith("<"):
        raise _type_refused("markup (HTML, SVG, XML) is not accepted")
    clean = text.encode("utf-8")
    if len(clean) > max_bytes:
        raise FileRefusedError("file_too_large", "file is larger than the limit")
    if _looks_like_csv(text):
        return CheckedFile(clean, "text/csv; charset=utf-8", FileKind.TEXT, "csv")
    return CheckedFile(clean, "text/plain; charset=utf-8", FileKind.TEXT, "txt")


def _looks_like_csv(text: str) -> bool:
    lines = [line for line in text.splitlines()[:20] if line.strip()]
    if len(lines) < 2:  # noqa: PLR2004
        return False
    for separator in (";", ",", "\t"):
        counts = {line.count(separator) for line in lines}
        if len(counts) == 1 and next(iter(counts)) > 0:
            return True
    return False


# ------------------------------------------------------------------- pictures

_PICTURES: Final = {
    "PNG": ("image/png", "png"),
    "JPEG": ("image/jpeg", "jpg"),
    "WEBP": ("image/webp", "webp"),
}


def _reencode(  # noqa: C901, PLR0912 - one step per check
    data: bytes, expected: str, max_bytes: int
) -> CheckedFile:
    mime, extension = _PICTURES[expected]
    if expected == "WEBP" and not features.check("webp"):
        raise _type_refused("WebP is not supported on this platform")
    try:
        with warnings.catch_warnings():
            # A decompression-bomb warning is a refusal here, not a log line.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=[expected]) as picture:
                width, height = picture.size
                if width <= 0 or height <= 0:
                    raise _type_refused("picture without pixels")
                if width * height > MAX_PIXELS or max(width, height) > MAX_PICTURE_EDGE:
                    raise _unsafe("picture has too many pixels")
                picture.seek(0)
                picture.load()
                frame = ImageOps.exif_transpose(picture)
                frame.load()
                if frame.mode in {"P", "PA", "1", "LA", "I", "I;16", "F"} or (
                    expected != "JPEG" and frame.mode not in {"RGB", "RGBA", "L"}
                ):
                    frame = frame.convert("RGBA")
                # Comments, EXIF, XMP and colour profiles travel in ``info``;
                # encoders copy some of them from there, so a copy without it is saved.
                frame = frame.copy()
                frame.info = {}
                out = io.BytesIO()
                if expected == "JPEG":
                    if frame.mode not in {"RGB", "L"}:
                        frame = frame.convert("RGB")
                    frame.info = {}
                    frame.save(out, "JPEG", quality=90, optimize=True)
                elif expected == "PNG":
                    frame.save(out, "PNG", optimize=True)
                else:
                    frame.save(out, "WEBP", quality=90)
                width, height = frame.size
    except FileRefusedError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise _unsafe("picture has too many pixels") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError):
        raise _type_refused("the picture cannot be read") from None
    clean = out.getvalue()
    if len(clean) > max_bytes:
        raise FileRefusedError("file_too_large", "picture is larger than the limit")
    return CheckedFile(clean, mime, FileKind.IMAGE, extension, width, height)


# ------------------------------------------------------------------------ PDF

#: Names whose presence means active content, outside actions or hidden files.
_PDF_REFUSED: Final = frozenset(
    {
        "JavaScript",
        "JS",
        "Launch",
        "EmbeddedFile",
        "EmbeddedFiles",
        "RichMedia",
        "GoToE",
        "ImportData",
        "SubmitForm",
        "XFA",
    }
)
_PDF_NAME: Final = re.compile(rb"/([^\s/<>\[\]()%{}]*)")
_PDF_HEX: Final = re.compile(rb"#([0-9A-Fa-f]{2})")
_STREAM: Final = re.compile(rb"(?<!end)stream\r?\n")


def _pdf_names(chunk: bytes) -> set[str]:
    names: set[str] = set()
    for match in _PDF_NAME.finditer(chunk):
        raw = _PDF_HEX.sub(lambda m: bytes([int(m.group(1), 16)]), match.group(1))
        names.add(raw.decode("latin-1"))
    return names


def _refuse_pdf_names(names: set[str]) -> None:
    if "Encrypt" in names:
        raise _unsafe("encrypted PDF")
    found = sorted(names & _PDF_REFUSED)
    if found:
        raise _unsafe("PDF with active content: " + ", ".join(found))


_LENGTH: Final = re.compile(rb"/Length\s+(\d+)(?!\s+\d+\s+R)")


def _stream_end(data: bytes, head: bytes, begin: int) -> int:
    """Where the stream body ends: by a direct ``/Length``, else at ``endstream``."""
    length = _LENGTH.search(head)
    if length is not None:
        end = begin + int(length.group(1))
        if data[end : end + 12].lstrip(b"\r\n").startswith(b"endstream"):
            return end
    end = data.find(b"endstream", begin)
    if end < 0:
        raise _type_refused("PDF stream without end")
    return end


def _check_pdf(data: bytes) -> CheckedFile:
    """Names outside stream bodies and inside object streams; binary bodies are skipped.

    Compressed pictures and fonts are random bytes: searched as text they would
    sooner or later spell ``/JS``, so only dictionaries are read.
    """
    if b"%%EOF" not in data[-4096:]:
        raise _type_refused("PDF without end marker")
    budget = _MAX_PDF_INFLATE
    position = 0
    while True:
        start = _STREAM.search(data, position)
        outside = data[position : start.start() if start is not None else len(data)]
        _refuse_pdf_names(_pdf_names(outside))
        if start is None:
            break
        head = data[data.rfind(b"obj", 0, start.start()) + 3 : start.start()]
        end = _stream_end(data, head, start.end())
        names = _pdf_names(head)
        if "ObjStm" in names:
            filters = names & {
                "FlateDecode",
                "Fl",
                "LZWDecode",
                "LZW",
                "ASCIIHexDecode",
                "AHx",
                "ASCII85Decode",
                "A85",
                "RunLengthDecode",
                "RL",
                "Crypt",
            }
            if filters - {"FlateDecode", "Fl"} or "DecodeParms" in names:
                # Names of objects inside could hide behind a filter not read here.
                raise _unsafe("PDF object stream with an unsupported filter")
            body = data[start.end() : end]
            if filters:
                inflated, budget = _inflate(body, budget)
            else:
                inflated = body
            _refuse_pdf_names(_pdf_names(inflated))
        position = end
    return CheckedFile(data, "application/pdf", FileKind.PDF, "pdf")


def _inflate(body: bytes, budget: int) -> tuple[bytes, int]:
    decoder = zlib.decompressobj()
    try:
        out = decoder.decompress(body, budget + 1)
    except zlib.error:
        raise _type_refused("damaged compressed PDF stream") from None
    if len(out) > budget or decoder.unconsumed_tail:
        raise _unsafe("PDF stream unpacks to too much data")
    return out, budget - len(out)


# --------------------------------------------------------------------- Office

_OFFICE_MAIN: Final = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "docx",
    ),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xlsx",
    ),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "pptx",
    ),
}
_ACTIVE_PARTS: Final = re.compile(
    r"(?:^|/)(?:vbaProject\.bin|vbaProjectSignature\.bin|vbaData\.xml)$|(?:^|/)activeX/",
    re.IGNORECASE,
)
_NESTED: Final = (".docx", ".xlsx", ".pptx")
_CT_NS: Final = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_REL_NS: Final = "{http://schemas.openxmlformats.org/package/2006/relationships}"
#: A DDE field in Word (``DDE``/``DDEAUTO`` as field instruction) or a DDE
#: formula in Excel (``=cmd|' /c ...'!A1``).
_DDE: Final = re.compile(
    rb"(?:instrText[^>]*>\s*|instr=\"\s*)DDE|<f(?:\s[^>]*)?>[^<]*\w\|[^<]*![^<]*</f>",
    re.IGNORECASE,
)


class _Budget:
    """Decompressed bytes left for one upload, across nested documents."""

    def __init__(self, size: int) -> None:
        self.left = min(MAX_UNPACKED_BYTES, max(_RATIO_FLOOR, size * MAX_RATIO))

    def take(self, count: int) -> None:
        self.left -= count
        if self.left < 0:
            raise _unsafe("archive unpacks to too much data")


def _unsafe_entry_name(name: str) -> bool:
    if not name or len(name) > 512 or "\\" in name or name.startswith("/"):  # noqa: PLR2004
        return True
    if re.match(r"^[A-Za-z]:", name) or any(unicodedata.category(c)[0] == "C" for c in name):
        return True
    return any(part in {"..", "."} for part in name.split("/"))


def _read_entry(archive: zipfile.ZipFile, info: zipfile.ZipInfo, budget: _Budget) -> bytes:
    """The entry's bytes, decompressed in chunks against the budget, not its declared size."""
    out = bytearray()
    try:
        with archive.open(info) as stream:
            while chunk := stream.read(65_536):
                budget.take(len(chunk))
                out += chunk
    except FileRefusedError:
        raise
    except (zipfile.BadZipFile, zlib.error, OSError, NotImplementedError, EOFError):
        raise _type_refused("damaged archive entry") from None
    return bytes(out)


def _xml(raw: bytes, what: str) -> ET.Element:
    head = raw[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in raw.lower():
        raise _unsafe(f"{what} declares a document type")
    try:
        return ET.fromstring(raw)  # noqa: S314 - no DTD, so no entity expansion
    except ET.ParseError:
        raise _type_refused(f"{what} is not well-formed") from None


def _check_office(  # noqa: C901, PLR0912, PLR0915 - one rule per line
    data: bytes, *, depth: int, budget: _Budget | None = None
) -> CheckedFile:
    budget = budget or _Budget(len(data))
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError):
        raise _type_refused("damaged archive") from None
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise _unsafe("archive with too many entries")
        names: set[str] = set()
        for info in entries:
            if info.flag_bits & 0x1:
                raise _unsafe("encrypted archive entry")
            if _unsafe_entry_name(info.filename):
                raise _unsafe("archive entry with an unsafe name")
            if info.filename in names:
                raise _unsafe("archive with duplicate entries")
            names.add(info.filename)
            if _ACTIVE_PARTS.search(info.filename):
                raise _unsafe("Office file with macros or controls")
        if "[Content_Types].xml" not in names:
            raise _type_refused("archive that is not an Office document")
        types_xml = archive.getinfo("[Content_Types].xml")
        if types_xml.file_size > _MAX_XML_PART:
            raise _unsafe("oversized content types")
        types = _xml(_read_entry(archive, types_xml, budget), "content types")
        declared = [
            (e.get("ContentType") or "")
            for e in types
            if e.tag in {f"{_CT_NS}Override", f"{_CT_NS}Default"}
        ]
        lowered = [t.lower() for t in declared]
        if any("macroenabled" in t or "vbaproject" in t or "activex" in t for t in lowered):
            raise _unsafe("Office file with macros or controls")
        if any(t == "application/vnd.openxmlformats-officedocument.oleobject" for t in lowered):
            raise _unsafe("Office file with embedded objects")
        main = [_OFFICE_MAIN[t] for t in declared if t in _OFFICE_MAIN]
        if len(main) != 1:
            raise _type_refused("not a Word, Excel or PowerPoint document")
        mime, extension = main[0]
        for info in entries:
            name = info.filename
            lower = name.lower()
            if "/embeddings/" in f"/{lower}":
                if not lower.endswith(_NESTED) or depth + 1 > _MAX_DEPTH:
                    raise _unsafe("Office file with embedded objects")
                _check_office(_read_entry(archive, info, budget), depth=depth + 1, budget=budget)
                continue
            is_rels = lower.endswith(".rels")
            is_dde_part = lower.startswith(
                ("word/", "xl/externallinks/", "xl/worksheets/")
            ) and lower.endswith(".xml")
            if is_rels or is_dde_part:
                if info.file_size > _MAX_XML_PART:
                    raise _unsafe("oversized document part")
                raw = _read_entry(archive, info, budget)
                if is_rels:
                    _check_relationships(_xml(raw, "relationships"))
                elif _DDE.search(raw) or b"<ddeLink" in raw or b"<oleLink" in raw:
                    raise _unsafe("Office file with DDE or object links")
            else:
                # Every entry is decompressed once: a bomb hides in any part.
                _read_entry(archive, info, budget)
    return CheckedFile(data, mime, FileKind.OFFICE, extension)


def _check_relationships(root: ET.Element) -> None:
    for rel in root:
        if rel.tag != f"{_REL_NS}Relationship":
            continue
        if (rel.get("TargetMode") or "").lower() != "external":
            continue
        kind = (rel.get("Type") or "").rsplit("/", 1)[-1]
        if kind != "hyperlink":
            # An outside template, frame, picture or object is fetched on opening.
            raise _unsafe(f"Office file with an outside link of type {kind}")
