"""Hash-chained governance trail: verification, tamper detection, pseudonyms, export."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType

AUDITOR = {"roles": ("auditor",)}


async def _append(ctx: AppContext, count: int, tenant: str = "acme") -> None:
    async with ctx.db.session() as session:
        for index in range(count):
            await ctx.trail.append(
                session,
                tenant=tenant,
                event_type=TrailEventType.APP_UPDATED,
                actor_sub="u-alice",
                now=ctx.clock(),
                subject={"n": index},
            )


async def test_chain_verifies_and_hides_identities(api: Any, ctx: AppContext) -> None:
    await _append(ctx, 5)
    response = await api.request("GET", "/api/v1/trail:verify", "u-audit", claims=AUDITOR)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body == {**body, "ok": True, "checked": 5, "first_invalid_seq": None, "last_seq": 5}
    page = await api.request("GET", "/api/v1/trail?limit=2", "u-audit", claims=AUDITOR)
    assert page.status_code == 200, page.text
    items = page.json()["items"]
    assert len(items) == 2 and page.json()["next_after_seq"] == 2
    assert "u-alice" not in page.text  # actors are pseudonymous


async def test_trail_rows_are_append_only(ctx: AppContext) -> None:
    await _append(ctx, 1)
    with pytest.raises(DBAPIError, match="append-only"):
        async with ctx.db.session() as session:
            await session.execute(text("UPDATE trail_events SET event_type = 'x'"))
    with pytest.raises(DBAPIError, match="append-only"):
        async with ctx.db.session() as session:
            await session.execute(text("DELETE FROM trail_events"))


async def test_tampering_is_detected(api: Any, ctx: AppContext) -> None:
    await _append(ctx, 4)
    # Simulate an attacker with table-owner rights who disables the trigger.
    async with ctx.db.session() as session:
        await session.execute(
            text("ALTER TABLE trail_events DISABLE TRIGGER trail_events_append_only")
        )
        await session.execute(
            text(
                "UPDATE trail_events SET body = jsonb_set(body, '{data}', '{\"forged\": true}') "
                "WHERE seq = 3"
            )
        )
    response = await api.request("GET", "/api/v1/trail:verify", "u-audit", claims=AUDITOR)
    assert response.json()["ok"] is False
    assert response.json()["first_invalid_seq"] == 3


async def test_verification_from_anchor(api: Any, ctx: AppContext, clock: Any) -> None:
    from datetime import timedelta  # noqa: PLC0415

    await _append(ctx, 3)
    async with ctx.db.session() as session:
        anchor = await ctx.trail.anchor_day(session, "acme", clock.now.date())
    assert anchor is not None and anchor.seq == 3
    clock.now += timedelta(days=1)
    await _append(ctx, 2)
    response = await api.request(
        "GET", "/api/v1/trail:verify?from_anchor=true", "u-audit", claims=AUDITOR
    )
    assert response.json()["ok"] is True and response.json()["checked"] == 2


async def test_export_is_verifiable_offline(api: Any, ctx: AppContext) -> None:
    from papaia_studio_core.trail import GENESIS_HASH, compute_event_hash  # noqa: PLC0415

    await _append(ctx, 3)
    response = await api.request("GET", "/api/v1/trail/export", "u-audit", claims=AUDITOR)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    lines = [json.loads(line) for line in response.text.splitlines()]
    # The export itself is recorded first, so it is part of what it exports.
    assert [line["seq"] for line in lines] == [1, 2, 3, 4]
    assert lines[-1]["body"]["type"] == "trail.exported"
    previous = GENESIS_HASH
    for line in lines:
        assert line["prev_hash"] == previous
        assert compute_event_hash(previous, line["body"]) == line["hash"]
        previous = line["hash"]


async def test_reidentification_needs_breakglass_and_notifies(api: Any, ctx: AppContext) -> None:
    pseudonym = ctx.trail.pseudonym("acme", "u-alice")
    await _append(ctx, 1)
    body = {
        "pseudonyms": [pseudonym],
        "incident_reference": "INC-2026-17",
        "justification": "Suspected misuse of an export scope",
    }
    denied = await api.request(
        "POST", "/api/v1/trail:reidentify", "u-audit", claims=AUDITOR, json=body
    )
    assert denied.status_code == 403
    allowed = await api.request(
        "POST",
        "/api/v1/trail:reidentify",
        "u-iso",
        claims={"roles": ("iso_breakglass",)},
        json=body,
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json() == {pseudonym: "u-alice"}
    dpo = await api.request(
        "GET", "/api/v1/notifications", "u-dpo", claims={"roles": ("dpo_reader",)}
    )
    assert any(n["kind"] == "breakglass.reidentification" for n in dpo.json()["items"]), dpo.text


async def test_trail_newest_first_with_app_and_actor_filters(api: Any, ctx: AppContext) -> None:
    await _append(ctx, 3)
    app_id = "6f1d2c1e-8a64-4c0e-9d7b-3f1a2b3c4d5e"
    async with ctx.db.session() as session:
        await ctx.trail.append(
            session,
            tenant="acme",
            event_type=TrailEventType.APP_UPDATED,
            actor_sub="u-bob",
            now=ctx.clock(),
            subject={"app_id": app_id},
        )
    newest = await api.request("GET", "/api/v1/trail?order=desc&limit=2", "u-audit", claims=AUDITOR)
    assert newest.status_code == 200, newest.text
    assert [e["seq"] for e in newest.json()["items"]] == [4, 3]
    assert newest.json()["next_before_seq"] == 3 and newest.json()["next_after_seq"] is None
    first = newest.json()["items"][0]
    assert first["app_id"] == app_id and first["app_name"] is None  # no such app in the tenant
    rest = await api.request(
        "GET", "/api/v1/trail?order=desc&before_seq=3", "u-audit", claims=AUDITOR
    )
    assert [e["seq"] for e in rest.json()["items"]] == [2, 1]
    by_app = await api.request("GET", f"/api/v1/trail?app_id={app_id}", "u-audit", claims=AUDITOR)
    assert [e["seq"] for e in by_app.json()["items"]] == [4]
    bob = ctx.trail.pseudonym("acme", "u-bob")
    by_actor = await api.request(
        "GET", "/api/v1/trail", "u-audit", claims=AUDITOR, params={"actor": bob}
    )
    assert [e["seq"] for e in by_actor.json()["items"]] == [4]


async def test_trail_requires_reader_role(api: Any) -> None:
    response = await api.request("GET", "/api/v1/trail", "u-alice")
    assert response.status_code == 403
