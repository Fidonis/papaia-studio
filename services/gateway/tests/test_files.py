"""Files picked in the shell: upload, scan, reading, download and purge (ADR-0117)."""

from __future__ import annotations

import asyncio
import io
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from gateway_testkit import (
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    manifest_dict,
    release_doc,
)
from PIL import Image

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.attachments import (
    AttachmentRecord,
    MemoryAttachmentStore,
    new_attachment_id,
)
from papaia_studio_gateway.controlplane import ControlPlaneClient, ControlPlaneError
from papaia_studio_gateway.ifc import Label
from papaia_studio_gateway.scanner import ClamdScanner, ScannerError, ScanResult
from papaia_studio_gateway.web import CSRF_HEADER

PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
HEADERS = {"X-Papaia-Studio-App": SLUG, "X-Papaia-Studio-Version": RELEASE_ID}


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (20, 10), (1, 2, 3)).save(out, "PNG")
    return out.getvalue()


def _manifest(capture: tuple[str, ...] = ("file",), data_class: str = "internal") -> Any:
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "media", "capture": list(capture), "class": data_class}
    )
    return manifest


class FakeScanner:
    """Decides by content; the EICAR string stands for something infected."""

    name = "clamav"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.seen: list[bytes] = []

    async def scan(self, data: bytes) -> ScanResult:
        self.seen.append(data)
        if self.fail:
            raise ScannerError("scanner unreachable: ConnectionRefusedError")
        if EICAR in data:
            return ScanResult("infected", "Eicar-Test-Signature")
        return ScanResult("clean")


async def _harness(manifest: Any) -> Harness:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest))
    h = build_harness(cp)
    await h.gateway.state.poll_once()
    await h.login()
    return h


@pytest.fixture
async def files() -> AsyncIterator[Harness]:
    h = await _harness(_manifest(("photo", "file")))
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _set_files(h: Harness, **changes: Any) -> None:
    rpc = h.gateway.rpc
    settings = rpc.settings
    rpc._settings = replace(  # noqa: SLF001 - test hook
        settings, files=replace(settings.files, **changes)
    )


async def _upload(h: Harness, body: bytes, name: str = "Bericht.pdf", **headers: str) -> Any:
    base = {
        CSRF_HEADER: h.csrf,
        "Origin": PUBLIC_URL,
        "Content-Type": "application/octet-stream",
        "X-Papaia-Studio-File-Name": quote(name),
        **HEADERS,
    }
    return await h.client.post("/gw/v1/files", content=body, headers=base | headers)


def _store(h: Harness) -> MemoryAttachmentStore:
    store = h.gateway.rpc.attachments
    assert isinstance(store, MemoryAttachmentStore)
    return store


# ------------------------------------------------------------------ upload


async def test_a_pdf_is_stored_with_the_type_found_in_its_content(files: Harness) -> None:
    response = await _upload(files, PDF, name="../../Rechnung.exe", **{"Content-Type": "text/html"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body | {"id": ""} == {
        "id": "",
        "name": "Rechnung.pdf",
        "bytes": len(PDF),
        "mime": "application/pdf",
        "status": "clean",
    }
    record = await _store(files).get("default", body["id"])
    assert record is not None
    assert (record.kind, record.status, record.scanned_by) == ("file", "clean", None)
    assert record.label.data_class is DataClass.INTERNAL
    assert record.expires_at is not None  # the app's retention applies
    assert "files.pick" in [r.get("method") for r in files.sink.access()]


async def test_the_file_carries_the_frame_label(files: Harness) -> None:
    await files.raise_label(DataClass.PERSONAL)
    response = await _upload(files, PDF)
    record = await _store(files).get("default", response.json()["id"])
    assert record is not None and record.label.data_class is DataClass.PERSONAL


@pytest.mark.parametrize(
    ("body", "status", "reason"),
    [
        (b"<svg><script>alert(1)</script></svg>", 400, "file_type_refused"),
        (b"MZ\x90\x00binary", 400, "file_type_refused"),
        (PDF.replace(b"/Catalog", b"/Catalog /OpenAction << /JS (x) >>"), 400, "file_unsafe"),
    ],
)
async def test_refused_content(files: Harness, body: bytes, status: int, reason: str) -> None:
    response = await _upload(files, body)
    assert response.status_code == status, response.text
    assert reason in response.json()["error"]["reason_codes"]
    assert response.json()["error"]["message_key"] == f"gateway.{reason}"
    assert not _store(files).rows


async def test_the_size_limit_is_configurable(files: Harness) -> None:
    _set_files(files, max_bytes=1024)
    response = await _upload(files, b"a" * 4096, name="x.txt")
    assert response.status_code == 413
    assert "file_too_large" in response.json()["error"]["reason_codes"]


async def test_request_refusals(files: Harness) -> None:
    assert (await _upload(files, PDF, **{"X-Papaia-Studio-File-Name": ""})).status_code == 400
    assert (await _upload(files, PDF, **{"X-Papaia-Studio-File-Name": "%ff"})).status_code == 400
    assert (await _upload(files, PDF, **{"X-Papaia-Studio-App": "BAD"})).status_code == 400
    assert (await _upload(files, PDF, **{CSRF_HEADER: "wrong"})).status_code == 403
    files.client.cookies.clear()
    assert (await _upload(files, PDF)).status_code == 401


async def test_an_app_without_the_file_permission_cannot_upload() -> None:
    h = await _harness(_manifest(("photo",)))
    try:
        response = await _upload(h, PDF)
        assert response.status_code == 403
        assert "undeclared" in response.json()["error"]["reason_codes"]
    finally:
        await h.client.aclose()


# ----------------------------------------------------------------- scanner


async def test_a_scanned_file_is_clean_before_anyone_reads_it(files: Harness) -> None:
    scanner = FakeScanner()
    files.gateway.rpc._scanner = scanner  # noqa: SLF001 - test hook
    response = await _upload(files, PDF)
    assert response.status_code == 201
    assert scanner.seen == [PDF]
    record = await _store(files).get("default", response.json()["id"])
    assert record is not None and (record.status, record.scanned_by) == ("clean", "clamav")


async def test_an_infected_file_is_refused_reported_and_not_kept(files: Harness) -> None:
    files.gateway.rpc._scanner = FakeScanner()  # noqa: SLF001 - test hook
    response = await _upload(files, b"report\n" + EICAR + b"\n", name="x.txt")
    assert response.status_code == 400
    assert "file_infected" in response.json()["error"]["reason_codes"]
    assert not _store(files).rows
    (event,) = files.sink.events("file_infected")
    assert event["signature"] == "Eicar-Test-Signature" and event["app"]
    assert "u-alice" not in str(event)  # a pseudonym, never the subject


async def test_a_file_above_the_scanner_limit_is_refused_as_too_large(files: Harness) -> None:
    """clamd's stream limit below the file: refused as too large, nothing kept (fail closed)."""

    async def limited(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\0")
        await reader.readexactly(4)
        writer.write(b"INSTREAM size limit exceeded. ERROR\0")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(limited, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        files.gateway.rpc._scanner = ClamdScanner(f"127.0.0.1:{port}", timeout=5)  # noqa: SLF001
        response = await _upload(files, PDF)
    finally:
        server.close()
        await server.wait_closed()
    assert response.status_code == 413
    assert response.json()["error"]["reason_codes"] == ["file_too_large"]
    assert not _store(files).rows


async def test_an_unreachable_scanner_refuses_the_file(files: Harness) -> None:
    files.gateway.rpc._scanner = FakeScanner(fail=True)  # noqa: SLF001 - test hook
    response = await _upload(files, PDF)
    assert response.status_code == 503
    assert "file_scanner_unavailable" in response.json()["error"]["reason_codes"]
    assert not _store(files).rows


async def test_kritis_takes_no_file_without_a_scanner(files: Harness) -> None:
    _set_files(files, require_scanner=True)
    response = await _upload(files, PDF)
    assert response.status_code == 503
    assert "file_scanner_required" in response.json()["error"]["reason_codes"]
    files.gateway.rpc._scanner = FakeScanner()  # noqa: SLF001 - test hook
    assert (await _upload(files, PDF)).status_code == 201


# ---------------------------------------------------------------- reading


async def test_info_and_download_through_the_sdk(files: Harness) -> None:
    file_id = (await _upload(files, PDF)).json()["id"]
    info = (await files.rpc("files.info", {"attachment_id": file_id})).json()
    assert info["ok"], info
    assert info["result"] == {
        "attachment_id": file_id,
        "name": "Bericht.pdf",
        "bytes": len(PDF),
        "mime": "application/pdf",
        "status": "clean",
    }
    opened = (await files.rpc("files.open", {"attachment_id": file_id})).json()["result"]
    assert opened["filename"] == "Bericht.pdf" and opened["mime"] == "application/pdf"
    download = await files.client.get(opened["download_url"])
    assert download.status_code == 200 and download.content == PDF
    assert download.headers["content-type"].startswith("application/pdf")
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["x-content-type-options"] == "nosniff"
    assert download.headers["content-security-policy"] == "sandbox; default-src 'none'"
    # One time only.
    assert (await files.client.get(opened["download_url"])).status_code == 404


async def test_reading_a_file_raises_the_frame_label() -> None:
    h = await _harness(_manifest(("file",), data_class="confidential"))
    try:
        file_id = (await _upload(h, PDF)).json()["id"]
        assert (await h.label()).data_class is not DataClass.CONFIDENTIAL
        await h.rpc("files.info", {"attachment_id": file_id})
        assert (await h.label()).data_class is DataClass.CONFIDENTIAL
    finally:
        await h.client.aclose()


async def test_the_file_route_serves_a_download_and_a_picture_inline(files: Harness) -> None:
    pdf_id = (await _upload(files, PDF)).json()["id"]
    served = await files.client.get(f"/gw/v1/files/{pdf_id}", headers=HEADERS)
    assert served.status_code == 200 and served.content == PDF
    assert served.headers["content-disposition"].startswith('attachment; filename="Bericht.pdf"')
    assert served.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert served.headers["x-content-type-options"] == "nosniff"
    picture_id = (await _upload(files, png(), name="Foto.png")).json()["id"]
    shown = await files.client.get(f"/gw/v1/files/{picture_id}", headers=HEADERS)
    assert shown.headers["content-type"] == "image/png"
    assert shown.headers["content-disposition"].startswith("inline;")
    missing = await files.client.get(f"/gw/v1/files/{new_attachment_id()}", headers=HEADERS)
    assert missing.status_code == 404


async def test_photos_and_files_do_not_stand_in_for_each_other(files: Harness) -> None:
    file_id = (await _upload(files, PDF)).json()["id"]
    # media.read hands bytes into the frame as a picture: never a picked PDF.
    read = (await files.rpc("media.read", {"attachment_id": file_id})).json()
    assert not read["ok"] and "attachment_unknown" in read["error"]["reason_codes"]
    photo = await files.client.get(f"/gw/v1/attachments/{file_id}", headers=HEADERS)
    assert photo.status_code == 404


async def test_a_pending_file_is_not_handed_out(files: Harness) -> None:
    file_id = (await _upload(files, PDF)).json()["id"]
    store = _store(files)
    store.rows[file_id] = replace(store.rows[file_id], status="pending")
    info = (await files.rpc("files.info", {"attachment_id": file_id})).json()
    assert not info["ok"] and "file_not_ready" in info["error"]["reason_codes"]


# ------------------------------------------------------------------ store


def _record(**changes: Any) -> AttachmentRecord:
    now = datetime(2026, 12, 30, tzinfo=UTC)
    base = AttachmentRecord(
        id=new_attachment_id(),
        tenant="t",
        app_id="a",
        release_id="r",
        owner_sub="s",
        mime="application/pdf",
        size_bytes=3,
        width=0,
        height=0,
        label=Label(DataClass.INTERNAL),
        data=b"pdf",
        created_at=now,
        kind="file",
        name="x.pdf",
    )
    return replace(base, **changes)


async def test_the_purge_removes_lost_scans_and_files_never_saved() -> None:
    store = MemoryAttachmentStore()
    now = datetime(2026, 12, 30, tzinfo=UTC)
    kept = _record(created_at=now - timedelta(days=3))
    lost = _record(status="pending", created_at=now - timedelta(hours=2))
    unsaved = _record(created_at=now - timedelta(days=2))
    fresh = _record(created_at=now - timedelta(hours=2))
    photo = _record(kind="photo", created_at=now - timedelta(days=9))
    for record in (kept, lost, unsaved, fresh, photo):
        await store.put(record)
    await store.attach("t", "a", [kept.id], now - timedelta(days=3))
    assert await store.purge(now) == 2
    assert set(store.rows) == {kept.id, fresh.id, photo.id}
    assert await store.usage("t", "a") == 9


async def test_files_are_deleted_by_kind_and_app_only() -> None:
    store = MemoryAttachmentStore()
    file_ = _record()
    photo = _record(kind="photo")
    other = _record(app_id="b")
    for record in (file_, photo, other):
        await store.put(record)
    gone = await store.delete_ids("t", "a", [file_.id, photo.id, other.id], "file")
    assert gone == 1 and set(store.rows) == {photo.id, other.id}


# ------------------------------------------------------------ report to the control plane


async def test_the_gateway_reports_its_file_settings_for_the_security_sheet(files: Harness) -> None:
    files.gateway.rpc._scanner = FakeScanner()  # noqa: SLF001 - test hook
    _set_files(files, require_scanner=True)
    await files.gateway.state.bundle(TENANT)
    await files.gateway.report_file_safety()
    ((tenant, report),) = files.control_plane.file_safety_reports
    assert tenant == TENANT
    assert report == {
        "max_bytes": files.gateway.rpc.settings.files.max_bytes,
        "kinds": ["pdf", "image", "text", "office"],
        "scanner": "clamav",
        "scanner_required": True,
    }


async def test_an_older_control_plane_without_the_route_is_no_error() -> None:
    seen: list[str] = []
    status = {"code": 404}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(status["code"])

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://cp")
    client = ControlPlaneClient(http, internal_secret="internal-secret")
    report = {"max_bytes": 1024, "kinds": ["pdf"], "scanner": None, "scanner_required": False}
    await client.report_file_safety("acme", report)
    assert seen == ["/internal/v1/tenants/acme/file-safety"]
    status["code"] = 500
    with pytest.raises(ControlPlaneError):
        await client.report_file_safety("acme", report)
    await http.aclose()
