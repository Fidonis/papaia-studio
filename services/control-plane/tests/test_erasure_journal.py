"""Erasure journal, restore replay and start check (STU-37, PLT-66; sicherheit §4.9).

A restore is simulated the way the core does it: the database comes back
from a copy taken before the deletion (``CREATE DATABASE ... TEMPLATE``), the
journal at the backup target survives (it lives outside every archive) and
the local copy is empty (the volume ``papaia-erasure`` is never backed up).
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from papaia_kit.correlation import CORRELATION_HEADER
from papaia_kit.erasure import ErasureKey
from pydantic import ValidationError
from sqlalchemy import select, text

from papaia_studio_control_plane import erasure
from papaia_studio_control_plane.app import create_app
from papaia_studio_control_plane.context import AppContext, build_context
from papaia_studio_control_plane.models import App, Preview, SubjectRequest, TrailEvent
from papaia_studio_control_plane.services.subjects import store_schema_name
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.internaltls import CLIENT_IDENTITY_HEADER

# Shapes of the conftest fixtures (conftest is not importable as a module).
Flow = Any
Clock = Any
SettingsFor = Callable[..., Settings]
CopyDatabase = Callable[[AppContext], Awaitable[str]]
FlowFor = Callable[[httpx.AsyncClient], Any]

PRIVACY = {"roles": ("privacy_coordinator",)}
LIFECYCLE = "/internal/lifecycle"


# -- installation: key, backup target, local copy ---------------------------------------------


class Place:
    """The places of one installation; the target and the key outlive a restore."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True)
        self.key = root / "erasure-hmac"
        self.key.write_text(secrets.token_hex(32) + "\n", encoding="ascii")
        self.key.chmod(0o600)
        self.target = root / "backup" / "erasure-journal"
        self.target.mkdir(parents=True)
        self.local = root / "local-0"
        self.local.mkdir()

    def empty_host(self) -> None:
        """A new host: the local copy is not part of any backup."""
        self.local = self.root / f"local-{uuid.uuid4().hex[:6]}"
        self.local.mkdir()

    def lines(self) -> list[dict[str, Any]]:
        path = self.target / "papaia-studio.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _settings(settings_for: SettingsFor, database: str, place: Place, **extra: Any) -> Settings:
    return settings_for(
        database,
        erasure_key_file=place.key,
        erasure_target_dir=place.target,
        erasure_local_dir=place.local,
        **extra,
    )


@pytest.fixture
def place(tmp_path: Path) -> Place:
    return Place(tmp_path / "installation")


@pytest.fixture
def journal_settings(settings_for: SettingsFor, database: str, place: Place) -> Settings:
    return _settings(settings_for, database, place)


@pytest.fixture
async def jctx(journal_settings: Settings, clock: Clock) -> AsyncIterator[AppContext]:
    context = build_context(journal_settings)
    context.clock = clock
    yield context
    await context.db.dispose()


@pytest.fixture
async def jflow(jctx: AppContext, flow_for: FlowFor) -> AsyncIterator[Flow]:
    app = create_app(context=jctx)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://cp.test") as client,
    ):
        yield flow_for(client)


async def _store(ctx: AppContext, app_id: str, rows: dict[str, str]) -> str:
    """The app store table the gateway would create, with rows ``{id: email}``."""
    schema = store_schema_name(uuid.UUID(app_id))
    async with ctx.db.session() as session:
        await session.execute(text(f'CREATE SCHEMA "{schema}"'))
        await session.execute(
            text(f'CREATE TABLE "{schema}".people (id text primary key, email text)')
        )
        for key, email in rows.items():
            await session.execute(
                text(f'INSERT INTO "{schema}".people VALUES (:k, :e)'),  # noqa: S608
                {"k": key, "e": email},
            )
    return schema


async def _ids(ctx: AppContext, schema: str) -> list[str]:
    async with ctx.db.session() as session:
        result = await session.execute(text(f'SELECT id FROM "{schema}".people ORDER BY id'))  # noqa: S608
        return [str(v) for v in result.scalars()]


async def _app_exists(ctx: AppContext, app_id: str) -> bool:
    async with ctx.db.session() as session:
        found = await session.execute(select(App.id).where(App.id == uuid.UUID(app_id)))
        return found.scalar_one_or_none() is not None


async def _events(ctx: AppContext, event_type: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = await session.execute(select(TrailEvent).where(TrailEvent.event_type == event_type))
        return list(rows.scalars())


async def _archived_app_with_rows(flow: Flow, ctx: AppContext, slug: str) -> tuple[str, str]:
    app = await flow.create_app(slug)
    schema = await _store(ctx, app["id"], {"r1": "jane@example.test", "r2": "max@example.test"})
    archived = await flow.api.request(
        "POST", f"/api/v1/apps/{app['id']}:archive", flow.AUTHOR, claims=flow.author_claims()
    )
    assert archived.status_code == 200, archived.text
    return str(app["id"]), schema


async def _restore(settings_for: SettingsFor, copy: str, place: Place, clock: Clock) -> AppContext:
    """The database from the backup on an empty host; the journal at the target survives."""
    place.empty_host()
    restored = build_context(_settings(settings_for, copy, place))
    restored.clock = clock
    return restored


# -- the ticket's test: a deleted app stays deleted after a restore ---------------------------


async def test_restore_reapplies_the_deletion_of_a_deleted_app(
    settings_for: SettingsFor,
    copy_database: CopyDatabase,
    jflow: Flow,
    jctx: AppContext,
    place: Place,
    clock: Clock,
) -> None:
    app_id, schema = await _archived_app_with_rows(jflow, jctx, "belege")
    copy = await copy_database(jctx)

    erased = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert erased.status_code == 204, erased.text
    assert not await _app_exists(jctx, app_id)
    assert await _ids(jctx, schema) == []
    assert len(await _events(jctx, "app.erased")) == 1

    # One line, references only (PLT-66-A3): no name, slug or row content.
    (line,) = place.lines()
    assert line["module"] == "papaia-studio"
    assert line["kind"] == "erase"
    assert line["object_ref"] == f"app:acme:{app_id}"
    assert line["reason"] == "owner_request"
    assert jflow.AUTHOR not in json.dumps(line)
    assert "belege" not in json.dumps(line)
    assert "example.test" not in json.dumps(line)

    restored = await _restore(settings_for, copy, place, clock)
    try:
        assert await _app_exists(restored, app_id)  # the backup brought it back
        assert await _ids(restored, schema) == ["r1", "r2"]

        code = await erasure.erasure_replay_command(
            restored, trigger="restore", correlation_id=str(uuid.uuid4())
        )
        assert code == 0
        assert not await _app_exists(restored, app_id)
        assert await _ids(restored, schema) == []
        async with restored.db.session() as session:
            assert await erasure.read_applied_seq(session) == line["seq"]
        (event,) = await _events(restored, "subject.journal_reapplied")
        assert event.body["data"] == {"entries": 1, "rows": 2, "apps": 1}

        # Idempotent: a second run applies nothing and the module stays current.
        assert await erasure.erasure_replay_command(restored, trigger="restore") == 0
        assert len(await _events(restored, "subject.journal_reapplied")) == 1
    finally:
        await restored.db.dispose()


async def test_restore_reapplies_an_art17_row_erasure(
    settings_for: SettingsFor,
    copy_database: CopyDatabase,
    jflow: Flow,
    jctx: AppContext,
    place: Place,
    clock: Clock,
) -> None:
    app = await jflow.create_app("vermerke")
    schema = await _store(jctx, app["id"], {"r1": "jane@example.test", "r2": "max@example.test"})
    copy = await copy_database(jctx)

    # Art. 17: the coordinators found row r1; one of them asked for its erasure.
    request_id = uuid.uuid4()
    async with jctx.db.session() as session:
        session.add(
            SubjectRequest(
                id=request_id,
                tenant_id="acme",
                reference="DSR-2026-017",
                kind="erasure",
                status="erasure_pending",
                nonce=bytes(12),
                identifiers_ciphertext=b"sealed",
                results=[{"app_id": app["id"], "table": "people", "row_keys": ["r1"]}],
                created_by="u-priv1",
                erasure_requested_by="u-priv1",
            )
        )
    approved = await jflow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{request_id}:approve-erasure",
        "u-priv2",
        claims=PRIVACY,
    )
    assert approved.status_code == 200, approved.text
    assert await _ids(jctx, schema) == ["r2"]
    (line,) = place.lines()
    assert line["object_ref"] == f"row:acme:{uuid.UUID(app['id']).hex}:people:r1"
    assert line["reason"] == "art17"
    assert "example.test" not in json.dumps(line)
    # A coordinator's request names the person only by sealed identifiers,
    # not by a subject: the line is tied to the request instead.
    key = ErasureKey.from_file(place.key)
    assert key.matches(f"subject-request:{request_id}", line["subject_ref"])

    restored = await _restore(settings_for, copy, place, clock)
    try:
        assert await _ids(restored, schema) == ["r1", "r2"]
        assert await erasure.erasure_replay_command(restored, trigger="restore") == 0
        assert await _ids(restored, schema) == ["r2"]
        (event,) = await _events(restored, "subject.journal_reapplied")
        assert event.body["data"] == {"entries": 1, "rows": 1, "apps": 0}
    finally:
        await restored.db.dispose()


async def test_a_self_service_erasure_names_the_person_by_their_subject(
    jflow: Flow, jctx: AppContext, place: Place
) -> None:
    """Sicherheit §4.9: subject_ref is HMAC(erasure-hmac, sub), equal in every module."""
    app = await jflow.create_app("anmeldungen")
    await _store(jctx, app["id"], {"b1": "ben@example.test"})
    request_id = uuid.uuid4()
    async with jctx.db.session() as session:
        session.add(
            SubjectRequest(
                id=request_id,
                tenant_id="acme",
                reference="self-0b1",
                kind="erasure",
                status="erasure_pending",
                nonce=bytes(12),
                identifiers_ciphertext=b"sealed",
                results=[{"app_id": app["id"], "table": "people", "row_keys": ["b1"]}],
                created_by="u-ben",
                erasure_requested_by="u-ben",
                origin="self",
                subject_sub="u-ben",
            )
        )
    approved = await jflow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{request_id}:approve-erasure",
        "u-priv2",
        claims=PRIVACY,
    )
    assert approved.status_code == 200, approved.text
    (line,) = place.lines()
    key = ErasureKey.from_file(place.key)
    assert line["subject_ref"] == key.subject_ref("u-ben")
    assert "u-ben" not in json.dumps(line)


async def test_an_unreadable_journal_keeps_the_restore_from_starting(
    settings_for: SettingsFor,
    copy_database: CopyDatabase,
    jflow: Flow,
    jctx: AppContext,
    place: Place,
    clock: Clock,
) -> None:
    app_id, _schema = await _archived_app_with_rows(jflow, jctx, "kaputt")
    copy = await copy_database(jctx)
    erased = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert erased.status_code == 204, erased.text
    with (place.target / "papaia-studio.jsonl").open("a", encoding="utf-8") as fh:
        fh.write('{"not": "an entry"}\n')

    restored = await _restore(settings_for, copy, place, clock)
    try:
        assert await erasure.erasure_replay_command(restored, trigger="restore") == 1
        assert await _app_exists(restored, app_id)  # nothing applied in part
    finally:
        await restored.db.dispose()


# -- without a journal at the backup target (core profile `lifecycle` off) ---------------------


def _replayed_row(capsys: pytest.CaptureFixture[str], cid: str) -> dict[str, Any]:
    """The row as the core finds it: one JSON object per line of standard output."""
    rows = [
        json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")
    ]
    (row,) = [r for r in rows if r.get("event") == "erasure_replayed"]
    assert row["correlation_id"] == cid
    assert row["result"] == "allowed"
    detail: dict[str, Any] = row["detail"]
    assert detail["source"] == "local_copy"
    return detail


async def test_without_a_target_the_local_copy_is_applied(
    settings_for: SettingsFor,
    copy_database: CopyDatabase,
    jflow: Flow,
    jctx: AppContext,
    place: Place,
    clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app_id, schema = await _archived_app_with_rows(jflow, jctx, "ohneziel")
    copy = await copy_database(jctx)
    place.target.rmdir()  # never mounted: the line reaches the local copy only
    erased = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert erased.status_code == 204, erased.text

    # A plain restore leaves the volume of the local copy alone.
    restored = build_context(_settings(settings_for, copy, place))
    restored.clock = clock
    try:
        cid = str(uuid.uuid4())
        # Without the variable the module refuses, as before.
        assert await erasure.erasure_replay_command(restored, trigger="restore") == 1
        assert await _app_exists(restored, app_id)
        capsys.readouterr()

        code = await erasure.erasure_replay_command(
            restored, trigger="restore", correlation_id=cid, target="none"
        )
        assert code == 0
        detail = _replayed_row(capsys, cid)
        assert detail["local_copy"] == "complete"
        assert detail["by_kind"] == {"erase": 1}
        assert not await _app_exists(restored, app_id)
        assert await _ids(restored, schema) == []

        # Run again, nothing is due and the copy still vouches for the state.
        again = str(uuid.uuid4())
        assert (
            await erasure.erasure_replay_command(
                restored, trigger="restore", correlation_id=again, target="none"
            )
            == 0
        )
        detail = _replayed_row(capsys, again)
        assert (detail["local_copy"], detail["by_kind"]) == ("complete", {})
    finally:
        await restored.db.dispose()


async def test_a_local_copy_that_is_gone_or_too_old_says_so(
    settings_for: SettingsFor,
    copy_database: CopyDatabase,
    jflow: Flow,
    jctx: AppContext,
    place: Place,
    clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    place.target.rmdir()
    path = place.local / "papaia-studio.jsonl"
    before = b""
    for slug in ("erste", "zweite"):
        app_id, _schema = await _archived_app_with_rows(jflow, jctx, slug)
        erased = await jflow.api.request(
            "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
        )
        assert erased.status_code == 204, erased.text
        before = before or path.read_bytes()
    restored = build_context(_settings(settings_for, await copy_database(jctx), place))
    restored.clock = clock
    try:
        path.write_bytes(before)  # ends at line 1, the database knows line 2
        cid = str(uuid.uuid4())
        code = await erasure.erasure_replay_command(
            restored, trigger="restore", correlation_id=cid, target="none"
        )
        assert code == 0
        assert _replayed_row(capsys, cid)["local_copy"] == "behind"

        path.unlink()  # `restore --restart-clean` deletes the volume
        cid = str(uuid.uuid4())
        code = await erasure.erasure_replay_command(
            restored, trigger="rollback", correlation_id=cid, target="none"
        )
        assert code == 0
        detail = _replayed_row(capsys, cid)
        assert (detail["local_copy"], detail["by_kind"]) == ("missing", {})

        # A damaged copy proves nothing: the step stays due and no row is printed.
        path.write_text('{"not": "an entry"}\n', encoding="utf-8")
        code = await erasure.erasure_replay_command(restored, trigger="restore", target="none")
        assert code == 1
        assert "erasure_replayed" not in capsys.readouterr().out
    finally:
        await restored.db.dispose()


# -- deleting an app ---------------------------------------------------------------------------


async def test_only_an_owner_erases_and_only_an_archived_app(
    jflow: Flow, jctx: AppContext, place: Place
) -> None:
    app = await jflow.create_app("noch-aktiv")
    active = await jflow.api.request(
        "POST", f"/api/v1/apps/{app['id']}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert active.status_code == 409, active.text
    assert active.json()["code"] == "app_not_archived"

    app_id, _schema = await _archived_app_with_rows(jflow, jctx, "fremd")
    stranger = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", "u-mallory", claims=jflow.author_claims("u-mallory")
    )
    assert stranger.status_code == 404
    other_tenant = await jflow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}:erase",
        jflow.AUTHOR,
        claims={**jflow.author_claims(), "tenant": "globex"},
    )
    assert other_tenant.status_code == 404
    assert await _app_exists(jctx, app_id)
    assert place.lines() == []


def manifest_yaml(slug: str) -> str:
    """A small team app without permissions."""
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": slug, "name": slug.title(), "team": "controlling", "purpose": "x"},
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": {"reach": "team", "groups": ["controlling"]},
                "permissions": [],
            },
        },
        sort_keys=False,
    )


async def _released_and_archived(flow: Flow, slug: str) -> tuple[str, str]:
    """An archived app with one release; returns (app id, bundle digest)."""
    app = await flow.create_app(slug)
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest_yaml(slug)})
    released = await flow.request_release(app["id"])
    assert released.status_code == 201, released.text
    archived = await flow.api.request(
        "POST", f"/api/v1/apps/{app['id']}:archive", flow.AUTHOR, claims=flow.author_claims()
    )
    assert archived.status_code == 200, archived.text
    return str(app["id"]), str(released.json()["digest"])


async def test_erasing_an_app_removes_its_bundles_and_version_history(
    jflow: Flow, jctx: AppContext
) -> None:
    """No copy of a deleted app stays on disk for the next backup."""
    app_id, digest = await _released_and_archived(jflow, "entwuerfe")
    repo = jctx.git.path("acme", app_id)
    bundle = jctx.bundles.path("acme", digest)
    assert repo.is_dir()
    assert bundle.is_dir()

    erased = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert erased.status_code == 204, erased.text
    assert not repo.exists()
    assert not bundle.exists()


async def test_a_bundle_another_app_still_uses_stays(jflow: Flow, jctx: AppContext) -> None:
    """Bundles are stored by content; equal content is one directory for every user."""
    app_id, digest = await _released_and_archived(jflow, "doppelt")
    other = await jflow.create_app("andere")
    async with jctx.db.session() as session:
        session.add(
            Preview(
                tenant_id="acme",
                app_id=uuid.UUID(other["id"]),
                draft="main",
                commit_sha="0" * 40,
                digest=digest,
                manifest={},
                created_by=jflow.AUTHOR,
                expires_at=jctx.clock() + timedelta(hours=1),
            )
        )
    erased = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert erased.status_code == 204, erased.text
    assert not jctx.git.path("acme", app_id).exists()
    assert jctx.bundles.path("acme", digest).is_dir()


async def test_a_refused_erasure_keeps_the_files(
    jflow: Flow, jctx: AppContext, place: Place
) -> None:
    app_id, digest = await _released_and_archived(jflow, "bleibt")
    place.local.chmod(0o500)
    try:
        refused = await jflow.api.request(
            "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
        )
    finally:
        place.local.chmod(0o700)
    assert refused.status_code == 503, refused.text
    assert jctx.git.path("acme", app_id).is_dir()
    assert jctx.bundles.path("acme", digest).is_dir()


async def test_the_replay_removes_the_files_a_backup_brought_back(
    settings_for: SettingsFor,
    copy_database: CopyDatabase,
    jflow: Flow,
    jctx: AppContext,
    place: Place,
    clock: Clock,
    tmp_path: Path,
) -> None:
    app_id, digest = await _released_and_archived(jflow, "zurueckgeholt")
    copy = await copy_database(jctx)
    repo = jctx.git.path("acme", app_id)
    bundle = jctx.bundles.path("acme", digest)
    # The volumes come back from the same backup as the database.
    saved = tmp_path / "volumes"
    shutil.copytree(jctx.settings.git_root, saved / "git")
    shutil.copytree(jctx.settings.bundle_root, saved / "bundles")
    erased = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert erased.status_code == 204, erased.text
    for name, root in (("git", jctx.settings.git_root), ("bundles", jctx.settings.bundle_root)):
        _make_writable(root)
        shutil.rmtree(root)
        shutil.copytree(saved / name, root)
    assert repo.is_dir()
    assert bundle.is_dir()

    restored = await _restore(settings_for, copy, place, clock)
    try:
        assert await erasure.erasure_replay_command(restored, trigger="restore") == 0
        assert not repo.exists()
        assert not bundle.exists()
    finally:
        await restored.db.dispose()


def _make_writable(root: Path) -> None:
    for directory, _, _ in os.walk(root):
        Path(directory).chmod(0o755)


async def test_the_known_applied_seq_rises_only_when_the_deletion_commits(
    jflow: Flow, jctx: AppContext
) -> None:
    assert jctx.erasure is not None
    app_id, _schema = await _archived_app_with_rows(jflow, jctx, "zurueckgerollt")
    before = jctx.erasure._applied_seq()  # noqa: SLF001 - the value the start check reads
    ref = erasure.app_ref("acme", uuid.UUID(app_id))

    class AbortError(Exception):
        pass

    with pytest.raises(AbortError):
        async with jctx.db.session() as session:
            seq = await erasure.record(jctx, session, ref, sub=jflow.AUTHOR, reason="test")
            assert seq is not None
            assert jctx.erasure._applied_seq() == before  # noqa: SLF001 - not committed yet
            raise AbortError
    assert jctx.erasure._applied_seq() == before  # noqa: SLF001 - rolled back
    async with jctx.db.session() as session:
        assert await erasure.read_applied_seq(session) == before

    async with jctx.db.session() as session:
        committed = await erasure.record(jctx, session, ref, sub=jflow.AUTHOR, reason="test")
    assert jctx.erasure._applied_seq() == committed  # noqa: SLF001 - committed


async def test_a_journal_that_cannot_be_written_stops_the_deletion(
    jflow: Flow, jctx: AppContext, place: Place
) -> None:
    app_id, schema = await _archived_app_with_rows(jflow, jctx, "gesperrt")
    place.local.chmod(0o500)  # local copy not writable: the kit refuses the line
    try:
        refused = await jflow.api.request(
            "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
        )
    finally:
        place.local.chmod(0o700)
    assert refused.status_code == 503, refused.text
    assert refused.json()["code"] == "erasure_journal_unavailable"
    assert await _app_exists(jctx, app_id)
    assert await _ids(jctx, schema) == ["r1", "r2"]


# -- start check and the core's lifecycle actions ---------------------------------------------


def _mtls(settings_for: SettingsFor, database: str, tmp: Path, place: Place) -> Settings:
    for name in ("tls.crt", "tls.key", "ca.crt"):
        (tmp / name).write_text("unused: the test talks ASGI", encoding="ascii")
    return _settings(
        settings_for,
        database,
        place,
        internal_auth_mode="mtls",
        internal_secret=None,
        tls_cert_file=tmp / "tls.crt",
        tls_key_file=tmp / "tls.key",
        tls_ca_file=tmp / "ca.crt",
    )


async def test_a_restored_state_behind_the_journal_is_not_ready_until_the_core_replays(
    settings_for: SettingsFor,
    copy_database: CopyDatabase,
    flow_for: FlowFor,
    jflow: Flow,
    jctx: AppContext,
    place: Place,
    tmp_path: Path,
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=erasure.AUDIT_LOGGER)
    app_id, schema = await _archived_app_with_rows(jflow, jctx, "zurueck")
    copy = await copy_database(jctx)
    erased = await jflow.api.request(
        "POST", f"/api/v1/apps/{app_id}:erase", jflow.AUTHOR, claims=jflow.author_claims()
    )
    assert erased.status_code == 204, erased.text

    # A VM backup came back without `papaia-ctl restore`: same host, old database.
    returned = build_context(_mtls(settings_for, copy, tmp_path, place))
    returned.clock = clock
    app = create_app(context=returned)
    transport = httpx.ASGITransport(app=app)
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://cp.test") as client,
        ):
            api = flow_for(client).api
            refused = await api.request("GET", "/api/v1/apps", jflow.AUTHOR, claims={})
            assert refused.status_code == 503, refused.text
            assert refused.json()["code"] == "PK-UPSTREAM-001"
            assert refused.headers["retry-after"] == "60"
            ready = await client.get("/readyz")
            assert ready.status_code == 503
            assert ready.json() == {"status": "state_epoch_behind"}
            assert erasure.STATE_EPOCH_BEHIND_MESSAGE in caplog.text

            stranger = await client.post(
                LIFECYCLE,
                json={"action": "erasure-replay"},
                headers={CLIENT_IDENTITY_HEADER: "papaia-studio-gateway"},
            )
            assert stranger.status_code == 403
            malformed = await client.post(
                LIFECYCLE,
                json={"action": "erasure-replay", "extra": 1},
                headers={CLIENT_IDENTITY_HEADER: "papaia-lifecycle"},
            )
            assert malformed.status_code == 400

            replayed = await client.post(
                LIFECYCLE,
                json={"action": "erasure-replay"},
                headers={
                    CLIENT_IDENTITY_HEADER: "papaia-lifecycle",
                    CORRELATION_HEADER: (cid := str(uuid.uuid4())),
                },
            )
            assert replayed.status_code == 200, replayed.text
            body = replayed.json()
            assert body["module"] == "papaia-studio"
            assert body["applied"] == 1
            assert body["ready"] is True
            assert not await _app_exists(returned, app_id)
            assert await _ids(returned, schema) == []

            post = await client.post(
                LIFECYCLE,
                json={"action": "post-restore"},
                headers={CLIENT_IDENTITY_HEADER: "papaia-lifecycle"},
            )
            assert post.status_code == 200, post.text
            assert post.json()["counts"] == {}

            served = await api.request("GET", "/api/v1/apps", jflow.AUTHOR, claims={})
            assert served.status_code == 200, served.text
            assert (await client.get("/readyz")).json() == {"status": "ready"}
            audit = [r.getMessage() for r in caplog.records if r.name == erasure.AUDIT_LOGGER]
            assert any('"event":"erasure_replayed"' in m and cid in m for m in audit)
            assert any('"event":"lifecycle_request_rejected"' in m for m in audit)
    finally:
        await returned.db.dispose()


async def test_the_lifecycle_route_needs_mtls(api: Any) -> None:
    # With the shared secret there is no verified caller identity: refused.
    refused = await api.client.post(
        LIFECYCLE,
        json={"action": "erasure-replay"},
        headers={"Authorization": "Bearer " + "i" * 40, CLIENT_IDENTITY_HEADER: "papaia-lifecycle"},
    )
    assert refused.status_code == 404


# -- configuration -----------------------------------------------------------------------------


def test_the_journal_is_configured_completely_or_not_at_all(
    settings_for: SettingsFor, database: str, place: Place
) -> None:
    with pytest.raises(ValidationError, match="erasure"):
        settings_for(database, erasure_key_file=place.key)
    standalone = settings_for(database)
    assert erasure.journal_from_settings(standalone) is None
    assert erasure.journal_from_settings(_settings(settings_for, database, place))


@pytest.mark.parametrize(
    ("kind", "ref"),
    [
        ("erase", "app:acme:not-a-uuid"),
        ("erase", "row:acme:00000000000000000000000000000000:people"),
        ("erase", "row:acme:00000000000000000000000000000000:People:r1"),
        ("erase", "flow:run:1"),
        ("erase", f"list:acme:principals:{uuid.uuid4()}"),
        ("erase", "list:acme:personal_apps:r1"),
        ("erase", f"list:ACME:personal_apps:{uuid.uuid4()}"),
        ("erase_subject", f"app:acme:{uuid.uuid4()}"),
        ("delivery", f"app:acme:{uuid.uuid4()}"),
    ],
)
def test_foreign_references_are_refused(kind: str, ref: str) -> None:
    with pytest.raises(erasure.ForeignReferenceError):
        erasure.parse_ref(kind, ref)


def test_every_reference_studio_writes_is_read_again() -> None:
    """Lines written before the lists were covered stay valid beside the new ones."""
    app_id, row_id = uuid.uuid4(), uuid.uuid4()
    app = erasure.parse_ref("erase", erasure.app_ref("acme", app_id))
    assert (app.what, app.app_id) == ("app", app_id)
    row = erasure.parse_ref("erase", erasure.row_ref("acme", app_id, "people", "r1"))
    assert (row.what, row.app_id, row.table, row.key) == ("row", app_id, "people", "r1")
    for table in ("flow_run_starts", "flow_enable_requests", "personal_apps"):
        entry = erasure.parse_ref("erase", erasure.list_ref("acme", table, row_id))
        assert (entry.what, entry.tenant, entry.table) == ("list", "acme", table)
        assert (entry.app_id, entry.key) == (None, str(row_id))
    with pytest.raises(erasure.ForeignReferenceError):
        erasure.list_ref("acme", "trail_events", row_id)
