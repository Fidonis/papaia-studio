"""Picked files with the real database: attachment table and entries (ADR-0117)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import psycopg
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
    without_llm,
)
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.attachments import (
    AttachmentRecord,
    MemoryAttachmentStore,
    PostgresAttachmentStore,
)
from papaia_studio_gateway.db import create_pool, migrate
from papaia_studio_gateway.ifc import Label
from papaia_studio_gateway.store import AppStore
from papaia_studio_gateway.web import CSRF_HEADER

pytestmark = pytest.mark.postgres

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"


@pytest.fixture
async def pool(postgres_dsn: str) -> AsyncIterator[AsyncConnectionPool[Any]]:
    name = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(postgres_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    pool = await create_pool(postgres_dsn.rsplit("/", 1)[0] + f"/{name}", max_size=4)
    await migrate(pool)
    try:
        yield pool
    finally:
        await pool.close()
        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


def _record(**changes: Any) -> AttachmentRecord:
    values: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "tenant": TENANT,
        "app_id": "app-1",
        "release_id": "r1",
        "owner_sub": "u-a",
        "mime": "application/pdf",
        "size_bytes": 3,
        "width": 0,
        "height": 0,
        "label": Label.of_source(DataClass.INTERNAL, ()),
        "data": b"abc",
        "created_at": NOW,
        "kind": "file",
        "name": "Bericht.pdf",
        "status": "pending",
    }
    return AttachmentRecord(**(values | changes))


async def test_file_records_scan_state_attachment_and_purge(
    pool: AsyncConnectionPool[Any],
) -> None:
    store = PostgresAttachmentStore(pool)
    pending = _record()
    await store.put(pending)
    loaded = await store.get(TENANT, pending.id)
    assert loaded == pending and not loaded.readable
    await store.mark_clean(TENANT, pending.id, "clamav")
    clean = await store.get(TENANT, pending.id)
    assert clean is not None and clean.readable and clean.scanned_by == "clamav"
    await store.attach(TENANT, "app-1", [pending.id], NOW)
    attached = await store.get(TENANT, pending.id)
    assert attached is not None and attached.attached_at == NOW
    assert await store.usage(TENANT, "app-1") == 3

    stale_pending = _record(created_at=NOW - timedelta(hours=2))
    never_saved = _record(status="clean", created_at=NOW - timedelta(days=2))
    photo = _record(kind="photo", status="clean", name=None, created_at=NOW - timedelta(days=2))
    for record in (stale_pending, never_saved, photo):
        await store.put(record)
    # Pending above an hour and files never saved above a day go; photos and saved files stay.
    assert await store.purge(NOW) == 2
    assert await store.get(TENANT, pending.id) is not None
    assert await store.get(TENANT, photo.id) is not None
    # Only files of the app are removed by id.
    assert await store.delete_ids(TENANT, "app-1", [pending.id, photo.id], "file") == 1
    assert await store.get(TENANT, photo.id) is not None


async def test_deleting_the_entry_deletes_the_file_it_held(pool: AsyncConnectionPool[Any]) -> None:
    manifest = without_llm(manifest_dict())
    manifest["spec"]["permissions"].append(
        {"kind": "media", "capture": ["file"], "class": "internal"}
    )
    (table,) = [t for t in manifest["spec"]["store"]["tables"] if t["name"] == "requests"]
    table["columns"].append({"name": "receipt", "type": "attachment"})
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest))
    h: Harness = build_harness(cp, store=AppStore(pool))
    await h.gateway.state.poll_once()
    await h.login()
    try:
        uploaded = await h.client.post(
            "/gw/v1/files",
            content=PDF,
            headers={
                CSRF_HEADER: h.csrf,
                "Origin": PUBLIC_URL,
                "Content-Type": "application/octet-stream",
                "X-Papaia-Studio-File-Name": quote("Beleg.pdf"),
                "X-Papaia-Studio-App": SLUG,
                "X-Papaia-Studio-Version": RELEASE_ID,
            },
        )
        assert uploaded.status_code == 201, uploaded.text
        file_id = uploaded.json()["id"]
        attachments = h.gateway.rpc.attachments
        assert isinstance(attachments, MemoryAttachmentStore)

        inserted = await h.rpc(
            "store.insert", {"table": "requests", "rows": [{"title": "a", "receipt": file_id}]}
        )
        assert inserted.json()["ok"] is True, inserted.json()
        assert attachments.rows[file_id].attached_at is not None
        (row_id,) = inserted.json()["result"]["ids"]

        deleted = await h.rpc("store.delete", {"table": "requests", "where": {"id": row_id}})
        assert deleted.json()["ok"] is True, deleted.json()
        assert file_id not in attachments.rows
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()
