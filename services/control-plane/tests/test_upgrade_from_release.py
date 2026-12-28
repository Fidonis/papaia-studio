"""Upgrade from the previous release keeps its data; a failing migration changes nothing.

The previous release is 0.2.0 (schema revision 0032). Its migration files are
frozen: ``fixtures/released-migrations.json`` pins their SHA-256, so an edit to a shipped migration
fails here instead of silently diverging from installations that already ran it. With the release
of the next version the fixture gets its entry, and ``FROM_RELEASE`` and ``FROM_REVISION`` move on.

The canary set of STU-36-A1: the app "Belege" with three versions and 20 events
in the governance trail, written with the 0.2.0 schema. After the upgrade to
the current head the rows are unchanged (checksums over the 0.2.0 columns), the
hash chain verifies, and a second run of the migrations changes nothing.

Beside it lies what an installation in use holds at that moment: privacy requests
in every state, registered chat clients, a kill switch, a chosen preset, favourites,
an enrolled kiosk device and rows of an app. Every row of every table is compared, and
what waited before the upgrade is completed after it. The way back is run with the
commands of ``docs/operations/backup-restore.md``.

The failing migration exists only in this test (a version file in ``tmp_path``
added to the version locations); the product has no switch for it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import textwrap
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from papaia_studio_control_plane import __main__ as cli
from papaia_studio_control_plane import migrations
from papaia_studio_control_plane.app import create_app
from papaia_studio_control_plane.context import build_context
from papaia_studio_control_plane.migrations import (
    MIGRATIONS_DIR,
    MigrationError,
    alembic_config,
    upgrade_head,
)
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.trail import GENESIS_HASH, compute_event_hash

# Test-only SQL: table names are constants of this module.
# ruff: noqa: S608

TENANT = "acme"
FROM_RELEASE = "0.2.0"
FROM_REVISION = "0032"

#: Columns of the 0.2.0 schema whose content must survive the upgrade unchanged.
CANARY_COLUMNS: dict[str, tuple[str, ...]] = {
    "apps": ("id", "tenant_id", "slug", "name", "team", "state", "created_by", "reach"),
    "releases": (
        "id",
        "app_id",
        "number",
        "commit_sha",
        "digest",
        "bundle_digest",
        "manifest",
        "status",
    ),
    "trail_events": ("seq", "event_type", "actor", "occurred_at", "body", "prev_hash", "hash"),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _released_files() -> dict[str, str]:
    fixture = Path(__file__).parent / "fixtures" / "released-migrations.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    entry = data[FROM_RELEASE]
    assert entry["head"] == FROM_REVISION
    files: dict[str, str] = entry["files"]
    return files


def test_migrations_of_the_previous_release_are_unchanged() -> None:
    """Shipped migrations are forward-only and never edited (BE-12)."""
    files = _released_files()
    assert len(files) == int(FROM_REVISION)
    for name, digest in sorted(files.items()):
        assert _sha256(MIGRATIONS_DIR / "versions" / name) == digest, name
    script = ScriptDirectory.from_config(alembic_config_for_scripts())
    chain = [r.revision for r in script.walk_revisions(base="base", head=FROM_REVISION)]
    assert sorted(chain) == [f"{n:04d}" for n in range(1, int(FROM_REVISION) + 1)]


def alembic_config_for_scripts() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", str(MIGRATIONS_DIR / "versions"))
    return config


# ---------------------------------------------------------------------------
# A database at the previous release with canary data
# ---------------------------------------------------------------------------


async def _admin(pg_server: Any, statement: str) -> None:
    engine = create_async_engine(
        pg_server.dsn("postgres", "postgresql+asyncpg"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with engine.connect() as conn:
            await conn.execute(text(statement))
    finally:
        await engine.dispose()


@pytest.fixture
def old_settings(pg_server: Any, settings: Settings) -> Iterator[Settings]:
    """An empty database migrated to the 0.2.0 schema (not a clone of the head template)."""
    name = f"u_{uuid.uuid4().hex[:12]}"
    asyncio.run(_admin(pg_server, f'CREATE DATABASE "{name}"'))
    url = SecretStr(pg_server.dsn(name, "postgresql+asyncpg"))
    old = settings.model_copy(update={"database_url": url})
    command.upgrade(alembic_config(old), FROM_REVISION)
    try:
        yield old
    finally:
        asyncio.run(_admin(pg_server, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


async def _execute(settings: Settings, statements: list[tuple[str, dict[str, Any]]]) -> None:
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.begin() as conn:
            for statement, params in statements:
                await conn.execute(text(statement), params)
    finally:
        await engine.dispose()


async def _scalar(settings: Settings, statement: str) -> Any:
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as conn:
            return (await conn.execute(text(statement))).scalar()
    finally:
        await engine.dispose()


#: The author as a release keeps them.
AUTHOR = {"sub": "u-anna", "tenant": TENANT, "groups": ["finance"], "account_type": "personal"}


def _manifest(number: int) -> dict[str, Any]:
    """A manifest as 0.2.0 stored it; every version has its own description."""
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {
            "slug": "belege",
            "name": "Belege",
            "team": "finance",
            "description": f"Version {number}",
        },
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "sdk": "^0.2",
            "visibility": {"reach": "org"},
        },
    }


def _seed_statements() -> list[tuple[str, dict[str, Any]]]:
    """App "Belege", 3 versions and 20 trail events in the 0.2.0 schema."""
    app_id = uuid.UUID("00000000-0000-4000-8000-00000000be1e")
    statements: list[tuple[str, dict[str, Any]]] = [
        (
            "INSERT INTO apps (id, tenant_id, slug, name, description, team, state, created_by,"
            " reach, criticality, seasonal, inactivity_reminders)"
            " VALUES (:id, :t, 'belege', 'Belege', 'Belege erfassen', 'finance', 'released',"
            " 'u-anna', 'org', 'low', false, 0)",
            {"id": app_id, "t": TENANT},
        )
    ]
    previous: uuid.UUID | None = None
    for number in (1, 2, 3):
        release_id = uuid.UUID(f"00000000-0000-4000-8000-00000000000{number}")
        statements.append(
            (
                "INSERT INTO releases (id, tenant_id, app_id, number, commit_sha, digest,"
                " bundle_digest, manifest, sbom, check_report, risk, diff, tier, data_class,"
                " approved_scopes, tool_pins, prompt_digests, dependencies, author_snapshot,"
                " reviewed, sampled, promote_on_approval, status, requested_by,"
                " previous_release_id)"
                " VALUES (:id, :t, :app, :n, :sha, :digest, :bundle, CAST(:manifest AS jsonb),"
                " '{}', '{}', '{}', '[]', 'G', 'internal', '[]', '{}', '{}', '{}',"
                " CAST(:author AS jsonb), true, false, true, :status, 'u-anna', :prev)",
                {
                    "id": release_id,
                    "t": TENANT,
                    "app": app_id,
                    "n": number,
                    "sha": f"{number:040x}",
                    "digest": hashlib.sha256(f"belege-{number}".encode()).hexdigest(),
                    "bundle": hashlib.sha256(f"bundle-{number}".encode()).hexdigest(),
                    "manifest": json.dumps(_manifest(number)),
                    "status": "promoted" if number == 3 else "superseded",
                    "prev": previous,
                    "author": json.dumps(AUTHOR),
                },
            )
        )
        previous = release_id
    statements.append(
        (
            "UPDATE apps SET current_release_id = :r WHERE id = :id",
            {"r": previous, "id": app_id},
        )
    )
    start = datetime(2026, 9, 1, 8, tzinfo=UTC)
    prev_hash = GENESIS_HASH
    for seq in range(1, 21):
        occurred = start + timedelta(minutes=seq)
        body = {
            "v": 1,
            "seq": seq,
            "tenant": TENANT,
            "ts": occurred.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "type": "app.updated",
            "actor": f"p-{seq % 3}",
            "subject": {"app": str(app_id)},
            "data": {"step": seq},
        }
        digest = compute_event_hash(prev_hash, body)
        statements.append(
            (
                "INSERT INTO trail_events (id, tenant_id, seq, event_type, actor, occurred_at,"
                " body, prev_hash, hash) VALUES (gen_random_uuid(), :t, :seq, 'app.updated',"
                " :actor, :at, CAST(:body AS jsonb), :prev, :hash)",
                {
                    "t": TENANT,
                    "seq": seq,
                    "actor": body["actor"],
                    "at": occurred,
                    "body": json.dumps(body),
                    "prev": prev_hash,
                    "hash": digest,
                },
            )
        )
        prev_hash = digest
    return statements


async def _checksums(settings: Settings) -> dict[str, tuple[int, str]]:
    """Row count and SHA-256 per canary table over the 0.2.0 columns, in key order."""
    result: dict[str, tuple[int, str]] = {}
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as conn:
            for table, columns in CANARY_COLUMNS.items():
                cols = ", ".join(columns)
                rows = (
                    await conn.execute(
                        text(
                            f"SELECT {cols} FROM {table} WHERE tenant_id = :t ORDER BY {columns[0]}"
                        ),
                        {"t": TENANT},
                    )
                ).all()
                digest = hashlib.sha256()
                for row in rows:
                    digest.update(json.dumps([str(v) for v in row]).encode())
                result[table] = (len(rows), digest.hexdigest())
    finally:
        await engine.dispose()
    return result


async def _schema_fingerprint(settings: Settings) -> str:
    """Hash of every column definition and index of the public schema."""
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as conn:
            columns = (
                await conn.execute(
                    text(
                        "SELECT table_name, column_name, data_type, is_nullable, column_default"
                        " FROM information_schema.columns WHERE table_schema = 'public'"
                        " ORDER BY table_name, column_name"
                    )
                )
            ).all()
            indexes = (
                await conn.execute(
                    text(
                        "SELECT indexname, indexdef FROM pg_indexes"
                        " WHERE schemaname = 'public' ORDER BY indexname"
                    )
                )
            ).all()
    finally:
        await engine.dispose()
    return hashlib.sha256(repr((columns, indexes)).encode()).hexdigest()


@pytest.fixture
def canaries(old_settings: Settings) -> dict[str, tuple[int, str]]:
    asyncio.run(_execute(old_settings, _seed_statements()))
    return asyncio.run(_checksums(old_settings))


def _head() -> str:
    head = ScriptDirectory.from_config(alembic_config_for_scripts()).get_current_head()
    assert head is not None
    return head


def test_upgrade_from_the_previous_release_keeps_the_canaries(
    old_settings: Settings, canaries: dict[str, tuple[int, str]]
) -> None:
    """STU-36-A1: migrations run unattended; rows, versions and trail unchanged; chain valid."""
    assert canaries["apps"][0] == 1
    assert canaries["releases"][0] == 3
    assert canaries["trail_events"][0] == 20

    upgrade_head(old_settings)

    assert asyncio.run(_scalar(old_settings, "SELECT version_num FROM alembic_version")) == _head()
    assert asyncio.run(_checksums(old_settings)) == canaries

    async def verify() -> tuple[bool, int]:
        ctx = build_context(old_settings)
        try:
            async with ctx.db.session() as session:
                result = await ctx.trail.verify(session, TENANT)
                return result.ok, result.checked
        finally:
            await ctx.db.dispose()

    assert asyncio.run(verify()) == (True, 20)

    # A second start changes nothing: same revision, same schema, same rows.
    fingerprint = asyncio.run(_schema_fingerprint(old_settings))
    upgrade_head(old_settings)
    assert asyncio.run(_scalar(old_settings, "SELECT version_num FROM alembic_version")) == _head()
    assert asyncio.run(_schema_fingerprint(old_settings)) == fingerprint
    assert asyncio.run(_checksums(old_settings)) == canaries


# ---------------------------------------------------------------------------
# An installation in use: every row stays, and what waited can be completed
# ---------------------------------------------------------------------------

BELEGE = "00000000-0000-4000-8000-00000000be1e"
_REQUEST = (
    "INSERT INTO subject_requests (id, tenant_id, reference, kind, status, origin, nonce,"
    " identifiers_ciphertext, results, created_by, erasure_requested_by, rejected_by, rejected_at,"
    " subject_sub, note) VALUES (:id, :t, :ref, :kind, :status, :origin, '\\x00', '\\x00', '[]',"
    " :by, :erase_by, :rejected_by, :rejected_at, :sub, NULL)"
)
#: Requests in the states of 0.2.0: reference, kind, status, who opened it, the person.
REQUESTS = {
    "copy-waits": ("access", "searched", "u-anna", "u-anna"),
    "copy-approved": ("access", "export_approved", "u-priv1", None),
    "copy-to-reject": ("access", "searched", "u-priv1", None),
    "erasure-waits": ("erasure", "erasure_pending", "u-priv1", "u-anna"),
    "erased": ("erasure", "erased", "u-priv1", None),
    "rejected": ("access", "rejected", "u-anna", "u-anna"),
}


def _request_id(reference: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, reference))


def _statements_of_an_installation_in_use() -> list[tuple[str, dict[str, Any]]]:
    now = datetime(2026, 11, 20, 8, tzinfo=UTC)
    statements: list[tuple[str, dict[str, Any]]] = [
        (
            "INSERT INTO principals (id, tenant_id, sub, person_id, account_type, groups, roles,"
            " active, last_seen_at) VALUES (gen_random_uuid(), :t, 'u-anna', 'p-anna', 'personal',"
            """ '["finance"]', '[]', true, :now)""",
            {"t": TENANT, "now": now},
        ),
        (
            "INSERT INTO personal_apps (id, tenant_id, sub, app_id, kind, seq)"
            " VALUES (gen_random_uuid(), :t, 'u-anna', :app, 'favourite', 1)",
            {"t": TENANT, "app": BELEGE},
        ),
        (
            "INSERT INTO kill_switches (id, tenant_id, level, target, reason, created_by, active)"
            " VALUES (gen_random_uuid(), :t, 'app', :app, 'Wrong totals', 'u-kill', true)",
            {"t": TENANT, "app": BELEGE},
        ),
        ('CREATE SCHEMA "app_belege"', {}),
        ('CREATE TABLE "app_belege".belege (id integer PRIMARY KEY, betreff text)', {}),
        (
            'INSERT INTO "app_belege".belege'
            " SELECT n, 'Beleg ' || n FROM generate_series(1, 50) AS n",
            {},
        ),
    ]
    for reference, (kind, status, opened_by, person) in REQUESTS.items():
        statements.append(
            (
                _REQUEST,
                {
                    "id": _request_id(reference),
                    "t": TENANT,
                    "ref": reference,
                    "kind": kind,
                    "status": status,
                    "origin": "self" if opened_by == person else "coordinator",
                    "by": opened_by,
                    "erase_by": opened_by if status == "erasure_pending" else None,
                    "rejected_by": "u-priv1" if status == "rejected" else None,
                    "rejected_at": now if status == "rejected" else None,
                    "sub": person,
                },
            )
        )
    for name, enabled in (("desk-assistant", True), ("old-assistant", False)):
        spec = {"name": name, "class_ceiling": "internal", "enabled": enabled}
        statements.append(
            (
                "INSERT INTO config_documents (id, tenant_id, collection, name, spec, content_hash,"
                " version, updated_by, updated_at) VALUES (gen_random_uuid(), :t,"
                " 'builder-clients', :name, CAST(:spec AS jsonb), 'h', 1, 'u-admin', now())",
                {"t": TENANT, "name": name, "spec": json.dumps(spec)},
            )
        )
    return statements


async def _every_row(settings: Settings) -> dict[str, list[dict[str, Any]]]:
    """Every row of every table outside the system schemas, in a stable order."""
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as conn:
            tables = (
                await conn.execute(
                    text(
                        "SELECT format('%I.%I', schemaname, tablename) FROM pg_tables"
                        " WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1"
                    )
                )
            ).scalars()
            return {
                table: [
                    json.loads(row)
                    for row in (
                        await conn.execute(
                            text(f"SELECT row_to_json(t)::text AS r FROM {table} t ORDER BY r")
                        )
                    ).scalars()
                ]
                for table in list(tables)
                if not table.endswith(".alembic_version")
            }
    finally:
        await engine.dispose()


@pytest.fixture
def in_use(
    old_settings: Settings,
    canaries: dict[str, tuple[int, str]],  # noqa: ARG001 - the app the rows belong to
) -> dict[str, list[dict[str, Any]]]:
    asyncio.run(_execute(old_settings, _statements_of_an_installation_in_use()))
    return asyncio.run(_every_row(old_settings))


def test_every_row_of_an_installation_in_use_is_kept(
    old_settings: Settings, in_use: dict[str, list[dict[str, Any]]]
) -> None:
    """No table loses, gains or changes a row in the columns it had before."""
    assert len(in_use["public.subject_requests"]) == len(REQUESTS)
    assert len(in_use["app_belege.belege"]) == 50

    upgrade_head(old_settings)

    after = asyncio.run(_every_row(old_settings))
    for table, rows in in_use.items():
        columns = rows[0].keys() if rows else ()
        kept = [{column: row[column] for column in columns} for row in after[table]]
        order = json.dumps
        assert sorted(kept, key=order) == sorted(rows, key=order), table
    assert all(after[table] == [] for table in after.keys() - in_use.keys())


Call = Callable[..., Awaitable[Any]]


def _with_api(
    settings: Settings, token: Callable[..., str], body: Callable[[Call], Awaitable[None]]
) -> None:
    """Run ``body`` against the control plane of this release on the upgraded database."""

    async def run() -> None:
        ctx = build_context(settings)
        transport = httpx.ASGITransport(app=create_app(context=ctx))
        async with httpx.AsyncClient(transport=transport, base_url="http://cp.test") as client:

            async def call(method: str, path: str, sub: str, *roles: str, **kwargs: Any) -> Any:
                assertion = token(
                    sub, roles=roles, person=sub.replace("u-", "p-"), auth_time=int(time.time())
                )
                headers = {"X-Papaia-Studio-Principal": assertion}
                return await client.request(method, path, headers=headers, **kwargs)

            try:
                await body(call)
            finally:
                await ctx.db.dispose()

    asyncio.run(run())


@pytest.mark.usefixtures("in_use")
def test_privacy_requests_of_the_previous_release_can_be_completed(
    old_settings: Settings, token: Callable[..., str]
) -> None:
    """Every state goes on; what an older request did not search it does not claim (ADR-0100)."""
    upgrade_head(old_settings)

    async def body(call: Call) -> None:
        async def act(reference: str, action: str, sub: str = "u-priv2", **kwargs: Any) -> Any:
            path = f"/api/v1/subjects/requests/{_request_id(reference)}{action}"
            return await call(
                "GET" if action == "/export" else "POST",
                path,
                sub,
                "privacy_coordinator",
                **kwargs,
            )

        listed = await call("GET", "/api/v1/subjects/requests", "u-priv2", "privacy_coordinator")
        assert {r["reference"] for r in listed.json()} == set(REQUESTS)

        # Two persons, as before: who opened a request does not approve it.
        assert (await act("erasure-waits", ":approve-erasure", "u-priv1")).status_code == 403
        assert (await act("copy-waits", ":approve-export")).json()["status"] == "export_approved"
        for reference in ("copy-waits", "copy-approved"):
            assert (await act(reference, "/export")).status_code == 200
        erased = await act("erasure-waits", ":approve-erasure")
        assert erased.json()["status"] == "erased", erased.text
        assert (erased.json()["own_lists"], erased.json()["matched_accounts"]) == ([], None)
        reason = {"reason": "Answered with the other request."}
        assert (await act("copy-to-reject", ":reject", json=reason)).status_code == 200

        # The older erasure did not search the favourites, so they are still there.
        favourites = "SELECT count(*) FROM personal_apps WHERE sub = 'u-anna'"
        assert await _scalar(old_settings, favourites) == 1
        opened = await call(
            "POST",
            "/api/v1/subjects/search",
            "u-priv1",
            "privacy_coordinator",
            json={"reference": "again", "identifiers": ["u-anna"], "kind": "erasure"},
        )
        path = f"/api/v1/subjects/requests/{opened.json()['id']}:approve-erasure"
        assert (await call("POST", path, "u-priv2", "privacy_coordinator")).status_code == 200
        assert await _scalar(old_settings, favourites) == 0

        # A rejection from before has no reason to show; it stays rejected.
        mine = (await call("GET", "/api/v1/me/data/requests", "u-anna")).json()
        rejected = next(r for r in mine if r["id"] == _request_id("rejected"))
        assert (rejected["status"], rejected["answer"]) == ("rejected", None)

    _with_api(old_settings, token, body)


@pytest.mark.usefixtures("in_use")
def test_what_the_previous_release_set_stays_in_force(
    old_settings: Settings, token: Callable[..., str]
) -> None:
    """Chat clients, the kill switch and the app itself read as 0.2.0 stored them."""
    upgrade_head(old_settings)

    async def body(call: Call) -> None:
        secret = old_settings.internal_secret
        assert secret is not None
        internal = {"Authorization": f"Bearer {secret.get_secret_value()}"}
        ctx = build_context(old_settings)
        transport = httpx.ASGITransport(app=create_app(context=ctx))
        async with httpx.AsyncClient(transport=transport, base_url="http://cp.test") as client:
            registry = await client.get(
                f"/internal/v1/tenants/{TENANT}/builder-clients", headers=internal
            )
            stops = await client.get("/internal/v1/killswitch", headers=internal)
        await ctx.db.dispose()
        found = {c["client_id"]: c["enabled"] for c in registry.json()["clients"]}
        assert found == {"desk-assistant": True, "old-assistant": False}
        assert BELEGE in stops.text
        listed = await call("GET", "/api/v1/config/builder-clients", "u-admin", "platform_admin")
        assert {d["name"] for d in listed.json()} == set(found)
        # A version from before has no mark for apps that only show data, and gets none.
        catalog = (await call("GET", "/api/v1/apps/catalog", "u-anna")).json()["items"]
        assert [(app["slug"], app["features"]) for app in catalog] == [("belege", [])]

    _with_api(old_settings, token, body)


# ---------------------------------------------------------------------------
# The way back, with the commands of the documentation
# ---------------------------------------------------------------------------

_BACKUP_GUIDE = Path(__file__).parents[3] / "docs" / "operations" / "backup-restore.md"


def _documented(program: str) -> list[str]:
    """Arguments of the one ``program`` command for the Compose stack in the guide."""
    found = re.findall(
        rf"exec -T postgres ({program} [^<>\n]+?) [<>]", _BACKUP_GUIDE.read_text(encoding="utf-8")
    )
    assert len(found) == 1, found
    return shlex.split(found[0])


def _run_documented(server: Any, program: str, database: str, data: bytes | None = None) -> bytes:
    """Run the documented command on the test server: its own user and database, same options."""
    args = _documented(program)
    user = args.index("-U") + 1
    assert args[user] == "papaia_studio"
    args[user] = server.user
    args = [database if arg == "papaia_studio" else arg for arg in args]
    env = {**os.environ, "PGHOST": server.host, "PGPORT": str(server.port)}
    env["PGPASSWORD"] = server.password
    if server.container is not None:
        args = [str(shutil.which("docker")), "exec", "-i", server.container, *args]
    done = subprocess.run(  # noqa: S603 - the commands of our own guide
        args, input=data, capture_output=True, check=False, timeout=120, env=env, close_fds=False
    )
    assert done.returncode == 0, done.stderr.decode()
    return done.stdout


def test_the_documented_restore_leads_back_to_the_previous_release(
    pg_server: Any, old_settings: Settings, in_use: dict[str, list[dict[str, Any]]]
) -> None:
    """Restored over an upgraded and used database, nothing of the newer release is left.

    Dropping only what the dump names does not do: tables of the newer release
    refer to older ones, which then stay with their newer content.
    """
    database = old_settings.database_url.get_secret_value().rsplit("/", 1)[1]
    fingerprint = asyncio.run(_schema_fingerprint(old_settings))
    dump = _run_documented(pg_server, "pg_dump", database)

    upgrade_head(old_settings)
    used = [
        (
            "INSERT INTO flow_run_starts (id, tenant_id, sub, app_id, target, run_id, started_at)"
            " VALUES (gen_random_uuid(), :t, 'u-anna', :app, 'leave', 'r-1', now())",
            {"t": TENANT, "app": BELEGE},
        ),
        ("UPDATE apps SET name = 'Belege 0.3'", {}),
        ('DELETE FROM "app_belege".belege WHERE id > 10', {}),
    ]
    asyncio.run(_execute(old_settings, used))

    _run_documented(pg_server, "pg_restore", database, dump)
    version = asyncio.run(_scalar(old_settings, "SELECT version_num FROM alembic_version"))
    assert version == FROM_REVISION
    assert asyncio.run(_schema_fingerprint(old_settings)) == fingerprint
    assert asyncio.run(_every_row(old_settings)) == in_use
    # And forward again.
    upgrade_head(old_settings)
    assert asyncio.run(_scalar(old_settings, "SELECT version_num FROM alembic_version")) == _head()


# ---------------------------------------------------------------------------
# A migration that fails (test artefact only)
# ---------------------------------------------------------------------------

_GOOD = '''
"""Canary step that succeeds.

Revision ID: 9001
Revises: {down}
"""

from alembic import op

revision = "9001"
down_revision = "{down}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE upgrade_canary (id integer PRIMARY KEY)")
    op.execute("UPDATE apps SET name = 'changed by a half-run upgrade'")


def downgrade() -> None:
    op.execute("DROP TABLE upgrade_canary")
'''

_BAD = '''
"""Canary step that fails.

Revision ID: 9002
Revises: 9001
"""

from alembic import op

revision = "9002"
down_revision = "9001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SELECT no_such_column FROM apps")


def downgrade() -> None:
    pass
'''


@pytest.fixture
def failing_migrations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two extra migrations after the head: the first succeeds, the second fails."""
    extra = tmp_path / "extra-versions"
    extra.mkdir()
    (extra / "9001_canary_ok.py").write_text(
        textwrap.dedent(_GOOD).format(down=_head()), encoding="utf-8"
    )
    (extra / "9002_canary_fails.py").write_text(textwrap.dedent(_BAD), encoding="utf-8")
    original = migrations.alembic_config

    def with_extra(settings: Settings) -> Config:
        config = original(settings)
        locations = f"{MIGRATIONS_DIR / 'versions'}:{extra}"
        config.set_main_option("version_locations", locations)
        return config

    monkeypatch.setattr(migrations, "alembic_config", with_extra)


@pytest.mark.usefixtures("failing_migrations")
def test_a_failing_migration_leaves_the_database_as_before(
    old_settings: Settings, canaries: dict[str, tuple[int, str]]
) -> None:
    """BE-12/STU-36-A5: one transaction; the start is refused naming the migration."""
    fingerprint = asyncio.run(_schema_fingerprint(old_settings))
    with pytest.raises(MigrationError) as raised:
        upgrade_head(old_settings)
    message = str(raised.value)
    assert "migration 9002" in message
    assert "Canary step that fails" in message
    assert f"still at revision {FROM_REVISION}" in message
    # Nothing of the run is kept: not the migrations of this release, not the step that succeeded.
    assert asyncio.run(_scalar(old_settings, "SELECT version_num FROM alembic_version")) == (
        FROM_REVISION
    )
    assert asyncio.run(_schema_fingerprint(old_settings)) == fingerprint
    assert asyncio.run(_checksums(old_settings)) == canaries
    assert asyncio.run(_scalar(old_settings, "SELECT to_regclass('upgrade_canary')")) is None


@pytest.mark.usefixtures("failing_migrations")
def test_the_migrate_command_refuses_with_one_line(
    old_settings: Settings,
    canaries: dict[str, tuple[int, str]],  # noqa: ARG001 - data present during the run
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``migrate`` (the one-shot service before the control plane) exits 3 with the cause."""
    monkeypatch.setattr(cli, "Settings", lambda: old_settings)
    assert cli.main(["migrate"]) == 3
    err = capsys.readouterr().err
    # Log records of the migration run are JSON lines; the refusal is one plain line, last.
    refusals = [line for line in err.splitlines() if line.startswith("papaia-studio-")]
    assert len(refusals) == 1
    assert refusals[0] == err.strip().splitlines()[-1]
    assert refusals[0].startswith("papaia-studio-control-plane: start refused: migration 9002")
    assert "Traceback" not in err
