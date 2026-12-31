"""Content checks of picked files and the clamd client (ADR-0117).

Every rejection rule has a crafted file here. No real malware is used: the
scanner is a fake ``clamd`` on a local port, and the EICAR test string only
travels to that fake.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import ipaddress
import ssl
import zipfile
import zlib
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from PIL import Image

from papaia_studio_gateway import file_safety
from papaia_studio_gateway.file_safety import (
    FileKind,
    FileRefusedError,
    check_file,
    download_name,
    safe_name,
)
from papaia_studio_gateway.scanner import (
    ClamdScanner,
    ScannerError,
    ScannerLimitError,
    interpret,
    parse_address,
)


def refused(data: bytes, reason: str, **kwargs: Any) -> FileRefusedError:
    with pytest.raises(FileRefusedError) as caught:
        check_file(data, **kwargs)
    assert caught.value.reason == reason, caught.value.detail
    return caught.value


# ----------------------------------------------------------------------- PDF


def pdf(*objects: bytes, trailer: bytes = b"<< /Root 1 0 R >>") -> bytes:
    """A small PDF; offsets are not exact, which the checks do not need."""
    body = b"%PDF-1.7\n"
    for number, content in enumerate(objects, start=1):
        body += f"{number} 0 obj\n".encode() + content + b"\nendobj\n"
    return body + b"trailer\n" + trailer + b"\n%%EOF\n"


CATALOG = b"<< /Type /Catalog /Pages 2 0 R >>"
PAGES = b"<< /Type /Pages /Kids [] /Count 0 >>"


def object_stream(content: bytes, filters: bytes = b"/Filter /FlateDecode") -> bytes:
    packed = zlib.compress(content) if b"FlateDecode" in filters else content
    head = b"<< /Type /ObjStm /N 1 /First 4 " + filters + b" /Length %d >>" % len(packed)
    return head + b"\nstream\n" + packed + b"\nendstream"


def test_a_plain_pdf_passes() -> None:
    checked = check_file(pdf(CATALOG, PAGES))
    assert (checked.mime, checked.kind, checked.extension) == ("application/pdf", "pdf", "pdf")
    assert not checked.inline


@pytest.mark.parametrize(
    "dangerous",
    [
        b"<< /Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >>",
        b"<< /Type /Catalog /Names << /JavaScript 3 0 R >> >>",
        b"<< /Type /Catalog /AA << /O << /JS 4 0 R >> >> >>",
        b"<< /Type /Action /S /Launch /F (cmd.exe) >>",
        b"<< /Type /Filespec /EF << /F 5 0 R >> /Type /EmbeddedFile >>",
        b"<< /Names << /EmbeddedFiles 6 0 R >> >>",
        b"<< /Type /Annot /Subtype /RichMedia >>",
        b"<< /S /GoToE /T << /R /C /N (x) >> >>",
        b"<< /S /ImportData /F (data.fdf) >>",
        b"<< /S /SubmitForm /F (https://example.com) >>",
        b"<< /AcroForm << /XFA 7 0 R >> >>",
        # The same names spelt with #xx escapes.
        b"<< /OpenAction << /S /J#61vaScript /J#53 (x) >> >>",
        b"<< /S /#4C#61unch >>",
    ],
)
def test_active_pdf_content_is_refused(dangerous: bytes) -> None:
    refused(pdf(dangerous, PAGES), "file_unsafe")


def test_an_encrypted_pdf_is_refused() -> None:
    data = pdf(CATALOG, trailer=b"<< /Root 1 0 R /Encrypt 3 0 R >>")
    assert "encrypted" in refused(data, "file_unsafe").detail


def test_javascript_hidden_in_a_compressed_object_stream_is_found() -> None:
    hidden = object_stream(b"5 0 << /S /JavaScript /JS (app.alert(1)) >>")
    refused(pdf(CATALOG, PAGES, hidden), "file_unsafe")


def test_a_harmless_object_stream_passes() -> None:
    stream = object_stream(b"5 0 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    assert check_file(pdf(CATALOG, PAGES, stream)).kind is FileKind.PDF


def test_an_object_stream_behind_an_unread_filter_is_refused() -> None:
    stream = object_stream(b"5 0 << /JS (x) >>", filters=b"/Filter [/ASCIIHexDecode]")
    assert "filter" in refused(pdf(CATALOG, PAGES, stream), "file_unsafe").detail


def test_binary_stream_bytes_are_not_read_as_names() -> None:
    # Compressed picture data can spell "/JS " by chance; only dictionaries count.
    picture = b"<< /Type /XObject /Subtype /Image /Length 12 >>\nstream\n/JS /Launch\nendstream"
    assert check_file(pdf(CATALOG, PAGES, picture)).kind is FileKind.PDF


def test_an_object_stream_that_unpacks_too_far_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(file_safety, "_MAX_PDF_INFLATE", 1024)
    bomb = object_stream(b"5 0 << /Type /Font >>" + b" " * 10_000)
    assert "too much" in refused(pdf(CATALOG, PAGES, bomb), "file_unsafe").detail


def test_a_pdf_without_end_marker_or_with_a_late_header_is_refused() -> None:
    refused(b"%PDF-1.7\n1 0 obj << >> endobj\n", "file_type_refused")
    refused(b"hello\n" + pdf(CATALOG), "file_type_refused")


# ------------------------------------------------------------------ pictures


def picture(fmt: str, size: tuple[int, int] = (40, 30), mode: str = "RGB", **extra: Any) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, 128).save(out, fmt, **extra)
    return out.getvalue()


def exif_with_gps() -> bytes:
    data = Image.Exif()
    data[0x010F] = "SecretCam"
    data[0x013B] = "Erika Mustermann"
    gps = data.get_ifd(0x8825)
    gps[2] = (48.0, 8.0, 1.0)  # latitude
    return data.tobytes()


def test_jpeg_is_encoded_again_without_exif_and_gps() -> None:
    raw = picture("JPEG", exif=exif_with_gps(), comment=b"taken at home")
    assert b"SecretCam" in raw
    checked = check_file(raw)
    assert (checked.mime, checked.extension, checked.inline) == ("image/jpeg", "jpg", True)
    assert b"SecretCam" not in checked.data and b"Mustermann" not in checked.data
    assert b"taken at home" not in checked.data and b"Exif" not in checked.data
    with Image.open(io.BytesIO(checked.data)) as again:
        assert again.size == (40, 30)
        assert not again.getexif()


def test_png_text_chunks_are_dropped() -> None:
    from PIL import PngImagePlugin  # noqa: PLC0415

    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Erika Mustermann")
    raw = picture("PNG", mode="RGBA", pnginfo=info, exif=exif_with_gps())
    checked = check_file(raw)
    assert checked.mime == "image/png"
    assert b"Mustermann" not in checked.data and b"SecretCam" not in checked.data


def test_the_orientation_is_applied_before_exif_goes() -> None:
    data = Image.Exif()
    data[0x0112] = 6  # rotated 90 degrees
    checked = check_file(picture("JPEG", (40, 20), exif=data.tobytes()))
    assert (checked.width, checked.height) == (20, 40)


def test_webp_is_encoded_again() -> None:
    checked = check_file(picture("WEBP", exif=exif_with_gps()))
    assert checked.mime == "image/webp" and b"SecretCam" not in checked.data


def test_pictures_with_too_many_pixels_are_refused() -> None:
    refused(picture("PNG", (8_000, 7_000), mode="1"), "file_unsafe")
    refused(picture("PNG", (13_000, 4), mode="1"), "file_unsafe")


def test_damaged_and_other_pictures_are_refused() -> None:
    refused(b"\x89PNG\r\n\x1a\n" + b"\0" * 40, "file_type_refused")
    refused(b"\xff\xd8\xff\xe0broken", "file_type_refused")
    refused(picture("GIF"), "file_type_refused")
    refused(picture("BMP"), "file_type_refused")
    refused(picture("TIFF"), "file_type_refused")


# ---------------------------------------------------------------------- text


def test_text_and_csv_pass_as_utf8() -> None:
    plain = check_file("Grüße aus dem Lager\n".encode())
    assert (plain.mime, plain.extension) == ("text/plain; charset=utf-8", "txt")
    table = check_file(b"name;menge\nSchrauben;12\nMuttern;7\n")
    assert (table.mime, table.extension) == ("text/csv; charset=utf-8", "csv")


def test_windows_1252_text_is_stored_as_utf8() -> None:
    checked = check_file("Größe;Maß\nA;1\n".encode("cp1252"))
    assert checked.data.decode("utf-8") == "Größe;Maß\nA;1\n"


@pytest.mark.parametrize(
    "markup",
    [
        b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
        b"<!DOCTYPE html><html><body>x</body></html>",
        b"  <html><script>alert(1)</script>",
        b"<?xml version='1.0'?><root/>",
        b"Bericht\n<script>alert(1)</script>\n",
        b"name,link\nx,javascript:alert(1)\n",
        b"<div onclick=x>hi</div>",
    ],
)
def test_markup_is_refused(markup: bytes) -> None:
    refused(markup, "file_type_refused")


def test_binary_of_an_unknown_type_is_refused() -> None:
    refused(b"MZ\x90\x00\x03\x00\x00\x00", "file_type_refused")  # a Windows program
    refused(b"\x7fELF\x02\x01\x01", "file_type_refused")
    refused(b"text with a bell\x07", "file_type_refused")
    refused(b"", "file_type_refused")


def test_the_size_limit_applies_before_anything_else() -> None:
    refused(b"a" * 2048, "file_too_large", max_bytes=1024)


# -------------------------------------------------------------------- Office

DOCX_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
XLSX_MAIN = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
PPTX_MAIN = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"


def content_types(main: str, part: str = "/word/document.xml", extra: str = "") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="{part}" ContentType="{main}"/>{extra}</Types>'
    )


def rels(*relations: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(relations)
        + "</Relationships>"
    )


DOCUMENT = (
    '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
    'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hallo</w:t></w:r></w:p></w:body>'
    "</w:document>"
)


def office(
    entries: dict[str, str | bytes] | None = None,
    *,
    main: str = DOCX_MAIN,
    tweak: Callable[[zipfile.ZipFile], None] | None = None,
) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        base: dict[str, str | bytes] = {
            "[Content_Types].xml": content_types(main),
            "_rels/.rels": rels(),
            "word/document.xml": DOCUMENT,
        }
        for name, value in (base | (entries or {})).items():
            archive.writestr(name, value)
        if tweak is not None:
            tweak(archive)
    return out.getvalue()


def test_word_excel_and_powerpoint_pass() -> None:
    docx = check_file(office())
    assert (docx.extension, docx.kind) == ("docx", "office")
    assert docx.mime.endswith("wordprocessingml.document")
    xlsx = check_file(
        office(
            {"[Content_Types].xml": content_types(XLSX_MAIN, "/xl/workbook.xml")},
            main=XLSX_MAIN,
        )
    )
    assert xlsx.extension == "xlsx"
    pptx = check_file(
        office({"[Content_Types].xml": content_types(PPTX_MAIN, "/ppt/presentation.xml")})
    )
    assert pptx.extension == "pptx"


def test_an_outside_hyperlink_is_fine() -> None:
    link = (
        '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/hyperlink" Target="https://example.com" TargetMode="External"/>'
    )
    assert check_file(office({"word/_rels/document.xml.rels": rels(link)})).extension == "docx"


@pytest.mark.parametrize(
    "entries",
    [
        # Macro-enabled main part (.docm, .xlsm).
        {
            "[Content_Types].xml": content_types(
                "application/vnd.ms-word.document.macroEnabled.main+xml"
            )
        },
        {
            "[Content_Types].xml": content_types(
                "application/vnd.ms-excel.sheet.macroEnabled.main+xml", "/xl/workbook.xml"
            )
        },
        # A VBA project, whatever the content types say.
        {"word/vbaProject.bin": b"\xd0\xcf\x11\xe0vba"},
        {"xl/vbaProject.bin": b"vba"},
        {"word/vbaData.xml": "<x/>"},
        {"word/activeX/activeX1.bin": b"ocx"},
        # An OLE object: may carry a program.
        {"word/embeddings/oleObject1.bin": b"\xd0\xcf\x11\xe0"},
        {
            "[Content_Types].xml": content_types(
                DOCX_MAIN,
                extra='<Default Extension="bin" '
                'ContentType="application/vnd.openxmlformats-officedocument.oleObject"/>',
            )
        },
        # A link to an outside template (template injection) or object.
        {
            "word/_rels/settings.xml.rels": rels(
                '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/'
                '2006/relationships/attachedTemplate" Target="https://evil.example/t.dotm" '
                'TargetMode="External"/>'
            )
        },
        {
            "word/_rels/document.xml.rels": rels(
                '<Relationship Id="r2" Type="http://schemas.openxmlformats.org/officeDocument/'
                '2006/relationships/oleObject" Target="file://server/x.bin" '
                'TargetMode="External"/>'
            )
        },
        # A DDE field and a DDE formula.
        {
            "word/document.xml": DOCUMENT.replace(
                "<w:t>Hallo</w:t>",
                '<w:instrText xml:space="preserve">DDEAUTO c:\\\\cmd</w:instrText>',
            )
        },
        {"xl/worksheets/sheet1.xml": "<sheetData><c><f>cmd|' /c calc'!A0</f></c></sheetData>"},
        {"xl/externalLinks/externalLink1.xml": "<externalLink><ddeLink/></externalLink>"},
        # A document type declaration (entity expansion) in the content types.
        {
            "[Content_Types].xml": '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>'
            + content_types(DOCX_MAIN)[21:]
        },
    ],
)
def test_active_or_linked_office_content_is_refused(entries: dict[str, str | bytes]) -> None:
    refused(office(entries), "file_unsafe")


def test_an_embedded_office_document_is_checked_as_well() -> None:
    inner_ok = office()
    assert check_file(office({"word/embeddings/chart.xlsx": inner_ok})).extension == "docx"
    inner_bad = office({"word/vbaProject.bin": b"vba"})
    refused(office({"word/embeddings/chart.docx": inner_bad}), "file_unsafe")


def test_unsafe_entry_names_are_refused() -> None:
    for name in ("../evil.xml", "/etc/passwd", "word\\..\\x.xml", "C:/x.xml", "a/./b.xml"):
        refused(office({name: "x"}), "file_unsafe")


def test_encrypted_entries_are_refused() -> None:
    # zipfile does not write the flag itself: set bit 0 in every local and central header.
    data = bytearray(office())
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = data.find(signature)
        while at >= 0:
            data[at + offset] |= 0x1
            at = data.find(signature, at + 4)
    assert "encrypted" in refused(bytes(data), "file_unsafe").detail


def test_duplicate_entries_are_refused() -> None:
    def twice(archive: zipfile.ZipFile) -> None:
        with pytest.warns(UserWarning):
            archive.writestr("word/document.xml", DOCUMENT)

    refused(office(tweak=twice), "file_unsafe")


def test_zip_bombs_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # 20 MiB of zeros pack into a few kilobytes: far beyond the ratio budget.
    refused(office({"word/media/zeros.bin": b"\0" * (20 * 1024 * 1024)}), "file_unsafe")
    monkeypatch.setattr(file_safety, "MAX_ZIP_ENTRIES", 5)
    many: dict[str, str | bytes] = {f"word/part{i}.xml": "<x/>" for i in range(10)}
    assert "too many" in refused(office(many), "file_unsafe").detail


def test_archives_that_are_not_office_documents_are_refused() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("readme.txt", "hello")
    refused(out.getvalue(), "file_type_refused")
    both = content_types(
        DOCX_MAIN, extra=f'<Override PartName="/xl/w.xml" ContentType="{XLSX_MAIN}"/>'
    )
    refused(office({"[Content_Types].xml": both}), "file_type_refused")
    refused(b"PK\x03\x04broken", "file_type_refused")


def test_old_and_encrypted_office_files_are_refused() -> None:
    # Encrypted .docx and old .doc/.xls are Compound Files, never zip archives.
    refused(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 504, "file_unsafe")


# --------------------------------------------------------------------- names


def test_names_lose_folders_controls_and_direction_marks() -> None:
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name("C:\\Users\\x\\Bericht.pdf") == "Bericht.pdf"
    assert safe_name("Rechnung\u202efdp.exe") == "Rechnungfdp.exe"
    assert safe_name("a\x00b\nc") == "abc"
    assert safe_name("...") == "file"
    assert len(safe_name("x" * 500)) == 200


def test_the_download_name_takes_the_extension_of_the_content() -> None:
    assert download_name("Rechnung.exe", "pdf") == "Rechnung.pdf"
    assert download_name("Bericht", "docx") == "Bericht.docx"
    assert download_name("archiv.tar.gz", "txt") == "archiv.tar.txt"
    assert download_name(".hidden", "csv") == "hidden.csv"


# ------------------------------------------------------------------- scanner

EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


class FakeClamd:
    """A local stand-in for clamd's INSTREAM: decides by content, never runs anything."""

    def __init__(self, answer: Callable[[bytes], bytes | None]) -> None:
        self.answer = answer
        self.received: list[bytes] = []

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        command = await reader.readuntil(b"\0")
        assert command == b"zINSTREAM\0"
        data = bytearray()
        while True:
            size = int.from_bytes(await reader.readexactly(4), "big")
            if size == 0:
                break
            data += await reader.readexactly(size)
        self.received.append(bytes(data))
        reply = self.answer(bytes(data))
        if reply is not None:
            writer.write(reply)
            await writer.drain()
        writer.close()


@pytest.fixture
async def clamd() -> AsyncIterator[tuple[FakeClamd, str]]:
    def verdict(data: bytes) -> bytes | None:
        if EICAR in data:
            return b"stream: Eicar-Test-Signature FOUND\0"
        if data.startswith(b"too big"):
            return b"INSTREAM size limit exceeded. ERROR\0"
        if data.startswith(b"hang up"):
            return None
        return b"stream: OK\0"

    fake = FakeClamd(verdict)
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    yield fake, f"127.0.0.1:{port}"
    server.close()
    await server.wait_closed()


async def test_clean_and_infected_files(clamd: tuple[FakeClamd, str]) -> None:
    fake, address = clamd
    scanner = ClamdScanner(address, timeout=5)
    data = b"x" * 200_000  # several chunks
    assert (await scanner.scan(data)).verdict == "clean"
    assert fake.received[-1] == data
    infected = await scanner.scan(b"prefix " + EICAR)
    assert (infected.verdict, infected.signature) == ("infected", "Eicar-Test-Signature")


async def test_every_other_answer_fails_closed(clamd: tuple[FakeClamd, str]) -> None:
    _, address = clamd
    scanner = ClamdScanner(address, timeout=5)
    with pytest.raises(ScannerLimitError):
        await scanner.scan(b"too big")
    with pytest.raises(ScannerError):
        await scanner.scan(b"hang up")


class _HungUp:
    """A writer whose peer hung up: what clamd does above ``StreamMaxLength``."""

    def __init__(self) -> None:
        self.sent = 0

    def write(self, data: bytes) -> None:
        self.sent += len(data)

    async def drain(self) -> None:
        if self.sent > 200_000:
            raise ConnectionResetError

    def close(self) -> None:
        pass

    async def wait_closed(self) -> None:
        pass


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (b"INSTREAM size limit exceeded. ERROR\0", ScannerLimitError),
        (b"", ScannerError),
    ],
)
async def test_a_scanner_that_hangs_up_mid_stream_fails_closed(
    monkeypatch: pytest.MonkeyPatch, answer: bytes, expected: type[ScannerError]
) -> None:
    """The answer clamd sent before closing is read; without one the file is refused too."""
    reader = asyncio.StreamReader()
    if answer:
        reader.feed_data(answer)
    reader.feed_eof()
    writer = _HungUp()

    async def connect(*_: Any, **__: Any) -> tuple[asyncio.StreamReader, _HungUp]:
        return reader, writer

    monkeypatch.setattr(asyncio, "open_connection", connect)
    with pytest.raises(expected) as caught:
        await ClamdScanner("clamav:3310", timeout=5).scan(b"x" * 1_000_000)
    assert writer.sent < 1_000_000  # stopped sending at the hang-up
    assert type(caught.value) is expected


class LimitedClamd(FakeClamd):
    """clamd with a small ``StreamMaxLength``: answers the limit error once it is passed."""

    def __init__(self, limit: int) -> None:
        super().__init__(lambda _: b"stream: OK\0")
        self.limit = limit

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\0")
        quota = self.limit
        while True:
            size = int.from_bytes(await reader.readexactly(4), "big")
            if size == 0:
                writer.write(b"stream: OK\0")
                break
            if size > quota:
                writer.write(b"INSTREAM size limit exceeded. ERROR\0")
                break
            quota -= size
            await reader.readexactly(size)
        await writer.drain()
        writer.close()


async def test_a_file_above_the_stream_limit_is_never_clean() -> None:
    fake = LimitedClamd(limit=100_000)
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        scanner = ClamdScanner(f"127.0.0.1:{port}", timeout=5)
        assert (await scanner.scan(b"x" * 100_000)).verdict == "clean"
        with pytest.raises(ScannerError):  # the limit answer, or a hang-up: never clean
            await scanner.scan(b"x" * 400_000)
    finally:
        server.close()
        await server.wait_closed()


def _certificate(directory: Path, name: str) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = directory / f"{name}.pem", directory / f"{name}.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


async def test_a_tls_address_scans_through_a_verified_proxy(tmp_path: Path) -> None:
    """``tls://`` reaches clamd through a TLS-terminating proxy, verified against the CA."""
    cert, key = _certificate(tmp_path, "proxy")
    other, _ = _certificate(tmp_path, "other")
    served = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    served.load_cert_chain(cert, key)
    fake = FakeClamd(lambda data: b"stream: OK\0")
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0, ssl=served)
    port = server.sockets[0].getsockname()[1]
    try:
        trusted = ssl.create_default_context(cafile=str(cert))
        scanner = ClamdScanner(f"tls://127.0.0.1:{port}", timeout=5, tls=trusted)
        assert (await scanner.scan(b"report")).verdict == "clean"
        assert fake.received == [b"report"]
        foreign = ssl.create_default_context(cafile=str(other))
        with pytest.raises(ScannerError, match="TLS"):
            await ClamdScanner(f"tls://127.0.0.1:{port}", timeout=5, tls=foreign).scan(b"x")
        # A plain address never wraps the link, whatever context is passed.
        assert ClamdScanner("clamav:3310", tls=trusted).tls is None
    finally:
        server.close()
        await server.wait_closed()


async def test_an_unreachable_scanner_fails_closed() -> None:
    server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    with pytest.raises(ScannerError, match="unreachable"):
        await ClamdScanner(f"tcp://127.0.0.1:{port}", timeout=2).scan(b"data")


async def test_a_silent_scanner_times_out() -> None:
    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(5)

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        with pytest.raises(ScannerError, match="in time"):
            await ClamdScanner(f"127.0.0.1:{port}", timeout=0.2).scan(b"data")
    finally:
        server.close()


def test_answers_and_addresses() -> None:
    assert interpret("stream: OK").verdict == "clean"
    assert interpret("stream: Win.Test.EICAR_HDB-1 FOUND").signature == "Win.Test.EICAR_HDB-1"
    for answer in ("", "stream: OK.", "stream: x ERROR", "lstat() failed: x. ERROR", "PONG"):
        with pytest.raises(ScannerError):
            interpret(answer)
    assert parse_address("clamav:3310") == ("clamav", 3310)
    assert parse_address("tcp://10.0.0.5:3310") == ("10.0.0.5", 3310)
    assert parse_address("[::1]:3310") == ("::1", 3310)
    assert parse_address("tls://clamd-proxy:3311") == ("clamd-proxy", 3311)
    with pytest.raises(ScannerLimitError):
        interpret("INSTREAM size limit exceeded. ERROR")
    for bad in ("clamav", "http://clamav:3310", "clamav:0", "clamav:99999", "a b:1"):
        with pytest.raises(ValueError, match=r"."):
            parse_address(bad)
