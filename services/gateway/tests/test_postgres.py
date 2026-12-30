"""PostgreSQL-backed tests: migrations, sessions, downloads, budgets, app store, SQL views.

Each test gets its own database so tests stay independent; the container is
shared for the session (see ``gateway_testkit.postgres_dsn``).
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from gateway_testkit import (
    APP_ID,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
    without_llm,
)
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.controlplane import DataSourceConfig, ViewConfig, ViewParamSpec
from papaia_studio_gateway.crypto import SealedBox, token_digest
from papaia_studio_gateway.db import create_pool, migrate
from papaia_studio_gateway.decisions import DecisionQuery, DecisionRecord, PostgresDecisionLog
from papaia_studio_gateway.downloads import Download, PostgresDownloadStore
from papaia_studio_gateway.frames import Frame, PostgresFrameStore, implicit_frame_key
from papaia_studio_gateway.ifc import BOTTOM, Label
from papaia_studio_gateway.keys import FileKeyStore, KeyRing, SigningKey, first_maintenance
from papaia_studio_gateway.llm import PostgresBudgetLedger
from papaia_studio_gateway.oauth import (
    USER_CODE_ALPHABET,
    Channel,
    DeviceRequest,
    Grant,
    PostgresOAuthStore,
    TokenRecord,
)
from papaia_studio_gateway.oidc import TokenResponse
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sessions import (
    MemorySessionStore,
    PostgresSessionStore,
    Session,
    seal_tokens,
)
from papaia_studio_gateway.store import AppStore, schema_name
from papaia_studio_gateway.usage import UsageTracker
from papaia_studio_gateway.views import ViewError, ViewExecutor
from papaia_studio_gateway.volume import AppFreeze, PostgresVolumeStore

pytestmark = pytest.mark.postgres

# Test-only SQL: identifiers come from schema_name(), values are literals.
# ruff: noqa: S608


@pytest.fixture
async def database(postgres_dsn: str) -> AsyncIterator[str]:
    name = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(postgres_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    dsn = postgres_dsn.rsplit("/", 1)[0] + f"/{name}"
    try:
        yield dsn
    finally:
        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
async def pool(database: str) -> AsyncIterator[AsyncConnectionPool[Any]]:
    pool = await create_pool(database, max_size=4)
    await migrate(pool)
    try:
        yield pool
    finally:
        await pool.close()


async def test_migrations_are_idempotent(pool: AsyncConnectionPool[Any]) -> None:
    first = await migrate(pool)
    second = await migrate(pool)
    assert first == second >= 1
    async with pool.connection() as conn:
        result = await conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'gateway'"
        )
        tables = {row[0] for row in await result.fetchall()}
    assert {"sessions", "principals", "app_tables", "app_releases", "llm_usage"} <= tables


async def test_the_address_of_a_person_comes_from_the_newest_running_session(
    pool: AsyncConnectionPool[Any],
) -> None:
    box = SealedBox(bytes(32))
    now = datetime.now(UTC).replace(microsecond=0)
    for store in (PostgresSessionStore(pool), MemorySessionStore()):

        async def sign_in(name: str, email: str | None, age: int, **changes: Any) -> None:
            created = now - timedelta(minutes=age)
            session = Session(
                id_hash=token_digest(name),
                identity=default_identity(sub="u-eve", email=email),
                sealed_tokens=seal_tokens(box, TokenResponse("at", None, None, None)),
                csrf_hash=token_digest("csrf"),
                created_at=created,
                last_seen=created,
                expires_at=now + timedelta(hours=1),
            )
            await store.create(replace(session, **changes))  # noqa: B023 - called in this turn

        await sign_in("old", "old@example.org", 50)
        await sign_in("new", "new@example.org", 40)
        await sign_in("none", None, 30)
        await sign_in("ended", "ended@example.org", 20, expires_at=now)
        await sign_in("terminal", "kiosk@example.org", 10, kind="kiosk")
        assert await store.address_of(TENANT, "u-eve", now) == "new@example.org"
        assert await store.address_of("other", "u-eve", now) is None
        await store.delete_subject(TENANT, "u-eve")
        assert await store.address_of(TENANT, "u-eve", now) is None


async def test_gateways_starting_together_on_an_empty_store_share_one_first_key(
    database: str, tmp_path: Path
) -> None:
    class SlowStore(FileKeyStore):
        """Leaves time between looking for a key and creating one."""

        def load(self) -> list[SigningKey]:
            keys = super().load()
            time.sleep(0.2)
            return keys

    async def start() -> KeyRing:
        ring = KeyRing(
            SlowStore(tmp_path),
            rotation_period=timedelta(days=30),
            activation_delay=timedelta(hours=1),
            retire_after=timedelta(hours=2),
        )
        own = await create_pool(database, max_size=1)
        try:
            await first_maintenance(ring, own)
        finally:
            await own.close()
        return ring

    rings = await asyncio.gather(*(start() for _ in range(3)))
    assert len({ring.signing_key().kid for ring in rings}) == 1
    assert len(FileKeyStore(tmp_path).load()) == 1
    assert all(ring.jwks() == rings[0].jwks() for ring in rings)


async def test_session_store_round_trip(pool: AsyncConnectionPool[Any]) -> None:
    store = PostgresSessionStore(pool)
    box = SealedBox(bytes(32))
    now = datetime.now(UTC).replace(microsecond=0)
    session = Session(
        id_hash=token_digest("sid"),
        identity=default_identity(),
        sealed_tokens=seal_tokens(box, TokenResponse("at", "it", "rt", None)),
        csrf_hash=token_digest("csrf"),
        created_at=now,
        last_seen=now,
        expires_at=now + timedelta(hours=1),
    )
    await store.create(session)
    loaded = await store.get(session.id_hash)
    assert loaded is not None
    assert loaded.identity == session.identity
    assert loaded.tokens(box).access_token == "at"
    await store.raise_context(session.id_hash, "a@r", DataClass.CONFIDENTIAL)
    await store.raise_context(session.id_hash, "a@r", DataClass.INTERNAL)  # never lowers
    loaded = await store.get(session.id_hash)
    assert loaded is not None and loaded.context_class("a@r") is DataClass.CONFIDENTIAL
    touched = await store.touch(loaded, now + timedelta(minutes=5))
    assert touched.last_seen == now + timedelta(minutes=5)
    await store.update_tokens(
        session.id_hash, seal_tokens(box, TokenResponse("at2", None, None, None))
    )
    loaded = await store.get(session.id_hash)
    assert loaded is not None and loaded.tokens(box).access_token == "at2"
    assert await store.purge_expired(now + timedelta(hours=2)) == 1
    assert await store.get(session.id_hash) is None
    await store.delete(session.id_hash)  # deleting twice is harmless
    async with pool.connection() as conn:
        result = await conn.execute("SELECT count(*) FROM gateway.principals")
        row = await result.fetchone()
    assert row is not None and row[0] == 1


async def test_download_store_is_one_time_and_session_bound(
    pool: AsyncConnectionPool[Any],
) -> None:
    store = PostgresDownloadStore(pool)
    now = datetime.now(UTC)
    label = Label.of_source(DataClass.PERSONAL, ["hr"])
    item = Download(
        TENANT,
        b"s" * 32,
        "a.csv",
        "text/csv",
        b"x",
        now + timedelta(minutes=5),
        app_id=str(APP_ID),
        label=label,
        frame_key=b"f" * 32,
    )
    await store.put("d1", item)
    assert await store.take("d1", b"o" * 32, now) is None
    taken = await store.take("d1", b"s" * 32, now)
    assert taken is not None and taken.content == b"x"
    # RT-02: the export keeps its app, label and frame for the mail sink.
    assert taken.app_id == str(APP_ID) and taken.label == label
    assert taken.frame_key == b"f" * 32
    assert await store.take("d1", b"s" * 32, now) is None
    await store.put("d2", item)
    await store.purge(now + timedelta(hours=1))
    assert await store.take("d2", b"s" * 32, now) is None


async def test_budget_ledger_accumulates(pool: AsyncConnectionPool[Any]) -> None:
    ledger = PostgresBudgetLedger(pool)
    assert await ledger.used(TENANT, "app", APP_ID, "2026-11") == 0
    await ledger.add(TENANT, "app", APP_ID, "2026-11", 10)
    await ledger.add(TENANT, "app", APP_ID, "2026-11", 5)
    assert await ledger.used(TENANT, "app", APP_ID, "2026-11") == 15
    assert await ledger.used(TENANT, "app", APP_ID, "2026-12") == 0


# ---------------------------------------------------------------------------
# App store through the RPC surface
# ---------------------------------------------------------------------------


@pytest.fixture
async def store_harness(pool: AsyncConnectionPool[Any]) -> AsyncIterator[Harness]:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=without_llm(manifest_dict())))
    h = build_harness(cp, store=AppStore(pool))
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _ok(h: Harness, method: str, params: dict[str, Any]) -> Any:
    response = await h.rpc(method, params)
    body = response.json()
    assert body["ok"] is True, body
    return body["result"]


async def test_paging_survives_changes_between_two_pages(store_harness: Harness) -> None:
    """Neither a new nor a removed entry repeats or hides another one (ADR-0088)."""
    h = store_harness
    await h.login()

    async def add(count: int) -> list[str]:
        rows = [{"title": "x", "count": i} for i in range(count)]
        ids: list[str] = (await _ok(h, "store.insert", {"table": "requests", "rows": rows}))["ids"]
        return ids

    there = sorted(await add(20))
    first = await _ok(h, "store.query", {"table": "requests", "limit": 10})
    assert [r["id"] for r in first["rows"]] == there[:10]
    # Entries before and after the end of the first page; one read before goes away.
    await add(20)
    await _ok(h, "store.delete", {"table": "requests", "where": {"id": there[0]}})
    seen, token = list(first["rows"]), first["next_page_token"]
    while token is not None:
        page = await _ok(h, "store.query", {"table": "requests", "limit": 10, "page_token": token})
        seen += page["rows"]
        token = page["next_page_token"]
    ids = [r["id"] for r in seen]
    assert len(ids) == len(set(ids))
    assert set(there) <= set(ids)


async def test_store_crud_and_paging(store_harness: Harness) -> None:
    h = store_harness
    await h.login()
    rows = [
        {
            "title": f"Item {i}",
            "amount": f"{i}.50",
            "due": "2026-12-01",
            "urgent": i % 2 == 0,
            "count": i,
        }
        for i in range(5)
    ]
    ids = (await _ok(h, "store.insert", {"table": "requests", "rows": rows}))["ids"]
    assert len(ids) == 5
    page = await _ok(
        h,
        "store.query",
        {"table": "requests", "order_by": [{"column": "count", "direction": "desc"}], "limit": 2},
    )
    assert [r["count"] for r in page["rows"]] == [4, 3]
    assert page["rows"][0]["amount"] == "4.50"
    assert page["rows"][0]["due"] == "2026-12-01"
    second = await _ok(
        h,
        "store.query",
        {
            "table": "requests",
            "order_by": [{"column": "count", "direction": "desc"}],
            "limit": 2,
            "page_token": page["next_page_token"],
        },
    )
    assert [r["count"] for r in second["rows"]] == [2, 1]
    # A page token is bound to its query.
    mismatch = await h.rpc(
        "store.query", {"table": "requests", "limit": 2, "page_token": page["next_page_token"]}
    )
    assert mismatch.json()["error"]["code"] == "invalid_params"
    filtered = await _ok(
        h,
        "store.query",
        {
            "table": "requests",
            "where": {"urgent": True, "count": {"gte": 2}, "title": {"contains": "Item"}},
        },
    )
    assert sorted(r["count"] for r in filtered["rows"]) == [2, 4]
    updated = await _ok(
        h,
        "store.update",
        {"table": "requests", "where": {"count": {"in": [0, 1]}}, "set": {"title": "done"}},
    )
    assert updated == {"count": 2}
    deleted = await _ok(h, "store.delete", {"table": "requests", "where": {"title": "done"}})
    assert deleted == {"count": 2}
    remaining = await _ok(h, "store.query", {"table": "requests"})
    assert len(remaining["rows"]) == 3


async def test_store_rejects_bad_input(store_harness: Harness) -> None:
    h = store_harness
    await h.login()
    cases: list[tuple[str, dict[str, Any]]] = [
        ("store.insert", {"table": "requests", "rows": [{"nope": 1}]}),
        ("store.insert", {"table": "requests", "rows": [{"count": "x"}]}),
        ("store.insert", {"table": "requests", "rows": [{"id": "x"}]}),
        ("store.query", {"table": "requests", "where": {"count": {"regex": "."}}}),
        ("store.query", {"table": "requests", "where": {"nope": 1}}),
        ("store.query", {"table": "requests", "order_by": [{"column": "x; DROP"}]}),
        ("store.update", {"table": "requests", "where": {}, "set": {"title": "x"}}),
    ]
    for method, params in cases:
        response = await h.rpc(method, params)
        assert response.json()["error"]["code"] == "invalid_params", (method, params)
    undeclared = await h.rpc("store.query", {"table": "other"})
    assert undeclared.json()["error"]["code"] == "undeclared"


async def test_store_tracks_observed_class_and_tenant_isolation(
    store_harness: Harness, pool: AsyncConnectionPool[Any]
) -> None:
    h = store_harness
    # Explicit clearance: only HR members may see confidential rows.
    h.control_plane.bundle["clearances"] = [{"groups": ["hr"], "max_class": "confidential"}]
    await h.login()
    await h.raise_label(DataClass.CONFIDENTIAL)
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "secret"}]})
    async with pool.connection() as conn:
        result = await conn.execute(
            "SELECT observed_class FROM gateway.app_tables WHERE app_id = %s", (APP_ID,)
        )
        row = await result.fetchone()
        assert row is not None and row[0] == "confidential"
        # Rows of another tenant in the same schema are never visible.
        await conn.execute(
            f'INSERT INTO "{schema_name(APP_ID)}".requests (_tenant, _created_by, _label, title) '
            "VALUES ('other', 'x', 'public', 'foreign')"
        )
    # Without clearance the row is withheld (and the reader's label stays low).
    await h.login(default_identity(sub="u-carol", groups=frozenset({"purchasing"})))
    hidden = await _ok(h, "store.query", {"table": "requests"})
    assert hidden["rows"] == []
    assert (await h.label("u-carol")).data_class is DataClass.PUBLIC
    # A cleared reader takes on the row's label (row label, not table class).
    await h.login(default_identity(sub="u-bob"))
    result = await _ok(h, "store.query", {"table": "requests"})
    assert [r["title"] for r in result["rows"]] == ["secret"]
    assert (await h.label("u-bob")).data_class is DataClass.CONFIDENTIAL
    # created_by is a pseudonym, never the subject.
    async with pool.connection() as conn:
        result_db = await conn.execute(f'SELECT _created_by FROM "{schema_name(APP_ID)}".requests')
        creators = {r[0] for r in await result_db.fetchall()}
    assert "u-alice" not in creators


async def test_store_schema_is_forward_only(
    store_harness: Harness, pool: AsyncConnectionPool[Any]
) -> None:
    h = store_harness
    await h.login()
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "a"}]})
    # Release r2 adds a column: allowed.
    manifest = manifest_dict()
    manifest["spec"]["store"]["tables"][0]["columns"].append({"name": "note", "type": "text"})
    h.control_plane.add_release(release_doc(manifest=manifest, release_id="r2"))
    response = await h.rpc(
        "store.insert", {"table": "requests", "rows": [{"note": "n"}]}, version="r2"
    )
    assert response.json()["ok"] is True
    # Release r3 changes a column type: refused.
    manifest3 = manifest_dict()
    manifest3["spec"]["store"]["tables"][0]["columns"][0] = {"name": "title", "type": "integer"}
    h.control_plane.add_release(release_doc(manifest=manifest3, release_id="r3"))
    response = await h.rpc("store.query", {"table": "requests"}, version="r3")
    assert response.json()["error"]["code"] == "conflict"


async def test_export_from_table(store_harness: Harness) -> None:
    h = store_harness
    await h.login()
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "=cmd|' /C calc'!A0"}]})
    result = await _ok(
        h, "export.create", {"format": "csv", "table": "requests", "columns": ["title"]}
    )
    download = await h.client.get(result["download_url"])
    text = download.content.decode("utf-8-sig")
    assert text.splitlines()[1] == "'=cmd|' /C calc'!A0"
    pdf = await _ok(h, "export.create", {"format": "pdf", "table": "requests"})
    body = await h.client.get(pdf["download_url"])
    assert body.content.startswith(b"%PDF")


async def test_export_writes_negative_numbers_as_numbers(store_harness: Harness) -> None:
    h = store_harness
    await h.login()
    rows = [
        {"title": "-5", "amount": -12345.6, "count": -3, "due": "2026-12-15", "urgent": True},
        {"title": "+1", "amount": 1234567.89, "count": 4, "due": None, "urgent": False},
    ]
    await _ok(h, "store.insert", {"table": "requests", "rows": rows})
    columns = ["title", "amount", "count", "due", "urgent"]
    plain = await _ok(
        h, "export.create", {"format": "csv", "table": "requests", "columns": columns}
    )
    text = (await h.client.get(plain["download_url"])).content.decode("utf-8-sig")
    lines = sorted(text.splitlines()[1:])
    # A typed number is written plain; a text that looks like one stays escaped.
    assert lines == ["'+1,1234567.89,4,,false", "'-5,-12345.6,-3,2026-12-15,true"]
    shown = await _ok(
        h,
        "export.create",
        {
            "format": "csv",
            "table": "requests",
            "columns": columns,
            "csv": {
                "delimiter": ";",
                "decimal": ",",
                "date_format": "dd.mm.yyyy",
                "headers": ["Titel", "Betrag", "Anzahl", "Fällig", "Dringend"],
                "types": {"due": "date"},
                "labels": {"urgent": {"true": "ja", "false": "nein"}},
            },
        },
    )
    content = (await h.client.get(shown["download_url"])).content
    assert content.startswith(b"\xef\xbb\xbf")
    lines = content.decode("utf-8-sig").splitlines()
    assert lines[0] == "Titel;Betrag;Anzahl;Fällig;Dringend"
    # The table declares amount and count as numbers, also when the layout leaves them out.
    assert sorted(lines[1:]) == ["'+1;1234567,89;4;;nein", "'-5;-12345,6;-3;15.12.2026;ja"]

    # Only the entries a table shows: by their ids.
    stored = await _ok(h, "store.query", {"table": "requests", "where": {"count": 4}})
    ids = [row["id"] for row in stored["rows"]]
    one = await _ok(
        h,
        "export.create",
        {"format": "csv", "table": "requests", "columns": ["title"], "where": {"id": {"in": ids}}},
    )
    text = (await h.client.get(one["download_url"])).content.decode("utf-8-sig")
    assert text.splitlines() == ["title", "'+1"]


async def test_retention_deletes_old_rows(
    store_harness: Harness, pool: AsyncConnectionPool[Any]
) -> None:
    h = store_harness
    await h.login()
    await _ok(
        h, "store.insert", {"table": "requests", "rows": [{"title": "old"}, {"title": "new"}]}
    )
    async with pool.connection() as conn:
        await conn.execute(
            f'UPDATE "{schema_name(APP_ID)}".requests '
            "SET _created_at = now() - interval '400 days' WHERE title = 'old'"
        )
    assert h.gateway.store is not None
    assert await h.gateway.store.enforce_retention() == 1


# ---------------------------------------------------------------------------
# SQL views
# ---------------------------------------------------------------------------


async def test_sql_view_is_read_only_bound_and_capped(database: str) -> None:
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute("CREATE TABLE orders (id int, region text)")
        conn.execute(
            "INSERT INTO orders SELECT g, CASE WHEN g % 2 = 0 THEN 'north' ELSE 'south' END "
            "FROM generate_series(1, 20) g"
        )

    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SecretResolver({"PAPAIA_STUDIO_SECRET_SALES_DSN": database}), http)
        source = DataSourceConfig(
            id="sales-db", kind="postgres", dsn_ref="env:PAPAIA_STUDIO_SECRET_SALES_DSN"
        )
        view = ViewConfig(
            name="orders",
            data_class="internal",
            source="sales-db",
            query="SELECT id, region FROM orders WHERE region = %(region)s ORDER BY id",
            params={"region": ViewParamSpec(type="string")},
            max_rows=3,
        )
        try:
            result = await executor.execute(
                view, source, {"region": "north'; DROP TABLE orders; --"}, k_min=None
            )
            assert result.rows == []
            result = await executor.execute(view, source, {"region": "north"}, k_min=None)
            assert [r["id"] for r in result.rows] == [2, 4, 6]
            assert result.truncated is True
            writer = ViewConfig(
                name="evil",
                data_class="internal",
                source="sales-db",
                query="DELETE FROM orders RETURNING id",
            )
            with pytest.raises(ViewError):
                await executor.execute(writer, source, {}, k_min=None)
            stats = ViewConfig(
                name="stats",
                data_class="employee",
                source="sales-db",
                query="SELECT region, count(*) AS n FROM orders GROUP BY region ORDER BY region",
                aggregating=True,
            )
            result = await executor.execute(stats, source, {}, k_min=11)
            assert result.rows == []  # both groups have 10 members, below k = 11
            result = await executor.execute(stats, source, {}, k_min=10)
            assert [r["region"] for r in result.rows] == ["north", "south"]
        finally:
            await executor.close()
    with psycopg.connect(database) as conn:
        row = conn.execute("SELECT count(*) FROM orders").fetchone()
    assert row is not None and row[0] == 20


# ---------------------------------------------------------------------------
# Subject requests: the control plane's role reaches app stores
# ---------------------------------------------------------------------------


async def test_erasure_role_can_read_and_delete_but_not_write(database: str) -> None:
    """Two distinct login roles, as in every shipped deployment (initdb scripts)."""
    suffix = uuid.uuid4().hex[:8]
    gw_role, cp_role, password = f"gw_{suffix}", f"cp_{suffix}", "pw-" + suffix
    db_name = database.rsplit("/", 1)[1]
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute(f"CREATE ROLE {gw_role} LOGIN PASSWORD '{password}'")
        conn.execute(f"CREATE ROLE {cp_role} LOGIN PASSWORD '{password}'")
        conn.execute(f'GRANT CONNECT, CREATE ON DATABASE "{db_name}" TO {gw_role}')
        conn.execute(f'GRANT CONNECT ON DATABASE "{db_name}" TO {cp_role}')
    server = database.split("@", 1)[1]
    gw_dsn = f"postgresql://{gw_role}:{password}@{server}"
    cp_dsn = f"postgresql://{cp_role}:{password}@{server}"
    gw_pool = await create_pool(gw_dsn, max_size=2)
    try:
        await migrate(gw_pool)
        store = AppStore(gw_pool, erasure_role=cp_role)
        cp = FakeControlPlane()
        cp.add_release(release_doc())
        h = build_harness(cp, store=store)
        await h.gateway.state.poll_once()
        await h.login()
        await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "alice"}]})
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()
        schema = schema_name(APP_ID)
        with psycopg.connect(cp_dsn, autocommit=True) as conn:
            exists = conn.execute(
                "SELECT to_regclass(%s) IS NOT NULL", (f'"{schema}"."requests"',)
            ).fetchone()
            assert exists == (True,)
            rows = conn.execute(f'SELECT id::text FROM "{schema}".requests').fetchall()
            assert len(rows) == 1
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"INSERT INTO \"{schema}\".requests (_tenant) VALUES ('x')")
            deleted = conn.execute(
                f'DELETE FROM "{schema}".requests WHERE id::text = %s', (rows[0][0],)
            )
            assert deleted.rowcount == 1
        # Start-up re-grant covers schemas created before the grant existed.
        assert await AppStore(gw_pool, erasure_role=cp_role).grant_erasure_access() == 1
        # An unknown role is skipped rather than failing the gateway start.
        assert await AppStore(gw_pool, erasure_role="no_such_role").grant_erasure_access() == 0
    finally:
        await gw_pool.close()
        with psycopg.connect(database, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name(APP_ID)}" CASCADE')
            conn.execute("DROP SCHEMA IF EXISTS gateway CASCADE")
            conn.execute(f'REVOKE ALL ON DATABASE "{db_name}" FROM {gw_role}, {cp_role}')
            conn.execute(f"DROP ROLE {cp_role}")
            conn.execute(f"DROP ROLE {gw_role}")


async def test_usage_counters_add_up_across_replicas(pool: AsyncConnectionPool[Any]) -> None:
    day = datetime(2026, 11, 10, 12, tzinfo=UTC)
    first = UsageTracker(pool, clock=lambda: day)
    second = UsageTracker(pool, clock=lambda: day)
    for _ in range(3):
        first.record(tenant=TENANT, app_id=APP_ID, pseudonym="p1")
    second.record(tenant=TENANT, app_id=APP_ID, pseudonym="p1")
    second.record(tenant=TENANT, app_id=APP_ID, pseudonym="p2")
    await first.flush()
    await second.flush()
    totals = await first.totals(day.date())
    assert [(e.calls, e.distinct_users) for e in totals] == [(5, 2)]
    await first.purge(day.date() + timedelta(days=1))
    assert await first.totals(day.date()) == []


# ---------------------------------------------------------------------------
# Information flow in the shared store (ADR-0020)
# ---------------------------------------------------------------------------


async def test_hr_rows_in_a_shared_store_stay_with_hr(store_harness: Harness) -> None:
    """Attack: an HR member's app writes HR data; a colleague's app reads the table."""
    h = store_harness
    await h.login()
    await h.raise_label(DataClass.INTERNAL, readers=("hr",))  # the frame saw HR data
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "salary list"}]})
    # Alice's later sign-ins keep the label (same person, same release), so
    # the unrestricted row comes from someone else.
    await h.login(default_identity(sub="u-paul", groups=frozenset({"purchasing"})))
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "plain"}]})

    # Bob is not in HR: he sees neither the row nor that it exists.
    await h.login(default_identity(sub="u-bob", groups=frozenset({"purchasing"})))
    seen = await _ok(h, "store.query", {"table": "requests"})
    assert [r["title"] for r in seen["rows"]] == ["plain"]
    assert "ifc_rows_withheld" in h.decisions()[-1].reason_codes
    # ... cannot change or delete it blindly ...
    changed = await _ok(
        h,
        "store.update",
        {"table": "requests", "where": {"title": "salary list"}, "set": {"title": "x"}},
    )
    assert changed == {"count": 0}
    deleted = await _ok(h, "store.delete", {"table": "requests", "where": {"title": "salary list"}})
    assert deleted == {"count": 0}
    # ... and cannot export it.
    export = await _ok(h, "export.create", {"format": "csv", "table": "requests"})
    text = (await h.client.get(export["download_url"])).content.decode("utf-8-sig")
    assert "salary" not in text
    assert (await h.label("u-bob")).readers == frozenset()

    # An HR colleague sees it and takes on its reader clause.
    await h.login(default_identity(sub="u-hanna", groups=frozenset({"hr"})))
    seen = await _ok(h, "store.query", {"table": "requests"})
    assert sorted(r["title"] for r in seen["rows"]) == ["plain", "salary list"]
    assert (await h.label("u-hanna")).readers == frozenset({frozenset({"hr"})})


async def test_updating_a_row_raises_its_label(store_harness: Harness) -> None:
    """Attack: write low, then update with high data to slip it past the label.

    Since ADR-0030 such an update is refused outright (no write-down): the row
    is readable below the frame label, so changing it would signal the
    frame's data to its readers. Updates of rows at the frame's level still
    work and keep their label.
    """
    h = store_harness
    h.control_plane.bundle["clearances"] = [{"groups": ["hr"], "max_class": "personal"}]
    h.reload_bundle()
    await h.login(default_identity(sub="u-alice", groups=frozenset({"hr"})))
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "harmless"}]})
    await h.raise_label(DataClass.PERSONAL)
    refused = await h.rpc(
        "store.update",
        {"table": "requests", "where": {"title": "harmless"}, "set": {"title": "Ms X is ill"}},
    )
    error = refused.json()["error"]
    assert error["code"] == "data_class"
    assert "ifc_store_write_down" in error["reason_codes"]
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "Ms X"}]})
    await _ok(
        h,
        "store.update",
        {"table": "requests", "where": {"title": "Ms X"}, "set": {"title": "Ms X is ill"}},
    )
    await h.login(default_identity(sub="u-bob", groups=frozenset({"purchasing"})))
    seen = await _ok(h, "store.query", {"table": "requests"})
    assert [r["title"] for r in seen["rows"]] == ["harmless"]
    # Reading the table as a cleared colleague carries the raised label.
    await h.login(default_identity(sub="u-hanna", groups=frozenset({"hr"})))
    seen = await _ok(h, "store.query", {"table": "requests"})
    assert sorted(r["title"] for r in seen["rows"]) == ["Ms X is ill", "harmless"]
    assert (await h.label("u-hanna")).data_class is DataClass.PERSONAL


async def test_reading_back_a_stored_row_cannot_launder_its_label(
    store_harness: Harness,
) -> None:
    """Attack: store personal data, then read it from a fresh frame to lower the label."""
    h = store_harness
    await h.login()
    await h.raise_label(DataClass.PERSONAL)
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "p"}]})
    frame = (await h.open_frame()).json()["frame"]
    response = await h.rpc("store.query", {"table": "requests"}, frame=frame)
    assert response.json()["ok"] is True
    record = h.decisions()[-1]
    assert record.label == "personal"


HANNA = default_identity(sub="u-hanna", groups=frozenset({"hr"}))
BOB = default_identity(sub="u-bob", groups=frozenset({"purchasing"}))


async def _seed_salary(h: Harness, secret: int) -> None:
    """Alice (HR) stores an HR value: ``personal[hr]``."""
    h.control_plane.bundle["clearances"] = [{"groups": ["hr"], "max_class": "personal"}]
    h.reload_bundle()
    await h.login(default_identity(sub="u-alice", groups=frozenset({"hr"})))
    await h.raise_label(DataClass.PERSONAL, readers=("hr",))
    await _ok(
        h, "store.insert", {"table": "requests", "rows": [{"title": "salary", "count": secret}]}
    )


async def _assert_tainted(h: Harness, sub: str = "u-hanna") -> None:
    label = await h.label(sub)
    assert label.data_class is DataClass.PERSONAL
    assert label.readers == frozenset({frozenset({"hr"})})


async def test_update_count_oracle_taints_the_frame(store_harness: Harness) -> None:
    """RT-1: binary search with ``store.update`` counts, then write the value down."""
    h = store_harness
    await _seed_salary(h, 5321)
    await h.login(HANNA)
    assert (await h.label("u-hanna")).data_class is DataClass.PUBLIC
    result = await _ok(
        h,
        "store.update",
        {
            "table": "requests",
            "where": {"title": "salary", "count": {"gte": 5000}},
            "set": {"urgent": False},
        },
    )
    assert result == {"count": 1}
    # The count is HR information: the frame now carries the HR label ...
    await _assert_tainted(h)
    # ... so the "laundered" row is HR-labelled and Bob never sees it.
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "leak 5321"}]})
    await h.login(BOB)
    seen = await _ok(h, "store.query", {"table": "requests"})
    assert seen["rows"] == []


async def test_update_and_delete_counts_of_zero_also_taint(store_harness: Harness) -> None:
    """RT-1: a count of zero says as much about the HR row as a count of one."""
    h = store_harness
    await _seed_salary(h, 7)
    await h.login(HANNA)
    deleted = await _ok(
        h, "store.delete", {"table": "requests", "where": {"title": "salary", "count": {"gt": 100}}}
    )
    assert deleted == {"count": 0}
    await _assert_tainted(h)


async def test_no_write_down_on_update_or_delete(store_harness: Harness) -> None:
    """RT-1: deleting or changing a public row depending on HR data signals it to Bob."""
    h = store_harness
    await _seed_salary(h, 7)
    await h.login(BOB)
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "flag"}]})
    await h.login(HANNA)
    for method, params in (
        ("store.delete", {"table": "requests", "where": {"title": "flag"}}),
        ("store.update", {"table": "requests", "where": {"title": "flag"}, "set": {"count": 1}}),
    ):
        error = (await h.rpc(method, params)).json()["error"]
        assert "ifc_store_write_down" in error["reason_codes"], method
    await _assert_tainted(h)
    assert any("ifc_store_write_down" in e["reasons"] for e in h.sink.events("ifc_denied"))
    await h.login(BOB)
    seen = await _ok(h, "store.query", {"table": "requests"})
    assert [(r["title"], r["count"]) for r in seen["rows"]] == [("flag", None)]


async def test_empty_query_result_taints_the_frame(store_harness: Harness) -> None:
    """RT-2: an empty page answers a question about the HR row."""
    h = store_harness
    await _seed_salary(h, 7)
    await h.login(HANNA)
    result = await _ok(
        h, "store.query", {"table": "requests", "where": {"title": "salary", "count": {"gt": 100}}}
    )
    assert result["rows"] == []
    await _assert_tainted(h)
    # A reader who cannot see the HR row learns nothing and stays clean.
    await h.login(BOB)
    await _ok(h, "store.query", {"table": "requests", "where": {"count": {"gt": 100}}})
    assert (await h.label("u-bob")).data_class is DataClass.PUBLIC


async def test_export_size_taints_the_frame(store_harness: Harness) -> None:
    """RT-3: the size of a filtered export depends on the HR row."""
    h = store_harness
    await _seed_salary(h, 7)
    await h.login(HANNA)
    await _ok(
        h,
        "export.create",
        {"format": "csv", "table": "requests", "where": {"count": {"gt": 100}}},
    )
    await _assert_tainted(h)


# ---------------------------------------------------------------------------
# Frames, decision log, volume and OAuth tables (ADR-0020, ADR-0021)
# ---------------------------------------------------------------------------


async def test_frame_store_raises_atomically_and_never_lowers(
    pool: AsyncConnectionPool[Any],
) -> None:

    store = PostgresFrameStore(pool)
    now = datetime.now(UTC)
    key = implicit_frame_key("t", "p", "app", uuid.uuid4().hex)
    implicit = Frame(key, "t", None, "app", "r1", BOTTOM, False, now + timedelta(hours=1))
    hr = Label.of_source(DataClass.EMPLOYEE, ["hr"])
    assert await store.raise_label(implicit, hr, implicit.expires_at) == hr
    assert await store.raise_label(implicit, Label(DataClass.INTERNAL), implicit.expires_at) == hr
    loaded = await store.get(key)
    assert loaded is not None and loaded.label == hr and not loaded.explicit
    session = token_digest(uuid.uuid4().hex)
    explicit = Frame(
        token_digest("f" + uuid.uuid4().hex), "t", session, "app", "r1", BOTTOM, True, now
    )
    await store.create(explicit)
    assert (await store.get(explicit.key)) is not None
    # A frame opened for a Flow task keeps its task (S-18).
    bound = replace(explicit, key=token_digest("t" + uuid.uuid4().hex), task_id="7")
    await store.create(bound)
    stored = await store.get(bound.key)
    assert stored is not None and stored.task_id == "7"
    assert (await store.get(explicit.key)).task_id is None  # type: ignore[union-attr]
    await store.delete_session(session)
    assert await store.get(explicit.key) is None
    assert await store.purge(now + timedelta(hours=2)) >= 1


async def test_decision_log_round_trip_and_paging(pool: AsyncConnectionPool[Any]) -> None:

    log = PostgresDecisionLog(pool, retention_days=1)
    tenant = "t-" + uuid.uuid4().hex[:8]
    base = datetime.now(UTC)
    for i in range(3):
        await log.append(
            DecisionRecord(
                id=uuid.uuid4().hex,
                at=base + timedelta(seconds=i),
                tenant=tenant,
                user="p1",
                app_id="app",
                release_id="r1",
                method="llm.chat",
                scope="llm:default:data",
                decision="deny" if i == 2 else "allow",
                reason_codes=("class_policy", "ifc_llm_label") if i == 2 else ("ok",),
                label="personal[hr]",
                details={"rows": i},
            )
        )
    page, token = await log.query(DecisionQuery(tenant=tenant, limit=2), None)
    assert [r.decision for r in page] == ["deny", "allow"]
    assert page[0].reason_codes == ("class_policy", "ifc_llm_label")
    assert page[0].details == {"rows": 2}
    rest, last = await log.query(DecisionQuery(tenant=tenant, limit=2), token)
    assert len(rest) == 1 and last is None
    reason, _ = await log.query(DecisionQuery(tenant=tenant, reason="ifc_llm_label"), None)
    assert len(reason) == 1
    one, _ = await log.query(DecisionQuery(tenant=tenant, decision_id=page[1].id), None)
    assert [r.id for r in one] == [page[1].id]
    assert await log.purge(base + timedelta(days=2)) >= 3


async def test_volume_store_counts_across_replicas_and_freezes(
    pool: AsyncConnectionPool[Any],
) -> None:

    store = PostgresVolumeStore(pool)
    tenant = "t-" + uuid.uuid4().hex[:8]
    today = datetime.now(UTC).date()
    assert await store.add(tenant, "app", "u", today, 5) == 5
    assert await store.add(tenant, "app", "u", today, 7) == 12
    await store.add(tenant, "app", "u", today - timedelta(days=1), 3)
    assert 3 in await store.history(tenant, "app", "u", today)
    freeze = AppFreeze(tenant, "app", "volume_anomaly", datetime.now(UTC), 12, 3.0)
    assert await store.freeze(freeze)
    assert not await store.freeze(freeze)  # already frozen
    assert (await store.frozen(tenant, "app")) is not None
    assert [f.app_id for f in await store.freezes(tenant)] == ["app"]
    assert await store.lift(tenant, "app")
    assert await store.frozen(tenant, "app") is None
    await store.purge(today + timedelta(days=60))
    assert await store.total(tenant, "app", "u", today) == 0


async def test_oauth_store_round_trip(pool: AsyncConnectionPool[Any]) -> None:
    store = PostgresOAuthStore(pool)
    now = datetime.now(UTC)
    identity = default_identity(sub="u-" + uuid.uuid4().hex[:8])
    request = DeviceRequest(
        device_hash=token_digest(uuid.uuid4().hex),
        user_code="".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(8)),
        client_id="papaia-studio-cli",
        audience="papaia-studio-api",
        scope="",
        status="pending",
        created_at=now,
        expires_at=now + timedelta(minutes=10),
        interval=5,
    )
    await store.put_device(request)
    loaded = await store.device_by_user_code(request.user_code)
    assert loaded is not None and loaded.status == "pending"
    await store.put_device(replace(request, status="approved", identity=identity, approved_at=now))
    approved = await store.device_by_hash(request.device_hash)
    assert approved is not None and approved.identity is not None
    assert approved.identity.sub == identity.sub
    grant = Grant(
        id=uuid.uuid4().hex,
        tenant=identity.tenant,
        sub=identity.sub,
        client_id="papaia-studio-cli",
        channel=Channel.CLI,
        ceiling=DataClass.INTERNAL,
        identity=identity,
        created_at=now,
        expires_at=now + timedelta(hours=12),
    )
    await store.put_grant(grant)
    digest = token_digest(uuid.uuid4().hex)
    await store.put_token(
        TokenRecord(
            digest,
            grant.id,
            "refresh",
            "papaia-studio-api",
            "papaia-studio-cli",
            now,
            now + timedelta(hours=1),
        )
    )
    assert await store.use_token(digest, now)
    assert not await store.use_token(digest, now)  # rotation: second use fails
    await store.put_grant(replace(grant, revoked_at=now))
    stored = await store.grant(grant.id)
    assert stored is not None and stored.revoked_at is not None
    assert [g.id for g in await store.grants_of(identity.tenant, identity.sub)] == [grant.id]
    assert await store.purge(now + timedelta(days=1)) >= 2


async def test_device_code_transitions_are_atomic(pool: AsyncConnectionPool[Any]) -> None:
    """SR-08: two polls racing for one approval mint exactly one grant."""
    import asyncio  # noqa: PLC0415 - only this test races

    store = PostgresOAuthStore(pool)
    now = datetime.now(UTC)
    identity = default_identity(sub="u-" + uuid.uuid4().hex[:8])
    request = DeviceRequest(
        device_hash=token_digest(uuid.uuid4().hex),
        user_code="".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(8)),
        client_id="papaia-studio-cli",
        audience="papaia-studio-api",
        scope="",
        status="pending",
        created_at=now,
        expires_at=now + timedelta(minutes=10),
        interval=5,
    )
    await store.put_device(request)
    decisions = await asyncio.gather(
        store.transition_device(
            replace(request, status="approved", identity=identity, approved_at=now),
            expected="pending",
        ),
        store.transition_device(replace(request, status="denied"), expected="pending"),
    )
    assert sorted(decisions) == [False, True], "approve and deny cannot both win"
    stored = await store.device_by_hash(request.device_hash)
    assert stored is not None
    if stored.status == "denied":
        await store.put_device(replace(request, status="approved", identity=identity))
    consumed = replace(request, status="consumed", identity=None)
    results = await asyncio.gather(
        *(store.transition_device(consumed, expected="approved") for _ in range(8))
    )
    assert results.count(True) == 1
    # A late poll never turns a decision back into "pending".
    assert not await store.transition_device(replace(request, last_poll=now), expected="pending")
    final = await store.device_by_hash(request.device_hash)
    assert final is not None and final.status == "consumed"


CAROL = default_identity(sub="u-carol", groups=frozenset({"purchasing"}))


async def test_a_row_above_the_writers_clearance_is_refused_not_hidden(
    store_harness: Harness, pool: AsyncConnectionPool[Any]
) -> None:
    """A frame raised above the person's clearance (a model, a voice route, a photo)
    must not store a row that the person then never sees again (ADR-0104)."""
    h = store_harness
    h.control_plane.bundle["clearances"] = [{"groups": ["hr"], "max_class": "personal"}]
    h.reload_bundle()
    await h.login(CAROL)
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "plain"}]})
    await h.raise_label(DataClass.PERSONAL, sub="u-carol")
    refused = (
        await h.rpc("store.insert", {"table": "requests", "rows": [{"title": "Ms X is ill"}]})
    ).json()
    assert refused["ok"] is False
    error = refused["error"]
    assert error["code"] == "data_class"
    assert error["reason_codes"] == ["ifc_store_above_clearance"]
    assert error["message_key"] == "gateway.ifc_store_above_clearance"
    # The answer names no class: the label is neither leaked nor lowered.
    assert "personal" not in json.dumps(error)
    # An update would raise the row's label above the writer as well.
    refused = (
        await h.rpc(
            "store.update",
            {"table": "requests", "where": {"title": "plain"}, "set": {"title": "changed"}},
        )
    ).json()
    assert refused["error"]["reason_codes"] == ["ifc_store_above_clearance"]
    # Nothing was stored or changed, for nobody.
    async with pool.connection() as conn:
        result = await conn.execute(
            f'SELECT title, _label FROM "{schema_name(APP_ID)}".requests'  # noqa: S608 - test
        )
        assert await result.fetchall() == [("plain", "public")]
    # A person whose clearance covers the frame stores and reads the row back.
    await h.login(HANNA)
    await h.raise_label(DataClass.PERSONAL, sub="u-hanna")
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "Ms X is ill"}]})
    seen = await _ok(h, "store.query", {"table": "requests"})
    assert sorted(r["title"] for r in seen["rows"]) == ["Ms X is ill", "plain"]


async def test_without_clearance_levels_the_derived_clearance_decides(
    store_harness: Harness,
) -> None:
    """No clearance levels: the catalog's sources give Carol ``employee``, so a row the
    frame raised to ``confidential`` is refused instead of stored and withheld."""
    h = store_harness
    await h.login(CAROL)
    await h.raise_label(DataClass.CONFIDENTIAL, sub="u-carol")
    refused = (
        await h.rpc("store.insert", {"table": "requests", "rows": [{"title": "note"}]})
    ).json()
    assert refused["error"]["reason_codes"] == ["ifc_store_above_clearance"]
    assert (await _ok(h, "store.query", {"table": "requests"}))["rows"] == []


async def test_app_text_in_a_table_export_takes_the_frame_label(store_harness: Harness) -> None:
    """Stored rows keep their label; text the app writes into the file carries the frame's."""
    h = store_harness
    await h.login()
    await _ok(h, "store.insert", {"table": "requests", "rows": [{"title": "plain"}]})
    await h.raise_label(DataClass.CONFIDENTIAL)  # the frame saw confidential data
    # The rows alone: decided on their own label, as before.
    await _ok(h, "export.create", {"format": "csv", "table": "requests", "columns": ["title"]})
    for extra in (
        {"meta": {"description": "anything the frame has seen"}},
        {"meta": {"fields": {"k": "v"}}},
        {"csv": {"headers": ["anything the frame has seen"]}},
        {"csv": {"labels": {"title": {"plain": "anything the frame has seen"}}}},
        {"filename": "anything-the-frame-has-seen"},
    ):
        params = {"format": "csv", "table": "requests", "columns": ["title"], **extra}
        response = (await h.rpc("export.create", params)).json()
        assert response.get("error", {}).get("code") == "data_class", (extra, response)
        assert "ifc_export_label" in response["error"]["reason_codes"]
