"""Storage budgets per app: rows and file bytes (ADR-0118)."""

from __future__ import annotations

import io
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx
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
from PIL import Image
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.attachments import AttachmentRecord, PostgresAttachmentStore
from papaia_studio_gateway.controlplane import (
    DEFAULT_APP_FILE_BYTES,
    DEFAULT_APP_STORE_ROWS,
    Budgets,
    ControlPlaneClient,
    ControlPlaneError,
)
from papaia_studio_gateway.db import create_pool, migrate
from papaia_studio_gateway.errors import RpcError
from papaia_studio_gateway.ifc import Label
from papaia_studio_gateway.storage_budget import MEASURE_TTL, StorageMeter
from papaia_studio_gateway.store import AppStore
from papaia_studio_gateway.web import CSRF_HEADER

PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"


def _manifest() -> dict[str, Any]:
    manifest = without_llm(manifest_dict())
    manifest["spec"]["permissions"].append(
        {"kind": "media", "capture": ["photo", "file"], "class": "internal"}
    )
    return manifest


async def _harness(store: AppStore | None = None, budgets: dict[str, Any] | None = None) -> Harness:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=_manifest()))
    if budgets is not None:
        cp.bundle["budgets"] = budgets
    h = build_harness(cp, store=store)
    await h.gateway.state.poll_once()
    await h.login()
    return h


async def _close(h: Harness) -> None:
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _upload(h: Harness, body: bytes) -> httpx.Response:
    return await h.client.post(
        "/gw/v1/files",
        content=body,
        headers={
            CSRF_HEADER: h.csrf,
            "Origin": PUBLIC_URL,
            "Content-Type": "application/octet-stream",
            "X-Papaia-Studio-File-Name": quote("Beleg.pdf"),
            "X-Papaia-Studio-App": SLUG,
            "X-Papaia-Studio-Version": RELEASE_ID,
        },
    )


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (16, 16), (9, 9, 9)).save(out, "JPEG")
    return out.getvalue()


# ------------------------------------------------------------------ model and meter


def test_an_older_bundle_without_storage_limits_takes_the_platform_defaults() -> None:
    budgets = Budgets.model_validate({"app_monthly_tokens": 5, "apps": {}, "teams": {}})
    assert budgets.store_rows_limit("a") == DEFAULT_APP_STORE_ROWS == 1_000_000
    assert budgets.file_bytes_limit("a") == DEFAULT_APP_FILE_BYTES == 1 << 30
    own = Budgets.model_validate({"app_file_bytes": 10, "store_rows": {"a": 3}})
    assert (own.store_rows_limit("a"), own.store_rows_limit("b")) == (3, DEFAULT_APP_STORE_ROWS)
    assert own.file_bytes_limit("a") == 10


async def test_the_meter_counts_again_after_its_time_and_adds_what_it_wrote() -> None:
    now = [0.0]
    measured: list[str] = []

    async def rows(tenant: str, app_id: str) -> int | None:
        measured.append(app_id)
        return 8

    async def file_bytes(tenant: str, app_id: str) -> int | None:
        return 0

    meter = StorageMeter(rows=rows, file_bytes=file_bytes, clock=lambda: now[0])
    budgets = Budgets(store_rows={"a": 10})
    await meter.admit_rows("t", "a", budgets, 2)
    meter.wrote("t", "a", rows=2)
    with pytest.raises(RpcError) as refused:
        await meter.admit_rows("t", "a", budgets, 1)
    assert refused.value.reason_codes == ("storage_quota_exceeded",)
    assert refused.value.code.value == "quota_exceeded"
    assert measured == ["a"]
    now[0] += MEASURE_TTL + 1  # counted again: the database says 8
    await meter.admit_rows("t", "a", budgets, 2)
    meter.forget("t", "a")
    await meter.admit_rows("t", "a", budgets, 1)
    assert measured == ["a", "a", "a"]


# ------------------------------------------------------------------ file bytes (no database)


async def test_photos_and_files_stop_at_the_file_budget() -> None:
    h = await _harness(budgets={"file_bytes": {}, "app_file_bytes": len(PDF) + 10})
    try:
        first = await _upload(h, PDF)
        assert first.status_code == 201, first.text
        refused = await _upload(h, PDF)
        body = refused.json()["error"]
        assert body["code"] == "quota_exceeded"
        assert "storage_quota_exceeded" in body["reason_codes"]
        assert body["message_key"] == "gateway.storage_quota_exceeded"
    finally:
        await _close(h)


async def test_the_gateway_reports_what_each_app_keeps() -> None:
    h = await _harness()
    try:
        assert (await _upload(h, PDF)).status_code == 201
        await h.gateway.state.bundle(TENANT)
        await h.gateway.report_storage_usage()
        ((tenant, report),) = h.control_plane.storage_reports
        assert tenant == TENANT
        (app,) = report["apps"]
        assert app["store_rows"] == 0 and app["file_bytes"] == len(PDF)
    finally:
        await _close(h)


async def test_a_write_marks_its_tenant_for_the_next_quick_report() -> None:
    h = await _harness()
    try:
        await h.gateway.report_changed_storage()
        assert h.control_plane.storage_reports == []  # nothing written, nothing sent
        assert (await _upload(h, PDF)).status_code == 201
        await h.gateway.report_changed_storage()
        ((tenant, report),) = h.control_plane.storage_reports
        assert tenant == TENANT
        assert report["apps"] == [{"app_id": "app-1", "store_rows": 0, "file_bytes": len(PDF)}]
        assert h.gateway.rpc.storage.take_changed() == set()
        # A failed report keeps the app for the next one.
        h.gateway.rpc.storage.forget(TENANT, "app-1")
        h.control_plane.fail = True
        await h.gateway.report_changed_storage()
        h.control_plane.fail = False
        assert h.gateway.rpc.storage.take_changed() == {(TENANT, "app-1")}
    finally:
        await _close(h)


async def test_an_older_control_plane_without_the_usage_route_is_no_error() -> None:
    status = {"code": 404}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status["code"])

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://cp")
    client = ControlPlaneClient(http, internal_secret="internal-secret")
    apps = [{"app_id": str(uuid.uuid4()), "store_rows": 1, "file_bytes": 2}]
    await client.report_storage_usage("acme", apps)
    status["code"] = 500
    with pytest.raises(ControlPlaneError):
        await client.report_storage_usage("acme", apps)
    await http.aclose()


# ------------------------------------------------------------------ rows (database)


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


async def _insert(h: Harness, count: int, **extra: Any) -> dict[str, Any]:
    rows = [{"title": f"r{i}"} for i in range(count)]
    body: dict[str, Any] = (
        await h.rpc("store.insert", {"table": "requests", "rows": rows, **extra})
    ).json()
    return body


@pytest.mark.postgres
async def test_rows_stop_at_the_row_budget_and_a_resend_keeps_its_ids(
    pool: AsyncConnectionPool[Any],
) -> None:
    h = await _harness(AppStore(pool), {"app_store_rows": 3})
    try:
        key = str(uuid.uuid4())
        first = await _insert(h, 2, idempotency_key=key)
        assert first["ok"] is True, first
        over = await _insert(h, 2)
        assert over["ok"] is False
        assert over["error"]["code"] == "quota_exceeded"
        assert over["error"]["reason_codes"] == ["storage_quota_exceeded"]
        # The resend of a stored entry still gets its ids although the budget is full.
        assert (await _insert(h, 1)).get("ok") is True
        again = await _insert(h, 2, idempotency_key=key)
        assert again == {"ok": True, "result": {"ids": first["result"]["ids"], "duplicate": True}}
        # A new keyed entry above the budget leaves neither rows nor a receipt.
        fresh = await _insert(h, 1, idempotency_key=str(uuid.uuid4()))
        assert fresh["ok"] is False and fresh["error"]["code"] == "quota_exceeded"
        rows = (await h.rpc("store.query", {"table": "requests"})).json()["result"]["rows"]
        assert len(rows) == 3
        # Deleting makes room at once.
        deleted = await h.rpc("store.delete", {"table": "requests", "where": {"id": rows[0]["id"]}})
        assert deleted.json()["ok"] is True
        assert (await _insert(h, 1))["ok"] is True
        (usage,) = await h.gateway.storage_usage(TENANT)
        assert (usage["store_rows"], usage["file_bytes"]) == (3, 0)
    finally:
        await _close(h)


@pytest.mark.postgres
async def test_a_photo_counts_against_the_file_budget(pool: AsyncConnectionPool[Any]) -> None:
    h = await _harness(AppStore(pool), {"app_file_bytes": 10})
    try:
        photo = _jpeg()
        response = await h.client.post(
            "/gw/v1/attachments",
            content=photo,
            headers={
                CSRF_HEADER: h.csrf,
                "Origin": PUBLIC_URL,
                "Content-Type": "image/jpeg",
                "X-Papaia-Studio-App": SLUG,
                "X-Papaia-Studio-Version": RELEASE_ID,
            },
        )
        assert response.json()["error"]["reason_codes"] == ["storage_quota_exceeded"]
    finally:
        await _close(h)


@pytest.mark.postgres
async def test_a_real_app_id_maps_back_from_its_schema_and_its_files(
    pool: AsyncConnectionPool[Any],
) -> None:
    """Counts by schema and by attachment row name the app id the control plane knows."""
    app_id = str(uuid.uuid4())
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=_manifest(), app_id=app_id))
    cp.bundle["budgets"] = {"store_rows": {app_id: 2}}
    store = AppStore(pool)
    h = build_harness(cp, store=store)
    await h.gateway.state.poll_once()
    await h.login()
    try:
        assert (await _insert(h, 2))["ok"] is True
        over = await _insert(h, 1)
        assert over["ok"] is False and over["error"]["code"] == "quota_exceeded"
        assert await store.row_count(TENANT, app_id) == 2
        assert await store.row_usage(TENANT) == {app_id: 2}
        files = PostgresAttachmentStore(pool)
        await files.put(
            AttachmentRecord(
                id=str(uuid.uuid4()),
                tenant=TENANT,
                app_id=app_id,
                release_id=RELEASE_ID,
                owner_sub="u-a",
                mime="application/pdf",
                size_bytes=len(PDF),
                width=0,
                height=0,
                label=Label.of_source(DataClass.INTERNAL, ()),
                data=PDF,
                created_at=datetime.now(UTC),
                kind="file",
                name="Beleg.pdf",
                status="clean",
            )
        )
        assert await files.usage_by_app(TENANT) == {app_id: len(PDF)}
    finally:
        await _close(h)
