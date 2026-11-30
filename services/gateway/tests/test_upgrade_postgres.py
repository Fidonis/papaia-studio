"""Gateway schema on upgrade: app data survives, a second start changes nothing, a failure nothing.

The canary of STU-36-A1 on the gateway side is the app table ``vermerke`` with
five rows, written through the RPC surface. A restart (the gateway migrates on
every start) keeps the schema version, the schema and the rows. A failing
migration step, which exists only in this test, rolls the whole run back and
refuses the start naming the step (BE-12).
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import psycopg
import pytest
from gateway_testkit import FakeControlPlane, build_harness, manifest_dict, release_doc
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.security_profile import SecurityProfile
from papaia_studio_gateway import __main__ as gateway_main
from papaia_studio_gateway import db as gateway_db
from papaia_studio_gateway.db import MigrationError, create_pool, migrate
from papaia_studio_gateway.store import AppStore, schema_name

pytestmark = pytest.mark.postgres

# Test-only SQL: identifiers come from schema_name(), values are literals.
# ruff: noqa: S608

APP = "app-1"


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
    try:
        yield pool
    finally:
        await pool.close()


def _vermerke_manifest() -> dict[str, Any]:
    """The test manifest with its table named ``vermerke``."""
    manifest = copy.deepcopy(manifest_dict())
    for permission in manifest["spec"]["permissions"]:
        if permission["kind"] == "store":
            permission["tables"] = ["vermerke"]
    manifest["spec"]["store"]["tables"][0]["name"] = "vermerke"
    return manifest


async def _write_canaries(pool: AsyncConnectionPool[Any]) -> None:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=_vermerke_manifest()))
    harness = build_harness(cp, store=AppStore(pool))
    try:
        await harness.gateway.state.poll_once()
        await harness.login()
        rows = [{"title": f"Vermerk {n}", "count": n} for n in range(1, 6)]
        response = await harness.rpc("store.insert", {"table": "vermerke", "rows": rows})
        assert response.json()["ok"] is True, response.json()
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


async def _checksum(pool: AsyncConnectionPool[Any]) -> tuple[int, str]:
    schema = schema_name(APP)
    async with pool.connection() as conn:
        result = await conn.execute(
            f'SELECT to_jsonb(t) FROM "{schema}"."vermerke" t ORDER BY to_jsonb(t)::text'
        )
        rows = [row[0] for row in await result.fetchall()]
    return len(rows), hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


async def _fingerprint(pool: AsyncConnectionPool[Any]) -> str:
    async with pool.connection() as conn:
        result = await conn.execute(
            "SELECT table_schema, table_name, column_name, data_type, column_default"
            " FROM information_schema.columns WHERE table_schema = 'gateway'"
            " OR table_schema LIKE 'app\\_%' ORDER BY 1, 2, 3"
        )
        columns = await result.fetchall()
    return hashlib.sha256(repr(columns).encode()).hexdigest()


async def _versions(pool: AsyncConnectionPool[Any]) -> list[int]:
    async with pool.connection() as conn:
        result = await conn.execute("SELECT version FROM gateway.schema_migrations ORDER BY 1")
        return [int(row[0]) for row in await result.fetchall()]


async def test_a_restart_keeps_the_app_data_and_changes_nothing(
    pool: AsyncConnectionPool[Any],
) -> None:
    version = await migrate(pool)
    await _write_canaries(pool)
    canaries = await _checksum(pool)
    assert canaries[0] == 5
    fingerprint = await _fingerprint(pool)
    versions = await _versions(pool)

    assert await migrate(pool) == version
    assert await _versions(pool) == versions
    assert await _fingerprint(pool) == fingerprint
    assert await _checksum(pool) == canaries


async def test_a_failing_step_rolls_back_the_whole_run(
    pool: AsyncConnectionPool[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    version = await migrate(pool)
    await _write_canaries(pool)
    canaries = await _checksum(pool)
    fingerprint = await _fingerprint(pool)
    schema = schema_name(APP)
    # Two steps after the last one: the first succeeds, the second fails.
    extra = (
        (
            version + 1,
            f'CREATE TABLE gateway.upgrade_canary (id integer); DELETE FROM "{schema}"."vermerke"',
        ),
        (version + 2, "SELECT no_such_column FROM gateway.sessions"),
    )
    monkeypatch.setattr(gateway_db, "MIGRATIONS", (*gateway_db.MIGRATIONS, *extra))

    with pytest.raises(MigrationError) as raised:
        await migrate(pool)
    message = str(raised.value)
    assert f"gateway migration {version + 2} failed" in message
    assert "no_such_column" in message
    assert f"still at version {version}" in message

    assert max(await _versions(pool)) == version
    assert await _fingerprint(pool) == fingerprint
    assert await _checksum(pool) == canaries
    async with pool.connection() as conn:
        result = await conn.execute("SELECT to_regclass('gateway.upgrade_canary')")
        row = await result.fetchone()
    assert row is not None
    assert row[0] is None


def test_the_gateway_refuses_to_start_with_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed migration ends the gateway with exit status 3 and the cause, no traceback."""

    async def failing_build(settings: Any, **_: Any) -> Any:  # noqa: ARG001 - signature of build_gateway
        raise MigrationError("gateway migration 7 failed: boom; the database is still at version 6")

    class _Settings:
        security_profile = SecurityProfile.STANDARD
        log_level = "warning"
        log_format = "json"

    monkeypatch.setattr(gateway_main, "load_settings", lambda env: _Settings())  # noqa: ARG005
    monkeypatch.setattr(gateway_main, "security_findings", lambda settings: [])  # noqa: ARG005
    monkeypatch.setattr(gateway_main, "console_frame", lambda settings: None)  # noqa: ARG005
    monkeypatch.setattr(gateway_main, "build_gateway", failing_build)
    assert gateway_main.main() == 3
    err = capsys.readouterr().err
    assert err.strip().splitlines()[-1] == (
        "papaia-studio-gateway: start refused: gateway migration 7 failed: boom;"
        " the database is still at version 6"
    )
    assert "Traceback" not in err
