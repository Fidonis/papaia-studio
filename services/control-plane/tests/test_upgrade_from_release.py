"""Upgrade from the previous release keeps its data; a failing migration changes nothing.

The previous release is 0.2.0 (schema revision 0013). Its migration files are
frozen: ``fixtures/released-migrations.json`` pins their SHA-256, so an edit to a shipped migration
fails here instead of silently diverging from installations that already ran it.

The canary set of STU-36-A1: the app "Belege" with three versions and 20 events
in the governance trail, written with the 0.2.0 schema. After the upgrade to
the current head the rows are unchanged (checksums over the 0.2.0 columns), the
hash chain verifies, and a second run of the migrations changes nothing.

The failing migration exists only in this test (a version file in ``tmp_path``
added to the version locations); the product has no switch for it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import textwrap
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from papaia_studio_control_plane import __main__ as cli
from papaia_studio_control_plane import migrations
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
FROM_REVISION = "0013"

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
                " '{}', '{}', '{}', '[]', 'G', 'internal', '[]', '{}', '{}', '{}', '{}',"
                " true, false, true, :status, 'u-anna', :prev)",
                {
                    "id": release_id,
                    "t": TENANT,
                    "app": app_id,
                    "n": number,
                    "sha": f"{number:040x}",
                    "digest": hashlib.sha256(f"belege-{number}".encode()).hexdigest(),
                    "bundle": hashlib.sha256(f"bundle-{number}".encode()).hexdigest(),
                    "manifest": json.dumps({"metadata": {"slug": "belege", "version": number}}),
                    "status": "promoted" if number == 3 else "superseded",
                    "prev": previous,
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
    # Nothing of the run is kept: not the 0014+ migrations, not the step that succeeded.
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
