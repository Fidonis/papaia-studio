"""Requests of data subjects cover the platform's own lists, and name a reason (ADR-0100).

The lists are which Flow processes a person started and asked for, and their
favourites and recent apps. A search resolves the identifiers to subjects,
an approved erasure removes exactly the rows it found, and a restored
database loses them again.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from papaia_kit.erasure import ErasureKey
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from papaia_studio_control_plane import erasure
from papaia_studio_control_plane.app import create_app
from papaia_studio_control_plane.context import AppContext, build_context
from papaia_studio_control_plane.migrations import downgrade_to, upgrade_head
from papaia_studio_control_plane.models import (
    FlowEnableRequest,
    FlowRunStart,
    PersonalApp,
    PrincipalRecord,
    SubjectRequest,
    TrailEvent,
)
from papaia_studio_control_plane.settings import Settings

PRIVACY = {"roles": ("privacy_coordinator",)}
SEARCH = "/api/v1/subjects/search"
MINE = "/api/v1/me/data/requests"
#: Rows per list that :func:`_lists` gives each person.
COUNTS = {"flow_run_starts": 2, "flow_enable_requests": 1, "personal_apps": 2}


def _fresh(claims: dict[str, Any] | None = None) -> dict[str, Any]:
    return {**(claims or {}), "auth_time": int(time.time())}


async def _person(ctx: AppContext, sub: str, **names: str) -> None:
    async with ctx.db.session() as session:
        session.add(PrincipalRecord(tenant_id="acme", sub=sub, **names))


async def _lists(ctx: AppContext, app_id: str, sub: str) -> None:
    """Two started runs, one request to enable a process, a favourite and a recent app."""
    app, now = uuid.UUID(app_id), ctx.clock()
    async with ctx.db.session() as session:
        for n in range(2):
            session.add(
                FlowRunStart(
                    tenant_id="acme",
                    sub=sub,
                    app_id=app,
                    target="leave",
                    run_id=f"r-{sub[-6:]}-{n}",
                    started_at=now,
                )
            )
        session.add(
            FlowEnableRequest(
                tenant_id="acme",
                workflow=f"wf-{sub}",
                title="Leave",
                sub=sub,
                state="open",
                created_at=now,
            )
        )
        for kind in ("favourite", "recent"):
            session.add(PersonalApp(tenant_id="acme", sub=sub, kind=kind, app_id=app, seq=1))


async def _left(ctx: AppContext, sub: str) -> dict[str, int]:
    async with ctx.db.session() as session:
        found = {}
        for table, model in erasure.OWN_LISTS.items():
            query = select(func.count()).select_from(model).where(model.sub == sub)
            found[table] = int((await session.execute(query)).scalar_one())
        return found


async def _search(flow: Any, reference: str, *identifiers: str, kind: str = "erasure") -> Any:
    response = await flow.api.request(
        "POST",
        SEARCH,
        "u-priv1",
        claims=PRIVACY,
        json={"reference": reference, "identifiers": list(identifiers), "kind": kind},
    )
    assert response.status_code == 201, response.text
    return response


async def _act(flow: Any, request_id: str, action: str, **kwargs: Any) -> httpx.Response:
    response: httpx.Response = await flow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{request_id}:{action}",
        "u-priv2",
        claims=_fresh(PRIVACY),
        **kwargs,
    )
    return response


def _numbers(body: dict[str, Any]) -> dict[str, int]:
    return {entry["table"]: entry["entries"] for entry in body["own_lists"]}


async def _trail(ctx: AppContext) -> str:
    async with ctx.db.session() as session:
        rows = (await session.execute(select(TrailEvent.body))).scalars()
        return json.dumps(list(rows))


# -- finding ----------------------------------------------------------------------------------


@pytest.mark.parametrize("identifier", ["u-anna", "p-100", "anna@example.test", "ext-7"])
async def test_a_search_finds_the_lists_by_every_exact_identifier(
    flow: Any, ctx: AppContext, identifier: str
) -> None:
    app = await flow.create_app()
    names = {
        "person_id": "p-100",
        "user_name": "anna@example.test",
        "external_id": "ext-7",
        "display_name": "Anna Meier",
    }
    await _person(ctx, "u-anna", **names)
    await _person(ctx, "u-ben", display_name="Ben Huber")
    await _lists(ctx, app["id"], "u-anna")
    await _lists(ctx, app["id"], "u-ben")

    found = await _search(flow, "DSR-1", identifier)
    assert _numbers(found.json()) == COUNTS
    assert found.json()["matched_accounts"] == 1
    # The coordinators read how many, never which rows or whose.
    detail = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{found.json()['id']}", "u-priv2", claims=PRIVACY
    )
    assert _numbers(detail.json()) == COUNTS
    async with ctx.db.session() as session:
        row = (await session.execute(select(SubjectRequest))).scalar_one()
        ids = [row_id for entry in row.own_lists for row_id in entry["ids"]]
    assert len(ids) == sum(COUNTS.values())
    trail = await _trail(ctx)
    for private in (*ids, "anna@example.test", "p-100", "ext-7"):
        assert private not in found.text and private not in detail.text and private not in trail


async def test_a_display_name_and_an_unknown_identifier_find_no_list(
    flow: Any, ctx: AppContext
) -> None:
    app = await flow.create_app()
    await _person(ctx, "u-anna", display_name="Anna Meier", user_name="anna@example.test")
    await _lists(ctx, app["id"], "u-anna")
    for n, identifier in enumerate(("Anna Meier", "nobody@example.test", "anna@example", "u-ann")):
        found = await _search(flow, f"DSR-{n}", identifier)
        assert found.json()["own_lists"] == []
        # The coordinators learn that nobody was recognised, before one of them decides.
        assert found.json()["matched_accounts"] == 0
        assert (await _act(flow, found.json()["id"], "approve-erasure")).status_code == 200
    assert await _left(ctx, "u-anna") == COUNTS


async def test_without_a_directory_only_the_principal_id_finds_the_lists(
    flow: Any, ctx: AppContext
) -> None:
    """A sign-in records no e-mail address: the search says so instead of "nothing found"."""
    app = await flow.create_app()
    signed_in = await flow.api.request(
        "GET", "/api/v1/me/data", "u-anna", claims=_fresh({"person_id": "idp-1"})
    )
    assert signed_in.status_code == 200, signed_in.text
    await _lists(ctx, app["id"], "u-anna")
    by_mail = await _search(flow, "DSR-1", "anna@example.test")
    detail = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{by_mail.json()['id']}", "u-priv2", claims=PRIVACY
    )
    assert (detail.json()["own_lists"], detail.json()["matched_accounts"]) == ([], 0)
    by_id = await _search(flow, "DSR-2", "anna@example.test", "u-anna")
    assert _numbers(by_id.json()) == COUNTS
    assert by_id.json()["matched_accounts"] == 1


async def test_lists_without_an_account_are_found_by_the_principal_id(
    flow: Any, ctx: AppContext
) -> None:
    app = await flow.create_app()
    await _lists(ctx, app["id"], "u-gone")
    found = await _search(flow, "DSR-1", "u-gone")
    assert _numbers(found.json()) == COUNTS
    assert found.json()["matched_accounts"] == 1


async def test_another_tenants_person_is_not_found(flow: Any, ctx: AppContext) -> None:
    async with ctx.db.session() as session:
        session.add(PrincipalRecord(tenant_id="other", sub="u-foreign", user_name="x@example.test"))
    found = await _search(flow, "DSR-1", "x@example.test")
    assert found.json()["own_lists"] == []


# -- copy and erasure -------------------------------------------------------------------------


async def test_the_copy_contains_the_lists_without_a_subject(flow: Any, ctx: AppContext) -> None:
    app = await flow.create_app()
    await _person(ctx, "u-anna", user_name="anna@example.test")
    await _lists(ctx, app["id"], "u-anna")
    found = await _search(flow, "DSR-1", "anna@example.test", kind="access")
    ident = found.json()["id"]
    assert (await _act(flow, ident, "approve-export")).status_code == 200
    copy = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{ident}/export", "u-priv1", claims=PRIVACY
    )
    assert copy.status_code == 200, copy.text
    tables = {t["table"]: t for t in copy.json()}
    # Beside the lists the copy holds what the platform keeps about the account itself.
    assert {name: len(t["rows"]) for name, t in tables.items()} == {**COUNTS, "profile": 1}
    assert {t["app"] for t in tables.values()} == {"papaia Studio"}
    assert {t["data_class"] for t in tables.values()} == {"personal"}
    assert tables["flow_run_starts"]["rows"][0]["target"] == "leave"
    assert tables["flow_enable_requests"]["rows"][0]["title"] == "Leave"
    assert [r["kind"] for r in tables["personal_apps"]["rows"]] == ["favourite", "recent"]
    assert '"sub"' not in copy.text


async def test_an_approved_erasure_removes_the_lists_of_the_person_only(
    flow: Any, ctx: AppContext
) -> None:
    app = await flow.create_app()
    other = await flow.create_app("second-app")
    await _person(ctx, "u-anna", user_name="anna@example.test")
    await _lists(ctx, app["id"], "u-anna")
    await _lists(ctx, app["id"], "u-ben")
    found = await _search(flow, "DSR-1", "anna@example.test")
    # Started after the search: nobody has decided about it.
    async with ctx.db.session() as session:
        session.add(
            PersonalApp(
                tenant_id="acme",
                sub="u-anna",
                kind="favourite",
                app_id=uuid.UUID(other["id"]),
                seq=2,
            )
        )
    approved = await _act(flow, found.json()["id"], "approve-erasure")
    assert approved.status_code == 200, approved.text
    assert await _left(ctx, "u-anna") == {
        "flow_run_starts": 0,
        "flow_enable_requests": 0,
        "personal_apps": 1,
    }
    assert await _left(ctx, "u-ben") == COUNTS
    assert "u-anna" not in await _trail(ctx)


async def test_a_person_who_asks_is_known_without_a_search(flow: Any, ctx: AppContext) -> None:
    app = await flow.create_app()
    await _lists(ctx, app["id"], "u-anna")
    created = await flow.api.request(
        "POST", MINE, "u-anna", claims=_fresh(), json={"kind": "erasure"}
    )
    assert created.status_code == 201, created.text
    ident = created.json()["id"]
    detail = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{ident}", "u-priv2", claims=PRIVACY
    )
    assert _numbers(detail.json()) == COUNTS
    assert (await _act(flow, ident, "approve")).status_code == 200
    assert await _left(ctx, "u-anna") == dict.fromkeys(COUNTS, 0)
    mine = await flow.api.request("GET", "/api/v1/me/data", "u-anna")
    assert mine.json()["started_workflows"] == mine.json()["workflow_requests"] == 0


async def test_reapplying_the_journal_covers_the_lists(flow: Any, ctx: AppContext) -> None:
    app = await flow.create_app()
    await _person(ctx, "u-anna", user_name="anna@example.test")
    await _lists(ctx, app["id"], "u-anna")
    found = await _search(flow, "DSR-1", "anna@example.test")
    async with ctx.db.session() as session:
        before = [
            {c.name: getattr(row, c.name) for c in model.__table__.columns}
            for model in erasure.OWN_LISTS.values()
            for row in (await session.execute(select(model).where(model.sub == "u-anna"))).scalars()
        ]
    assert (await _act(flow, found.json()["id"], "approve-erasure")).status_code == 200
    # The rows of a backup come back with their ids; one the person made since stays.
    async with ctx.db.session() as session:
        for values in before:
            model = next(
                m
                for m in erasure.OWN_LISTS.values()
                if set(m.__table__.columns.keys()) == {*values}
            )
            session.add(model(**values))
        session.add(
            FlowRunStart(
                tenant_id="acme",
                sub="u-anna",
                app_id=uuid.UUID(app["id"]),
                target="leave",
                run_id="r-later",
                started_at=ctx.clock(),
            )
        )
    path = "/api/v1/subjects/journal:reapply"
    first = await flow.api.request("POST", path, "u-priv1", claims=PRIVACY)
    assert first.json() == {"rows_deleted": sum(COUNTS.values())}
    again = await flow.api.request("POST", path, "u-priv1", claims=PRIVACY)
    assert again.json() == {"rows_deleted": 0}
    left = await _left(ctx, "u-anna")
    assert left == {"flow_run_starts": 1, "flow_enable_requests": 0, "personal_apps": 0}


# -- a restored backup ------------------------------------------------------------------------


async def test_a_restored_database_loses_the_lists_again(
    settings_for: Callable[..., Settings],
    copy_database: Callable[[AppContext], Awaitable[str]],
    flow_for: Callable[[httpx.AsyncClient], Any],
    database: str,
    tmp_path: Path,
    clock: Any,
) -> None:
    key, target = tmp_path / "erasure-hmac", tmp_path / "target"
    key.write_text(secrets.token_hex(32) + "\n", encoding="ascii")
    key.chmod(0o600)
    target.mkdir()

    def installation(name: str, local: str) -> AppContext:
        (tmp_path / local).mkdir()
        context = build_context(
            settings_for(
                name,
                erasure_key_file=key,
                erasure_target_dir=target,
                erasure_local_dir=tmp_path / local,
            )
        )
        context.clock = clock
        return context

    ctx = installation(database, "local-0")
    app = create_app(context=ctx)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://cp.test") as client,
    ):
        flow = flow_for(client)
        created = await flow.create_app()
        await _person(ctx, "u-anna", user_name="anna@example.test")
        await _lists(ctx, created["id"], "u-anna")
        await _lists(ctx, created["id"], "u-ben")
        backup = await copy_database(ctx)
        found = await _search(flow, "DSR-1", "anna@example.test")
        assert (await _act(flow, found.json()["id"], "approve-erasure")).status_code == 200

    lines = [
        json.loads(line)
        for line in (target / "papaia-studio.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    refs = [line["object_ref"].rsplit(":", 1)[0] for line in lines]
    assert {ref: refs.count(ref) for ref in refs} == {
        f"list:acme:{table}": count for table, count in COUNTS.items()
    }
    assert "anna" not in json.dumps(lines)
    owner = f"subject-request:{found.json()['id']}"
    assert all(ErasureKey.from_file(key).matches(owner, line["subject_ref"]) for line in lines)

    restored = installation(backup, "local-1")
    try:
        assert await _left(restored, "u-anna") == COUNTS  # the backup brought them back
        assert await erasure.erasure_replay_command(restored, trigger="restore") == 0
        assert await _left(restored, "u-anna") == dict.fromkeys(COUNTS, 0)
        assert await _left(restored, "u-ben") == COUNTS
        assert await erasure.erasure_replay_command(restored, trigger="restore") == 0
    finally:
        await restored.db.dispose()
        await ctx.db.dispose()


# -- the reason of a decision -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "action", "body"),
    [
        ("rectification", "close", {"outcome": "rejected", "reason": " The date is right. "}),
        ("access", "reject", {"reason": "The date is right."}),
        ("erasure", "reject", {"reason": "The date is right."}),
    ],
)
async def test_only_the_person_reads_the_reason(
    flow: Any, ctx: AppContext, kind: str, action: str, body: dict[str, Any]
) -> None:
    created = await flow.api.request(
        "POST", MINE, "u-anna", claims=_fresh(), json={"kind": kind, "note": "Wrong date"}
    )
    assert created.status_code == 201, created.text
    assert created.json()["answer"] is None
    closed = await _act(flow, created.json()["id"], action, json=body)
    assert closed.status_code == 200, closed.text

    for path in (MINE, "/api/v1/me/data"):
        mine = (await flow.api.request("GET", path, "u-anna")).json()
        (request,) = mine if isinstance(mine, list) else mine["requests"]
        assert request["answer"] == "The date is right."
    others = [
        await flow.api.request("GET", MINE, "u-ben"),
        await flow.api.request("GET", "/api/v1/subjects/requests", "u-priv1", claims=PRIVACY),
        await flow.api.request(
            "GET",
            f"/api/v1/subjects/requests/{created.json()['id']}",
            "u-priv1",
            claims=PRIVACY,
        ),
        await flow.api.request("GET", "/api/v1/trail", "u-aud", claims={"roles": ("auditor",)}),
        closed,
    ]
    for response in others:
        assert response.status_code == 200, response.text
        assert "The date is right" not in response.text
    assert "The date is right" not in await _trail(ctx)
    assert '"reason_given": true' in await _trail(ctx)


async def test_a_rejection_without_a_reason_shows_none(flow: Any) -> None:
    created = await flow.api.request(
        "POST", MINE, "u-anna", claims=_fresh(), json={"kind": "access"}
    )
    assert (await _act(flow, created.json()["id"], "reject")).status_code == 200
    (request,) = (await flow.api.request("GET", MINE, "u-anna")).json()
    assert (request["status"], request["answer"]) == ("rejected", None)


# -- migration --------------------------------------------------------------------------------


async def test_the_migration_keeps_old_requests_and_goes_back(
    flow: Any, settings: Settings
) -> None:
    ident = uuid.uuid4()
    engine = create_async_engine(settings.database_url.get_secret_value(), poolclass=NullPool)

    async def rows() -> list[dict[str, Any]]:
        async with engine.connect() as conn:
            found = await conn.execute(text("SELECT * FROM subject_requests"))
            return [dict(row) for row in found.mappings()]

    try:
        await asyncio.to_thread(downgrade_to, settings, "0035")
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO subject_requests (id, tenant_id, reference, kind, status, nonce,"
                    " identifiers_ciphertext, results, created_by, origin, subject_sub, created_at)"
                    " VALUES (:id, 'acme', 'self-old', 'access', 'rejected', 'n', 'c', '[]',"
                    " 'u-anna', 'self', 'u-anna', now())"
                ),
                {"id": ident},
            )
        before = await rows()
        await asyncio.to_thread(upgrade_head, settings)
        (after,) = await rows()
        assert (after.pop("answer"), after.pop("own_lists")) == (None, [])
        assert after.pop("matched_accounts") is None
        assert [after] == before
        mine = await flow.api.request("GET", MINE, "u-anna")
        assert [(r["status"], r["answer"]) for r in mine.json()] == [("rejected", None)]
        await asyncio.to_thread(downgrade_to, settings, "0035")
        assert await rows() == before
        await asyncio.to_thread(upgrade_head, settings)
    finally:
        await engine.dispose()
