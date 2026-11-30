"""M5: ZIP and folder uploads, the check report and applying guided fixes (ADR-0038)."""

from __future__ import annotations

import io
import zipfile
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import BundleImport, TrailEvent
from papaia_studio_control_plane.services.imports import purge_imports, slug_from_name

TEAM = "controlling"
PRIVATE_MANIFEST = """apiVersion: papaia-studio/v1
kind: App
metadata: {slug: upload-target, name: Upload target, team: controlling, purpose: Test}
spec:
  entry: index.html
  visibility: {reach: private}
  permissions: []
"""

INLINE = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Tool</title></head>'
    b'<body><p id="o"></p><script>document.getElementById("o").textContent = "hi";</script>'
    b"</body></html>"
)
CLEAN = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Tool</title></head>'
    b"<body><p>hi</p></body></html>"
)


def _zip(entries: dict[str, bytes], *, method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=method) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


async def _import_app(
    flow: Any, *, archive: bytes | None = None, files: list[tuple[str, bytes]] | None = None
) -> Any:
    multipart: list[tuple[str, tuple[str, bytes, str]]] = []
    if archive is not None:
        multipart.append(("archive", ("tool.zip", archive, "application/zip")))
    for path, content in files or []:
        multipart.append(("files", (path, content, "application/octet-stream")))
    return await flow.api.request(
        "POST",
        "/api/v1/apps:import",
        flow.AUTHOR,
        claims=flow.author_claims(),
        data={"name": "Mein Tool", "team": TEAM, "purpose": "Count visitors"},
        files=multipart,
    )


async def test_single_html_in_a_zip_becomes_a_private_app_with_a_fix(flow: Any) -> None:
    """One HTML file in a folder: index.html, generated manifest, inline-script fix offered."""
    response = await _import_app(flow, archive=_zip({"export/Mein Tool.html": INLINE}))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["app"]["slug"].startswith("mein-tool-")
    assert body["app"]["reach"] == "private"
    assert body["manifest_generated"] is True
    assert body["entry"] == "index.html"
    assert body["draft"] == "main"
    assert (body["files_added"], body["files_replaced"], body["files_removed"]) == (2, 0, 0)
    codes = {f["code"] for f in body["report"]["findings"]}
    assert {"import.single_html", "import.manifest_generated", "html.inline_script"} <= codes
    fix = next(f for f in body["fixes"] if f["code"] == "html.inline_script")
    assert fix["kind"] == "auto"
    assert fix["title_key"] == "fix.html.inline_script.title"
    assert fix["patch"].startswith("---")

    # The fix is a further commit; the re-run report no longer has the finding.
    app_id = body["app"]["id"]
    fixed = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/current/imports/{body['import_id']}:apply-fixes",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"fix_ids": [fix["id"]]},
    )
    assert fixed.status_code == 201, fixed.text
    after = fixed.json()
    assert after["commit_sha"] != body["commit_sha"]
    assert after["files_added"] == 1  # inline-1.js
    assert "html.inline_script" not in {f["code"] for f in after["report"]["findings"]}
    assert await flow.head(app_id) == after["commit_sha"]

    # The fixes belonged to the earlier commit: applying them again is refused.
    again = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/main/imports/{body['import_id']}:apply-fixes",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"fix_ids": [fix["id"]]},
    )
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "draft_moved"


async def test_trail_records_counts_and_digest_but_no_file_names(
    flow: Any, ctx: AppContext
) -> None:
    """File names can carry personal data; the trail keeps counts and the digest."""
    response = await _import_app(flow, files=[("Kundenliste Meier.html", CLEAN)])
    assert response.status_code == 201, response.text
    async with ctx.db.session() as session:
        events = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "draft.imported")
                )
            )
            .scalars()
            .all()
        )
    assert len(events) == 1
    assert "Meier" not in str(events[0].body)
    data = events[0].body["data"]
    assert data["files_added"] == 2
    assert len(data["archive_sha256"]) == 64


@pytest.mark.parametrize(
    ("entries", "code", "status"),
    [
        ({"../evil.html": CLEAN}, "import_path_invalid", 422),
        ({"/abs/index.html": CLEAN}, "import_path_invalid", 422),
        ({"a/Index.html": CLEAN, "a/index.html": CLEAN}, "import_duplicate_path", 422),
        ({"bomb.txt": b"0" * (2 * 1024 * 1024)}, "import_compression_ratio", 422),
    ],
)
async def test_hostile_archives_are_refused_and_create_nothing(
    flow: Any, entries: dict[str, bytes], code: str, status: int
) -> None:
    """Path tricks, case duplicates and zip bombs: a problem code, no app."""
    response = await _import_app(flow, archive=_zip(entries))
    assert response.status_code == status, response.text
    assert response.json()["code"] == code
    listed = await flow.api.request("GET", "/api/v1/apps", flow.AUTHOR, claims=flow.author_claims())
    assert listed.json()["items"] == []


async def test_not_a_zip_and_payload_mistakes(flow: Any) -> None:
    """Garbage, nothing at all, or both kinds of payload at once."""
    garbage = await _import_app(flow, archive=b"not a zip")
    assert garbage.status_code == 422
    assert garbage.json()["code"] == "import_path_invalid"
    nothing = await _import_app(flow)
    assert nothing.status_code == 422
    assert nothing.json()["code"] == "import_payload_invalid"
    both = await _import_app(flow, archive=_zip({"index.html": CLEAN}), files=[("x.html", CLEAN)])
    assert both.status_code == 422
    assert both.json()["code"] == "import_payload_invalid"


async def test_oversized_archive_is_413(flow: Any) -> None:
    """More than 10 MiB compressed is refused before reading the archive."""
    big = _zip({"index.html": bytes(range(256)) * (45 * 1024)}, method=zipfile.ZIP_STORED)
    assert len(big) > 10 * 1024 * 1024
    response = await _import_app(flow, archive=big)
    assert response.status_code == 413, response.text
    assert response.json()["code"] == "import_too_large"


async def test_draft_import_replace_and_merge_keep_the_manifest(flow: Any) -> None:
    """Into an existing draft: owners only, replace removes, merge keeps; manifest stays."""
    app = await flow.create_app("upload-target")
    app_id = app["id"]
    await flow.commit(
        app_id,
        {
            "papaia-studio.yaml": PRIVATE_MANIFEST,
            "old.js": "export {};",
        },
    )
    url = f"/api/v1/apps/{app_id}/drafts/main:import"

    stranger = await flow.api.request(
        "POST",
        url,
        "u-mallory",
        claims=flow.author_claims("u-mallory"),
        files=[("files", ("index.html", CLEAN, "text/html"))],
    )
    assert stranger.status_code == 404

    merged = await flow.api.request(
        "POST",
        url,
        flow.AUTHOR,
        claims=flow.author_claims(),
        data={"mode": "merge", "message": "New page"},
        files=[("files", ("index.html", CLEAN, "text/html"))],
    )
    assert merged.status_code == 201, merged.text
    body = merged.json()
    assert body["manifest_generated"] is False
    assert body["files_removed"] == 0
    assert "import.manifest_generated" not in {f["code"] for f in body["report"]["findings"]}

    same = await flow.api.request(
        "POST",
        url,
        flow.AUTHOR,
        claims=flow.author_claims(),
        data={"mode": "merge"},
        files=[("files", ("index.html", CLEAN, "text/html"))],
    )
    assert same.status_code == 409
    assert same.json()["code"] == "import_no_changes"

    replaced = await flow.api.request(
        "POST",
        url,
        flow.AUTHOR,
        claims=flow.author_claims(),
        data={"mode": "replace"},
        files=[("files", ("site/index.html", INLINE, "text/html"))],
    )
    assert replaced.status_code == 201, replaced.text
    body = replaced.json()
    assert body["files_replaced"] == 1  # index.html changed
    assert body["files_removed"] == 1  # old.js
    files = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/commits/{body['commit_sha']}/files",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert sorted(files.json()["files"]) == ["index.html", "papaia-studio.yaml"]


async def test_apply_fixes_refuses_ids_not_in_the_report(flow: Any) -> None:
    """Only ids proposed for this upload, and at least one."""
    created = (await _import_app(flow, files=[("index.html", INLINE)])).json()
    url = (
        f"/api/v1/apps/{created['app']['id']}/drafts/main/imports/{created['import_id']}"
        ":apply-fixes"
    )
    unknown = await flow.api.request(
        "POST", url, flow.AUTHOR, claims=flow.author_claims(), json={"fix_ids": ["x:y:1"]}
    )
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "fix_not_available"
    empty = await flow.api.request(
        "POST", url, flow.AUTHOR, claims=flow.author_claims(), json={"fix_ids": []}
    )
    assert empty.status_code == 422
    missing = await flow.api.request(
        "POST",
        f"/api/v1/apps/{created['app']['id']}/drafts/main/imports/"
        "00000000-0000-0000-0000-000000000000:apply-fixes",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"fix_ids": ["a"]},
    )
    assert missing.status_code == 404


async def test_import_rows_are_purged_after_thirty_days(flow: Any, ctx: AppContext) -> None:
    """The jobs runner deletes rows older than the retention."""
    assert (await _import_app(flow, files=[("index.html", CLEAN)])).status_code == 201
    async with ctx.db.session() as session:
        assert await purge_imports(ctx, session, ctx.clock()) == 0
        later = ctx.clock() + timedelta(days=31)
        assert await purge_imports(ctx, session, later) == 1
        assert (await session.execute(select(BundleImport))).first() is None


@pytest.mark.parametrize(
    ("name", "prefix"),
    [
        ("Mein Tool", "mein-tool-"),
        ("Übersicht Aufträge", "ubersicht-auftrage-"),
        ("!!!", "app-"),
        ("x" * 120, "x" * 33 + "-"),
    ],
)
def test_slug_from_name(name: str, prefix: str) -> None:
    """Readable, valid slugs; the random suffix keeps equal names apart."""
    slug = slug_from_name(name, "abc123")
    assert slug.startswith(prefix)
    assert slug.endswith("-abc123")
    assert 3 <= len(slug) <= 40
