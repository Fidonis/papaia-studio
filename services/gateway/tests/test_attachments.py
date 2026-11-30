"""Photo attachments and the PDF form report (S6)."""

from __future__ import annotations

import base64
import io
from collections.abc import AsyncIterator
from typing import Any

import pytest
from gateway_testkit import (
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    FakeControlPlane,
    Harness,
    build_harness,
    manifest_dict,
    release_doc,
)
from PIL import Image

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.attachments import AttachmentError, inspect_jpeg
from papaia_studio_gateway.exporter import (
    ExportMeta,
    FormField,
    FormPhoto,
    FormSection,
    render_form,
)
from papaia_studio_gateway.web import CSRF_HEADER


def jpeg(width: int = 64, height: int = 48, *, exif: bool = True) -> bytes:
    """A real JPEG, optionally with an EXIF block holding a GPS-like tag and a comment."""
    out = io.BytesIO()
    image = Image.new("RGB", (width, height), (200, 30, 30))
    extra: dict[str, Any] = {}
    if exif:
        data = Image.Exif()
        data[0x010F] = "SecretCam"  # Make
        data[0x013B] = "Erika Mustermann"  # Artist: a person
        extra["exif"] = data.tobytes()
        extra["comment"] = b"taken at home"
    image.save(out, "JPEG", **extra)
    return out.getvalue()


def _media_manifest(data_class: str = "internal") -> dict[str, Any]:
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "media", "capture": ["photo"], "class": data_class}
    )
    return manifest


@pytest.fixture
async def media() -> AsyncIterator[Harness]:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=_media_manifest()))
    h = build_harness(cp)
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _upload(h: Harness, body: bytes, **headers: str) -> Any:
    base = {
        CSRF_HEADER: h.csrf,
        "Origin": PUBLIC_URL,
        "Content-Type": "image/jpeg",
        "X-Papaia-Studio-App": SLUG,
        "X-Papaia-Studio-Version": RELEASE_ID,
    }
    return await h.client.post("/gw/v1/attachments", content=body, headers=base | headers)


# ----------------------------------------------------------------- the parser


def test_metadata_is_stripped_and_dimensions_read() -> None:
    raw = jpeg(64, 48)
    assert b"SecretCam" in raw and b"taken at home" in raw
    clean, width, height = inspect_jpeg(raw)
    assert (width, height) == (64, 48)
    assert b"SecretCam" not in clean and b"taken at home" not in clean
    assert b"Exif" not in clean
    # Still a decodable image of the same size.
    assert Image.open(io.BytesIO(clean)).size == (64, 48)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"GIF89a....",
        b"\xff\xd8\xff",
        b"\xff\xd8\xff\xe0\x00\x10JFIF",  # truncated segment
        b"\xff\xd8\x00\x00",
        b"\xff\xd8\xff\xd9",  # no image data
    ],
)
def test_malformed_uploads_are_refused(data: bytes) -> None:
    with pytest.raises(AttachmentError):
        inspect_jpeg(data)


def test_oversized_images_are_refused() -> None:
    with pytest.raises(AttachmentError, match="4096"):
        inspect_jpeg(jpeg(4100, 8, exif=False))
    with pytest.raises(AttachmentError, match="10 MiB"):
        inspect_jpeg(b"\xff\xd8\xff" + b"\0" * (10 * 1024 * 1024))


# ---------------------------------------------------------------- the routes


async def test_upload_read_and_label(media: Harness) -> None:
    response = await _upload(media, jpeg())
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["width"] == 64 and body["height"] == 48
    store = media.gateway.rpc.attachments
    assert store is not None
    record = await store.get("default", body["id"])
    assert record is not None and b"SecretCam" not in record.data
    assert record.label.data_class is DataClass.INTERNAL
    assert record.expires_at is not None  # app retention_days applies

    read = await media.client.get(
        f"/gw/v1/attachments/{body['id']}",
        headers={"X-Papaia-Studio-App": SLUG, "X-Papaia-Studio-Version": RELEASE_ID},
    )
    assert read.status_code == 200
    assert read.headers["content-type"] == "image/jpeg"
    assert read.headers["cache-control"] == "no-store"
    assert read.content == record.data
    assert (await media.label()).data_class is DataClass.INTERNAL

    via_sdk = await media.rpc("media.read", {"attachment_id": body["id"]})
    result = via_sdk.json()["result"]
    assert base64.b64decode(result["data"]) == record.data
    decisions = [r.get("method") for r in media.sink.access()]
    assert "media.capture" in decisions and "media.read" in decisions


async def test_photo_carries_the_frame_label_as_well_as_the_media_class(media: Harness) -> None:
    # The frame already read personal data: a photo it stores must not be
    # labelled "internal" only, or the label would launder that data.
    await media.raise_label(DataClass.PERSONAL)
    response = await _upload(media, jpeg())
    assert response.status_code == 201, response.text
    store = media.gateway.rpc.attachments
    assert store is not None
    record = await store.get("default", response.json()["id"])
    assert record is not None
    assert record.label.data_class is DataClass.PERSONAL


async def test_upload_refusals(media: Harness) -> None:
    assert (await _upload(media, b"not a jpeg")).status_code == 400
    assert (await _upload(media, jpeg(), **{"Content-Type": "image/png"})).status_code == 400
    assert (await _upload(media, jpeg(), **{"X-Papaia-Studio-App": "BAD"})).status_code == 400
    assert (await _upload(media, jpeg(), **{CSRF_HEADER: "wrong"})).status_code == 403
    media.client.cookies.clear()
    assert (await _upload(media, jpeg())).status_code == 401


async def test_unknown_or_foreign_attachment_is_not_found(media: Harness) -> None:
    missing = "00000000-0000-4000-8000-000000000000"
    read = await media.client.get(
        f"/gw/v1/attachments/{missing}",
        headers={"X-Papaia-Studio-App": SLUG, "X-Papaia-Studio-Version": RELEASE_ID},
    )
    assert read.status_code == 404
    bad = await media.client.get(
        "/gw/v1/attachments/not-a-uuid",
        headers={"X-Papaia-Studio-App": SLUG, "X-Papaia-Studio-Version": RELEASE_ID},
    )
    assert bad.status_code == 400


async def test_app_without_media_permission_cannot_upload(harness: Harness) -> None:
    await harness.login()
    response = await _upload(harness, jpeg())
    assert response.status_code == 403
    assert "undeclared" in response.json()["error"]["reason_codes"]


# --------------------------------------------------------------- form report


def test_form_layout_renders_sections_and_photos() -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    document = render_form(
        sections=[
            FormSection(
                "Befund", [FormField("Ort", "Halle 2"), FormField("Mangel", "Riss " * 300)]
            ),
            FormSection("Unterschrift", []),
        ],
        photos=[FormPhoto(inspect_jpeg(jpeg(800, 600))[0], 800, 600)],
        meta=ExportMeta(
            app_name="Mängelbericht",
            release="r1",
            data_class="internal",
            exported_at=datetime(2026, 11, 15, tzinfo=UTC),
            title="Prüfprotokoll",
            watermark="pseudo 2026-11-15 d-1",
        ),
        filename="report.pdf",
    )
    assert document.media_type == "application/pdf"
    assert document.content.startswith(b"%PDF")
    assert b"/Subtype /Image" in document.content or b"/Image" in document.content


async def test_form_export_joins_photo_labels(media: Harness) -> None:
    upload = (await _upload(media, jpeg())).json()
    response = await media.rpc(
        "export.create",
        {
            "format": "pdf",
            "layout": "form",
            "title": "Prüfprotokoll",
            "sections": [{"heading": "Befund", "fields": [{"label": "Ort", "value": "Halle 2"}]}],
            "attachments": [upload["id"]],
        },
    )
    body = response.json()
    assert body["ok"] is True, body
    assert body["result"]["export_id"]
    download = await media.client.get(body["result"]["download_url"])
    assert download.status_code == 200 and download.content.startswith(b"%PDF")


async def test_form_export_needs_pdf_and_sections(media: Harness) -> None:
    response = await media.rpc("export.create", {"format": "csv", "layout": "form"})
    assert response.json()["ok"] is False
