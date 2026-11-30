"""PostgreSQL parts of release 0.2: migration 4 stores, offline inserts, attachment
columns and row-level security with the person's context (M6, C2, S6, S5)."""

from __future__ import annotations

import asyncio
import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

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
    default_identity,
    manifest_dict,
    release_doc,
    team_grant,
)
from psycopg_pool import AsyncConnectionPool
from test_attachments import jpeg
from test_postgres import database, pool  # noqa: F401 - shared fixtures

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.attachments import AttachmentRecord, PostgresAttachmentStore
from papaia_studio_gateway.controlplane import DataSourceConfig, ViewConfig
from papaia_studio_gateway.crypto import SealedBox, token_digest
from papaia_studio_gateway.ifc import Label
from papaia_studio_gateway.mail import PostgresEgressCounters
from papaia_studio_gateway.oauth import Channel, Grant, PostgresOAuthStore
from papaia_studio_gateway.offline import PostgresOfflineReceipts
from papaia_studio_gateway.oidc import TokenResponse
from papaia_studio_gateway.revocation import PostgresRevocationStore
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sessions import KioskInfo, PostgresSessionStore, Session, seal_tokens
from papaia_studio_gateway.sql import UserContext
from papaia_studio_gateway.store import AppStore
from papaia_studio_gateway.views import ViewExecutor, ViewPerson, ViewRlsBypassError
from papaia_studio_gateway.web import CSRF_HEADER

pytestmark = pytest.mark.postgres

# Test-only SQL with fixed identifiers.
# ruff: noqa: S608

NOW = datetime.now(UTC).replace(microsecond=0)


def _session(sub: str, *, sid: str | None = None, kiosk: KioskInfo | None = None) -> Session:
    box = SealedBox(bytes(32))
    return Session(
        id_hash=token_digest(secrets.token_hex(8)),
        identity=default_identity(sub=sub),
        sealed_tokens=seal_tokens(box, TokenResponse("at", "it", "rt", None)),
        csrf_hash=token_digest("c"),
        created_at=NOW,
        last_seen=NOW,
        expires_at=NOW + timedelta(hours=1),
        idp_sid=sid,
        kind="kiosk" if kiosk else "personal",
        kiosk=kiosk,
    )


async def test_sessions_by_sid_subject_and_device(pool: AsyncConnectionPool[Any]) -> None:  # noqa: F811
    store = PostgresSessionStore(pool)
    device = str(uuid.uuid4())
    kiosk = KioskInfo(device, "Terminal", 90, 60, True, frozenset({"app-1"}))
    a1, a2 = _session("u-a", sid="s1"), _session("u-a", sid="s2")
    terminal = _session("u-b", kiosk=kiosk)
    other = _session("u-c")
    for s in (a1, a2, terminal, other):
        await store.create(s)
    loaded = await store.get(terminal.id_hash)
    assert loaded is not None and loaded.kiosk == kiosk and loaded.is_kiosk
    assert (await store.get(a1.id_hash)).idp_sid == "s1"  # type: ignore[union-attr]
    # A refreshed identity keeps the kiosk binding.
    await store.update_identity(terminal.id_hash, default_identity(sub="u-b"), b"x")
    loaded = await store.get(terminal.id_hash)
    assert loaded is not None and loaded.kiosk == kiosk
    assert await store.delete_by_sid(TENANT, "s1") == [a1.id_hash]
    assert await store.delete_by_device(TENANT, device) == [terminal.id_hash]
    assert await store.delete_subject(TENANT, "u-a") == [a2.id_hash]
    assert await store.get(other.id_hash) is not None


async def test_revocation_store(pool: AsyncConnectionPool[Any]) -> None:  # noqa: F811
    store = PostgresRevocationStore(pool)
    assert await store.last_seq() is None
    await store.set_last_seq(5)
    await store.set_last_seq(7)
    assert await store.last_seq() == 7
    assert await store.remember_jti("j1", NOW + timedelta(minutes=10))
    assert not await store.remember_jti("j1", NOW + timedelta(minutes=10))
    assert await store.purge(NOW + timedelta(minutes=11)) == 1
    assert await store.remember_jti("j1", NOW + timedelta(minutes=30))


async def test_attachment_store(pool: AsyncConnectionPool[Any]) -> None:  # noqa: F811
    store = PostgresAttachmentStore(pool)
    ident = str(uuid.uuid4())
    record = AttachmentRecord(
        id=ident,
        tenant=TENANT,
        app_id="app-1",
        release_id="r1",
        owner_sub="u-a",
        mime="image/jpeg",
        size_bytes=3,
        width=1,
        height=1,
        label=Label.of_source(DataClass.EMPLOYEE, ("hr",)),
        data=b"abc",
        created_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )
    await store.put(record)
    loaded = await store.get(TENANT, ident)
    assert loaded == record
    assert await store.get("other", ident) is None
    assert await store.get(TENANT, "not-a-uuid") is None
    assert await store.labels(TENANT, "app-1", [ident, "junk"]) == {ident: record.label}
    assert await store.labels(TENANT, "app-2", [ident]) == {}
    assert await store.purge(NOW) == 0
    assert await store.delete_owner(TENANT, "u-a") == 1
    await store.put(record)
    assert await store.purge(NOW + timedelta(days=2)) == 1


async def test_offline_receipts_and_counters(pool: AsyncConnectionPool[Any]) -> None:  # noqa: F811
    receipts = PostgresOfflineReceipts(pool)
    entry = uuid.uuid4()
    async with pool.connection() as conn:
        for app, at in (("app-1", NOW), ("app-2", NOW), ("app-3", NOW + timedelta(days=5))):
            await conn.execute(
                "INSERT INTO gateway.offline_receipts (tenant_id, app_id, entry_id, received_at)"
                " VALUES (%s, %s, %s, %s)",
                (TENANT, app, entry, at),
            )
    # Retention: kept for seven days, longer than the shell's 72-hour queue.
    assert await receipts.purge(NOW + timedelta(days=6)) == 0
    assert await receipts.purge(NOW + timedelta(days=8)) == 2

    counters = PostgresEgressCounters(pool)
    hour = NOW.replace(minute=0, second=0)
    taken = [await counters.take(TENANT, "team", hour, 2) for _ in range(3)]
    assert taken == [True, True, False]
    assert await counters.take(TENANT, "team", hour + timedelta(hours=1), 2)


async def test_grant_refresh_marks_and_revocation(pool: AsyncConnectionPool[Any]) -> None:  # noqa: F811
    store = PostgresOAuthStore(pool)
    grant = Grant(
        id="g1",
        tenant=TENANT,
        sub="u-a",
        client_id="cli",
        channel=Channel.CLI,
        ceiling=DataClass.INTERNAL,
        identity=default_identity(sub="u-a"),
        created_at=NOW,
        expires_at=NOW + timedelta(hours=8),
        identity_refreshed_at=NOW,
    )
    await store.put_grant(grant)
    assert await store.mark_grants_for_refresh(TENANT, "u-a") == 1
    loaded = await store.grant("g1")
    assert loaded is not None and loaded.identity_refreshed_at is None
    assert await store.revoke_grants_of(TENANT, "u-a", NOW) == 1
    # An upsert of an older copy never undoes the revocation.
    await store.put_grant(grant)
    loaded = await store.grant("g1")
    assert loaded is not None and loaded.revoked_at is not None


# ------------------------------------------------------- offline and photos


def _capture_manifest() -> dict[str, Any]:
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "media", "capture": ["photo"], "class": "internal"}
    )
    manifest["spec"]["store"]["tables"].append(
        {
            "name": "defects",
            "class": "internal",
            "columns": [
                {"name": "note", "type": "text"},
                {"name": "photo", "type": "attachment"},
            ],
            "grants": [team_grant("purchasing")],
        }
    )
    manifest["spec"]["offline"] = {"tables": ["defects"]}
    for permission in manifest["spec"]["permissions"]:
        if permission["kind"] == "store":
            permission["tables"] = ["requests", "defects"]
    return manifest


@pytest.fixture
async def capture(pool: AsyncConnectionPool[Any]) -> AsyncIterator[Harness]:  # noqa: F811
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=_capture_manifest()))
    h = build_harness(cp, store=AppStore(pool))
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _offline_insert(entry: str, queued_at: datetime) -> dict[str, Any]:
    return {
        "table": "defects",
        "rows": [{"note": "offline"}],
        "offline": {"entry_id": entry, "queued_at": queued_at.isoformat()},
    }


async def test_offline_inserts_are_idempotent(capture: Harness) -> None:
    entry = str(uuid.uuid4())
    queued = datetime.now(UTC) - timedelta(hours=1)
    first = (await capture.rpc("store.insert", _offline_insert(entry, queued))).json()
    second = (await capture.rpc("store.insert", _offline_insert(entry, queued))).json()
    assert first["ok"] is True and len(first["result"]["ids"]) == 1, first
    # The resend gets the first delivery's ids, and no second row exists.
    assert second == {"ok": True, "result": {"ids": first["result"]["ids"], "duplicate": True}}
    rows = (await capture.rpc("store.query", {"table": "defects"})).json()["result"]["rows"]
    assert len(rows) == 1


async def test_an_answer_lost_online_is_not_inserted_twice_by_the_replay(
    capture: Harness,
) -> None:
    # C2: the shell sends the queue entry id with the first (online) attempt;
    # the connection drops after the store, the shell queues the entry and
    # replays it in a fresh frame. The replay finds the receipt.
    entry = str(uuid.uuid4())
    online = (
        await capture.rpc(
            "store.insert",
            {"table": "defects", "rows": [{"note": "offline"}], "idempotency_key": entry},
        )
    ).json()
    assert online["ok"] is True and "duplicate" not in online["result"], online
    replay = (await capture.rpc("store.insert", _offline_insert(entry, datetime.now(UTC)))).json()
    assert replay == {"ok": True, "result": {"ids": online["result"]["ids"], "duplicate": True}}
    rows = (await capture.rpc("store.query", {"table": "defects"})).json()["result"]["rows"]
    assert len(rows) == 1


async def test_concurrent_deliveries_of_one_entry_store_one_row(capture: Harness) -> None:
    entry = str(uuid.uuid4())
    body = {"table": "defects", "rows": [{"note": "offline"}], "idempotency_key": entry}
    answers = [
        r.json()
        for r in await asyncio.gather(*(capture.rpc("store.insert", body) for _ in range(5)))
    ]
    assert all(a["ok"] for a in answers), answers
    assert len({tuple(a["result"]["ids"]) for a in answers}) == 1
    assert sum(1 for a in answers if a["result"].get("duplicate")) == 4
    rows = (await capture.rpc("store.query", {"table": "defects"})).json()["result"]["rows"]
    assert len(rows) == 1


async def test_an_idempotency_key_belongs_to_one_batch_and_one_app(capture: Harness) -> None:
    entry = str(uuid.uuid4())
    body = {"table": "defects", "rows": [{"note": "a"}], "idempotency_key": entry}
    assert (await capture.rpc("store.insert", body)).json()["ok"] is True
    other = {"table": "defects", "rows": [{"note": "b"}], "idempotency_key": entry}
    refused = (await capture.rpc("store.insert", other)).json()
    assert refused["ok"] is False and refused["error"]["code"] == "invalid_params", refused
    mismatch = _offline_insert(str(uuid.uuid4()), datetime.now(UTC))
    mismatch["idempotency_key"] = entry
    refused = (await capture.rpc("store.insert", mismatch)).json()
    assert refused["ok"] is False and refused["error"]["code"] == "invalid_params", refused
    rows = (await capture.rpc("store.query", {"table": "defects"})).json()["result"]["rows"]
    assert [r["note"] for r in rows] == ["a"]
    # A failed insert leaves no receipt: the same key works once the rows are valid.
    retry = str(uuid.uuid4())
    bad = {"table": "defects", "rows": [{"nope": 1}], "idempotency_key": retry}
    assert (await capture.rpc("store.insert", bad)).json()["ok"] is False
    good = {"table": "defects", "rows": [{"note": "c"}], "idempotency_key": retry}
    assert (await capture.rpc("store.insert", good)).json()["ok"] is True


async def test_stale_offline_entries_are_refused(capture: Harness) -> None:
    old = datetime.now(UTC) - timedelta(hours=73)
    response = (await capture.rpc("store.insert", _offline_insert(str(uuid.uuid4()), old))).json()
    assert response["ok"] is False
    assert "offline_entry_expired" in response["error"]["reason_codes"]
    naive = (
        await capture.rpc(
            "store.insert",
            {
                "table": "defects",
                "rows": [{"note": "x"}],
                "offline": {"entry_id": str(uuid.uuid4()), "queued_at": "2026-11-15T10:00:00"},
            },
        )
    ).json()
    assert naive["ok"] is False


async def test_tables_outside_spec_offline_refuse_offline_inserts(capture: Harness) -> None:
    response = (
        await capture.rpc(
            "store.insert",
            {
                "table": "requests",
                "rows": [{"title": "x"}],
                "offline": {
                    "entry_id": str(uuid.uuid4()),
                    "queued_at": datetime.now(UTC).isoformat(),
                },
            },
        )
    ).json()
    assert response["ok"] is False
    assert "offline_not_allowed" in response["error"]["reason_codes"]


async def test_an_offline_entry_keeps_the_label_of_the_frame_that_queued_it(
    capture: Harness,
) -> None:
    # The flush runs in a fresh frame that has read nothing; the shell sends
    # the bound of the queuing frame, and the row must not be labelled lower.
    body = _offline_insert(str(uuid.uuid4()), datetime.now(UTC))
    body["offline"]["label"] = "internal"
    inserted = (await capture.rpc("store.insert", body)).json()
    assert inserted["ok"] is True, inserted
    assert (await capture.label()).data_class is DataClass.PUBLIC
    rows = (await capture.rpc("store.query", {"table": "defects"})).json()["result"]["rows"]
    assert len(rows) == 1
    assert (await capture.label()).data_class is DataClass.INTERNAL


async def test_an_offline_entry_above_the_offline_ceiling_is_refused(capture: Harness) -> None:
    for label in ("confidential", "no-such-class"):
        body = _offline_insert(str(uuid.uuid4()), datetime.now(UTC))
        body["offline"]["label"] = label
        response = (await capture.rpc("store.insert", body)).json()
        assert response["ok"] is False
        assert "offline_not_allowed" in response["error"]["reason_codes"]
    rows = (await capture.rpc("store.query", {"table": "defects"})).json()["result"]["rows"]
    assert rows == []


async def test_attachment_columns_take_only_the_apps_photos(capture: Harness) -> None:
    upload = await capture.client.post(
        "/gw/v1/attachments",
        content=jpeg(),
        headers={
            CSRF_HEADER: capture.csrf,
            "Origin": PUBLIC_URL,
            "Content-Type": "image/jpeg",
            "X-Papaia-Studio-App": SLUG,
            "X-Papaia-Studio-Version": RELEASE_ID,
        },
    )
    photo = upload.json()["id"]
    ok = (
        await capture.rpc(
            "store.insert", {"table": "defects", "rows": [{"note": "a", "photo": photo}]}
        )
    ).json()
    assert ok["ok"] is True, ok
    foreign = (
        await capture.rpc(
            "store.insert",
            {"table": "defects", "rows": [{"note": "b", "photo": str(uuid.uuid4())}]},
        )
    ).json()
    assert foreign["ok"] is False
    assert "attachment_unknown" in foreign["error"]["reason_codes"]
    rows = (await capture.rpc("store.query", {"table": "defects"})).json()["result"]["rows"]
    assert rows[0]["photo"] == photo


# ------------------------------------------------------- RLS user context


async def test_user_context_reaches_row_level_security(database: str) -> None:  # noqa: F811
    reader = f"reader_{uuid.uuid4().hex[:8]}"
    password = secrets.token_hex(12)
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute("CREATE TABLE absences (owner text, days int, team text)")
        conn.execute(
            "INSERT INTO absences VALUES ('anna', 3, 'north'), ('ben', 5, 'south'), "
            "('carl', 1, 'north')"
        )
        conn.execute("ALTER TABLE absences ENABLE ROW LEVEL SECURITY")
        conn.execute(
            "CREATE POLICY own_or_team ON absences USING ("
            "owner = current_setting('papaia_studio.user', true) OR "
            "current_setting('papaia_studio.groups', true)::jsonb ? ('lead-' || team))"
        )
        conn.execute(f"CREATE ROLE {reader} LOGIN PASSWORD '{password}'")
        conn.execute(f"GRANT SELECT ON absences TO {reader}")
    host_part = database.split("@", 1)[1]
    reader_dsn = f"postgresql://{reader}:{password}@{host_part}"
    secrets_ = SecretResolver(
        {"PAPAIA_STUDIO_SECRET_HR": reader_dsn, "PAPAIA_STUDIO_SECRET_ADMIN": database}
    )
    source = DataSourceConfig(
        id="hr-db",
        kind="postgres",
        dsn_ref="env:PAPAIA_STUDIO_SECRET_HR",
        identity="user_context",
    )
    view = ViewConfig(
        name="absences",
        data_class="employee",
        source="hr-db",
        query="SELECT owner, days FROM absences ORDER BY owner",
    )
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(secrets_, http)
        try:
            anna = await executor.execute(
                view, source, {}, k_min=None, person=ViewPerson(UserContext("anna", ()))
            )
            lead = await executor.execute(
                view,
                source,
                {},
                k_min=None,
                person=ViewPerson(UserContext("ben", ("lead-north",))),
            )
            # The context is transaction-local: the next query on the pooled
            # connection does not inherit Ben's lead group.
            nobody = await executor.execute(
                view, source, {}, k_min=None, person=ViewPerson(UserContext("zoe", None))
            )
            admin_source = source.model_copy(update={"dsn_ref": "env:PAPAIA_STUDIO_SECRET_ADMIN"})
            with pytest.raises(ViewRlsBypassError):
                await executor.execute(
                    view, admin_source, {}, k_min=None, person=ViewPerson(UserContext("anna"))
                )
        finally:
            await executor.close()
    assert [r["owner"] for r in anna.rows] == ["anna"]
    assert [r["owner"] for r in lead.rows] == ["anna", "ben", "carl"]
    assert nobody.rows == []


async def test_a_view_that_rewrites_the_person_context_is_refused(database: str) -> None:  # noqa: F811
    """RT-06: even past the guard, rows read under another person's context never leave.

    The statement below is what the guard refuses since the third review
    round; the driver is called directly to show the second line: it re-reads
    ``papaia_studio.user`` after the query and refuses the result.
    """
    from papaia_studio_gateway.sql import CompiledQuery, SqlDriverError  # noqa: PLC0415
    from papaia_studio_gateway.sql.postgres import PostgresDriver  # noqa: PLC0415

    reader = f"reader_{uuid.uuid4().hex[:8]}"
    password = secrets.token_hex(12)
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute("CREATE TABLE salaries (owner text, amount int)")
        conn.execute("INSERT INTO salaries VALUES ('alice', 10), ('ceo', 999)")
        conn.execute("ALTER TABLE salaries ENABLE ROW LEVEL SECURITY")
        conn.execute(
            "CREATE POLICY own ON salaries USING "
            "(owner = current_setting('papaia_studio.user', true))"
        )
        conn.execute(f"CREATE ROLE {reader} LOGIN PASSWORD '{password}'")
        conn.execute(f"GRANT SELECT ON salaries TO {reader}")
    host_part = database.split("@", 1)[1]
    secrets_ = SecretResolver(
        {"PAPAIA_STUDIO_SECRET_HR": f"postgresql://{reader}:{password}@{host_part}"}
    )
    source = DataSourceConfig(
        id="hr-db", kind="postgres", dsn_ref="env:PAPAIA_STUDIO_SECRET_HR", identity="user_context"
    )
    driver = PostgresDriver()
    await driver.open(source, secrets_)
    try:
        honest = await driver.fetch(
            CompiledQuery("SELECT owner, amount FROM salaries", {}),
            timeout_ms=5000,
            max_rows=10,
            user_context=UserContext("alice", ()),
        )
        assert honest.rows == (("alice", 10),)
        tampered = CompiledQuery(
            "WITH c AS MATERIALIZED (SELECT set_config('papaia_studio.user', 'ceo', true) v) "
            "SELECT s.owner, s.amount FROM c, salaries s",
            {},
        )
        with pytest.raises(SqlDriverError, match="context"):
            await driver.fetch(
                tampered, timeout_ms=5000, max_rows=10, user_context=UserContext("alice", ())
            )
    finally:
        await driver.close()
