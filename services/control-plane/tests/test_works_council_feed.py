"""Works-council feed with objection period (M8, ADR-0040).

The 0.1 page listed apps and a computed deadline, but nothing happened at the
deadline or on objection. These tests show that an item now holds promotion
until the deadline (or until an objection is resolved by the works council),
that an objection freezes a live app in ``live_during_period`` mode, and that
earlier consent carries over when a release changes nothing relevant.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import yaml
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import App, Notification, Release, Review, TrailEvent
from papaia_studio_control_plane.services.apps import continue_held
from papaia_studio_control_plane.services.works_council import deadline_for

TEAM = "controlling"
HR = {"roles": ("connector_admin",)}
COUNCIL = {"roles": ("works_council",)}
READER = {"roles": ("works_council_reader",)}
ADMIN = "u-admin"


def _manifest(slug: str, purpose: str, *, reach: str = "team") -> str:
    visibility: dict[str, Any] = {"reach": reach}
    if reach == "team":
        visibility["groups"] = [TEAM]
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {
                "slug": slug,
                "name": slug.title(),
                "team": TEAM,
                "purpose": "Absence statistics",
                "purpose_category": purpose,
                "retention_days": 30,
            },
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": visibility,
                "permissions": [{"kind": "view", "view": "absence-stats"}],
            },
        }
    )


async def _setup(flow: Any, ctx: AppContext, mode: str = "hold_until_deadline") -> None:
    preset = "codetermined"
    ctx.settings = ctx.settings.model_copy(update={"default_preset": preset})
    if mode != "hold_until_deadline":
        from papaia_studio_core.presets import load_preset  # noqa: PLC0415

        base = load_preset(preset)
        changed = base.model_copy(
            update={"works_council": base.works_council.model_copy(update={"feed_mode": mode})}
        )
        import papaia_studio_control_plane.services.apps as apps_module  # noqa: PLC0415

        original = apps_module.active_preset  # type: ignore[attr-defined]

        async def patched(*args: Any, **kwargs: Any) -> Any:
            await original(*args, **kwargs)
            return changed

        # The release flow reads the preset here; the mode is copied onto the item.
        apps_module.active_preset = patched  # type: ignore[attr-defined]
        flow.restore = lambda: setattr(apps_module, "active_preset", original)
    flow.ctx = ctx
    await flow.touch(ADMIN, roles=("connector_admin",))
    source = await flow.api.create_catalog_entry(
        "/api/v1/data-sources/hris",
        ADMIN,
        HR,
        {"name": "hris", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_HR"},
    )
    assert source.status_code == 200, source.text
    view = await flow.api.create_catalog_entry(
        "/api/v1/views/absence-stats",
        ADMIN,
        HR,
        {
            "name": "absence-stats",
            "source": "hris",
            "query": "SELECT team, count(*) AS n FROM absences GROUP BY team",
            "columns": ["team", "n"],
            "data_class": "employee",
            "owner": ADMIN,
            "purpose": "Absence statistics per team",
            "aggregating": True,
            "k_min": 10,
        },
    )
    assert view.status_code == 200, view.text


async def _release(flow: Any, slug: str, purpose: str, app_id: str | None = None, **kw: Any) -> Any:
    if app_id is None:
        app = await flow.create_app(slug)
        app_id = str(app["id"])
        await flow.set_owners(app_id)
    await flow.commit(app_id, {"papaia-studio.yaml": _manifest(slug, purpose, **kw)})
    response = await flow.request_release(app_id)
    assert response.status_code == 201, response.text
    return app_id, response.json()


async def _approve(ctx: AppContext, release_id: str) -> None:
    """Close the review as the review flow does, then continue like an approval."""
    async with ctx.db.session() as session:
        release = (
            await session.execute(select(Release).where(Release.id == uuid.UUID(release_id)))
        ).scalar_one()
        for review in (
            await session.execute(select(Review).where(Review.release_id == release.id))
        ).scalars():
            review.status = "approved"
        release.status = "approved"
        release.reviewed = True
        await continue_held(ctx, session, release, ctx.clock())


async def _current(ctx: AppContext, app_id: str) -> tuple[uuid.UUID | None, str, list[str]]:
    async with ctx.db.session() as session:
        app = (await session.execute(select(App).where(App.id == uuid.UUID(app_id)))).scalar_one()
        return app.current_release_id, app.state, list(app.freeze_reasons or [])


async def _feed(flow: Any, claims: dict[str, Any] = COUNCIL, **params: Any) -> list[Any]:
    response = await flow.api.request(
        "GET", "/api/v1/works-council/feed", "u-wc", claims=claims, params=params
    )
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def _act(
    flow: Any,
    item_id: str,
    action: str,
    body: dict[str, Any],
    sub: str = "u-wc",
    claims: dict[str, Any] = COUNCIL,
) -> Any:
    # Step-up compares the sign-in time with the (moved) control-plane clock.
    fresh = {**claims, "auth_time": int(flow.ctx.clock.now.timestamp())}
    return await flow.api.request(
        "POST", f"/api/v1/works-council/feed/{item_id}:{action}", sub, claims=fresh, json=body
    )


async def _types(ctx: AppContext) -> list[str]:
    async with ctx.db.session() as session:
        return list((await session.execute(select(TrailEvent.event_type))).scalars())


async def test_hold_until_deadline_then_deemed_consent(flow: Any, ctx: AppContext) -> None:
    await _setup(flow, ctx)
    app_id, release = await _release(flow, "absences", "absence_statistics_aggregated")
    [item] = await _feed(flow)
    assert item["status"] == "open" and item["category"] == "allowed"
    assert item["summary"]["classes"] == ["employee"]
    assert item["summary"]["aggregating_only"] is True and item["summary"]["k_min"] == 10
    assert item["can_object"] is True and item["days_left"] == 21
    assert (await _feed(flow, READER))[0]["can_object"] is False
    await _approve(ctx, release["id"])
    assert (await _current(ctx, app_id))[0] is None  # held although approved
    promote = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/releases/{release['id']}:promote",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert promote.status_code == 409
    assert promote.json()["code"] == "works_council_pending"
    # Two days before the deadline the works council is reminded, once.
    ctx.clock.now = ctx.clock.now + timedelta(days=20)  # type: ignore[attr-defined]
    await _run(ctx)
    await _run(ctx)
    ctx.clock.now = ctx.clock.now + timedelta(days=2)  # type: ignore[attr-defined]
    assert await _run(ctx) == 1
    current, state, _ = await _current(ctx, app_id)
    assert str(current) == release["id"] and state == "released"
    assert (await _feed(flow, status="deemed_consented"))[0]["id"] == item["id"]
    assert "wc.deemed_consent" in await _types(ctx)
    async with ctx.db.session() as session:
        kinds = list((await session.execute(select(Notification.kind))).scalars())
    assert kinds.count("wc.deadline_near") == 1
    assert "wc.item_published" in kinds


async def _run(ctx: AppContext) -> int:
    from papaia_studio_control_plane.services.works_council_flow import (  # noqa: PLC0415
        run_deadlines,
    )

    async with ctx.db.session() as session:
        return await run_deadlines(ctx, session, ctx.clock())


async def test_objection_holds_until_the_works_council_resolves(flow: Any, ctx: AppContext) -> None:
    await _setup(flow, ctx)
    app_id, release = await _release(flow, "absences", "absence_statistics_aggregated")
    [item] = await _feed(flow)
    reader = await _act(flow, item["id"], "object", {"reason": "Not agreed with us"}, claims=READER)
    assert reader.status_code == 403
    short = await _act(flow, item["id"], "object", {"reason": "no"})
    assert short.status_code == 422
    objected = await _act(flow, item["id"], "object", {"reason": "Not agreed with us yet"})
    assert objected.status_code == 200, objected.text
    assert objected.json()["status"] == "objected"
    assert objected.json()["objections"][0]["reason"] == "Not agreed with us yet"
    assert "raised_by" not in objected.json()["objections"][0]
    await _approve(ctx, release["id"])
    promote = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/releases/{release['id']}:promote",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert promote.json()["code"] == "works_council_objection"
    # The deadline passes: the objection still holds, new objections are refused.
    ctx.clock.now = ctx.clock.now + timedelta(days=30)  # type: ignore[attr-defined]
    assert await _run(ctx) == 0
    assert (await _current(ctx, app_id))[0] is None
    late = await _act(flow, item["id"], "object", {"reason": "Another objection"})
    assert late.status_code == 409 and late.json()["code"] == "objection_period_over"
    withdrawn = await _act(flow, item["id"], "withdraw-objection", {"note": "Agreed in meeting"})
    assert withdrawn.json()["status"] == "deemed_consented"
    assert str((await _current(ctx, app_id))[0]) == release["id"]
    again = await _act(flow, item["id"], "withdraw-objection", {})
    assert again.status_code == 409
    detail = await flow.api.request(
        "GET", f"/api/v1/works-council/feed/{item['id']}", "u-wc", claims=READER
    )
    assert detail.json()["objections"][0]["withdrawn_at"] is not None
    events = await _types(ctx)
    assert {"wc.item_published", "wc.objection_raised", "wc.objection_withdrawn"} <= set(events)


async def test_live_mode_objection_freezes_and_agreement_lifts(flow: Any, ctx: AppContext) -> None:
    await _setup(flow, ctx, mode="live_during_period")
    try:
        app_id, release = await _release(flow, "absences", "absence_statistics_aggregated")
        await _approve(ctx, release["id"])
        assert str((await _current(ctx, app_id))[0]) == release["id"]  # live during the period
        [item] = await _feed(flow)
        await _act(flow, item["id"], "object", {"reason": "Please stop this for now"})
        _, state, reasons = await _current(ctx, app_id)
        assert state == "frozen" and reasons == ["works_council_objection"]
        bad = await _act(flow, item["id"], "record-agreement", {"agreement_ref": "x"})
        assert bad.status_code == 422
        agreed = await _act(
            flow, item["id"], "record-agreement", {"agreement_ref": "BV-2026-07", "note": "ok"}
        )
        assert agreed.json()["status"] == "agreed"
        assert agreed.json()["agreement_ref"] == "BV-2026-07"
        _, state, reasons = await _current(ctx, app_id)
        assert state == "released" and reasons == []
        twice = await _act(flow, item["id"], "record-agreement", {"agreement_ref": "BV-2"})
        assert twice.status_code == 409
        # Consent carries over to a release that changes nothing relevant.
        _, second = await _release(flow, "absences", "absence_statistics_aggregated", app_id=app_id)
        items = await _feed(flow)
        latest = next(i for i in items if i["id"] != item["id"])
        assert latest["status"] == "agreed" and latest["carried_from"] == item["id"]
        # ... but not when the reach changes.
        await _release(
            flow, "absences", "absence_statistics_aggregated", app_id=app_id, reach="org"
        )
        statuses = sorted(i["status"] for i in await _feed(flow))
        assert statuses == ["agreed", "agreed", "open"]
    finally:
        flow.restore()


async def test_case_by_case_waits_for_the_review_and_disabled_means_nothing(
    flow: Any, ctx: AppContext
) -> None:
    await _setup(flow, ctx)
    _, release = await _release(flow, "planning", "workforce_planning")
    [item] = await _feed(flow, status="awaiting_decision")
    assert item["category"] == "case_by_case" and item["objection_deadline"] is None
    async with ctx.db.session() as session:
        review = (
            await session.execute(
                select(Review).where(Review.release_id == uuid.UUID(release["id"]))
            )
        ).scalar_one()
        assert "works_council" in review.required_roles
    # The deprecated compatibility view still answers.
    old = await flow.api.request("GET", "/api/v1/compliance/works-council", "u-wc", claims=READER)
    assert old.status_code == 200
    denied = await flow.api.request(
        "GET", "/api/v1/works-council/feed", flow.AUTHOR, claims=flow.author_claims()
    )
    assert denied.status_code == 403
    missing = await flow.api.request(
        "GET", f"/api/v1/works-council/feed/{uuid.uuid4()}", "u-wc", claims=READER
    )
    assert missing.status_code == 404


def test_deadline_is_end_of_day() -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    end = deadline_for(datetime(2026, 3, 1, 8, 0, tzinfo=UTC), 14)
    assert end == datetime(2026, 3, 15, 23, 59, 59, tzinfo=UTC)


# -- third review round ----------------------------------------------------------------


async def test_republishing_does_not_reset_an_objection(flow: Any, ctx: AppContext) -> None:
    """RT-03 (a): objection on v1, v2 published, v2's deadline passes: v2 stays held."""
    await _setup(flow, ctx)
    app_id, first = await _release(flow, "absences", "absence_statistics_aggregated")
    [item] = await _feed(flow)
    objected = await _act(flow, item["id"], "object", {"reason": "Not agreed with us yet"})
    assert objected.status_code == 200, objected.text
    await _approve(ctx, first["id"])
    _, second = await _release(flow, "absences", "absence_statistics_aggregated", app_id=app_id)
    await _approve(ctx, second["id"])
    ctx.clock.now = ctx.clock.now + timedelta(days=30)  # type: ignore[attr-defined]
    await _run(ctx)
    statuses = {i["release_number"]: i["status"] for i in await _feed(flow)}
    assert statuses == {first["number"]: "objected", second["number"]: "deemed_consented"}
    assert (await _current(ctx, app_id))[0] is None  # still nothing live
    promote = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/releases/{second['id']}:promote",
        flow.AUTHOR,
        claims={**flow.author_claims(), "auth_time": int(ctx.clock.now.timestamp())},  # type: ignore[attr-defined]
    )
    assert promote.json()["code"] == "works_council_objection"
    # Only the works council lifts it; then the newest approved release goes live.
    withdrawn = await _act(flow, item["id"], "withdraw-objection", {"note": "Agreed now"})
    assert withdrawn.status_code == 200, withdrawn.text
    assert str((await _current(ctx, app_id))[0]) == second["id"]


async def test_consent_on_a_later_release_keeps_the_freeze(flow: Any, ctx: AppContext) -> None:
    """RT-03 (b): live mode, deemed consent on v2 does not lift v1's objection freeze."""
    await _setup(flow, ctx, mode="live_during_period")
    try:
        app_id, first = await _release(flow, "absences", "absence_statistics_aggregated")
        await _approve(ctx, first["id"])
        assert str((await _current(ctx, app_id))[0]) == first["id"]
        # v2 changes the reach, so it needs its own decision and gets its own item.
        _, second = await _release(
            flow, "absences", "absence_statistics_aggregated", app_id=app_id, reach="org"
        )
        items = await _feed(flow)
        first_item = next(i for i in items if i["release_number"] == first["number"])
        await _act(flow, first_item["id"], "object", {"reason": "Please stop this for now"})
        _, state, reasons = await _current(ctx, app_id)
        assert state == "frozen" and reasons == ["works_council_objection"]
        await _approve(ctx, second["id"])
        ctx.clock.now = ctx.clock.now + timedelta(days=30)  # type: ignore[attr-defined]
        await _run(ctx)
        current, state, reasons = await _current(ctx, app_id)
        assert state == "frozen" and reasons == ["works_council_objection"]
        assert str(current) == first["id"]
    finally:
        flow.restore()


async def test_a_member_withdraws_only_their_own_objection(flow: Any, ctx: AppContext) -> None:
    """RT-16: one member cannot silently lift a colleague's objection."""
    await _setup(flow, ctx)
    app_id, release = await _release(flow, "absences", "absence_statistics_aggregated")
    [item] = await _feed(flow)
    await _act(flow, item["id"], "object", {"reason": "Objection of member one"}, sub="u-wc")
    await _act(flow, item["id"], "object", {"reason": "Objection of member two"}, sub="u-wc2")
    await _approve(ctx, release["id"])
    # A member without an objection of their own cannot withdraw anything alone.
    third = await _act(flow, item["id"], "withdraw-objection", {}, sub="u-wc3")
    assert third.status_code == 409 and third.json()["code"] == "objection_not_own"
    own = await _act(flow, item["id"], "withdraw-objection", {"note": "mine"}, sub="u-wc")
    assert own.status_code == 200, own.text
    assert own.json()["status"] == "objected"  # the colleague's objection stands
    flags = [(o["is_own"], o["withdrawn_at"] is None) for o in own.json()["objections"]]
    assert sorted(flags) == [(False, True), (True, False)]
    ctx.clock.now = ctx.clock.now + timedelta(days=30)  # type: ignore[attr-defined]
    await _run(ctx)
    assert (await _current(ctx, app_id))[0] is None
    short = await _act(flow, item["id"], "withdraw-objection", {"resolution_ref": "x"}, sub="u-wc3")
    assert short.status_code == 422
    body = await _act(
        flow,
        item["id"],
        "withdraw-objection",
        {"note": "Plenary decision", "resolution_ref": "BR-Beschluss 2026-11-14/3"},
        sub="u-wc3",
    )
    assert body.status_code == 200, body.text
    assert body.json()["status"] == "deemed_consented"
    assert str((await _current(ctx, app_id))[0]) == release["id"]


async def test_feed_names_purpose_sources_and_mode(flow: Any, ctx: AppContext) -> None:
    """UI-08, UI-16: the feed says what the app is for and which sources it reads."""
    await _setup(flow, ctx)
    await _release(flow, "absences", "absence_statistics_aggregated")
    [item] = await _feed(flow)
    assert item["purpose"] == "Absence statistics"
    assert item["feed_mode"] == "hold_until_deadline"
    assert "feed_mode" not in item["summary"] and "purpose" not in item["summary"]
    assert item["sources"] == [
        {
            "name": "absence-stats",
            "kind": "view",
            "purpose": "Absence statistics per team",
            "aggregating": True,
            "k_min": 10,
        }
    ]
    detail = await flow.api.request(
        "GET", f"/api/v1/works-council/feed/{item['id']}", "u-wc", claims=READER
    )
    assert detail.json()["sources"][0]["kind"] == "view"


async def test_feed_reports_live_mode(flow: Any, ctx: AppContext) -> None:
    await _setup(flow, ctx, mode="live_during_period")
    try:
        await _release(flow, "absences", "absence_statistics_aggregated")
        [item] = await _feed(flow)
        assert item["feed_mode"] == "live_during_period"
    finally:
        flow.restore()


async def test_me_counts_feed_items_that_still_hold(flow: Any, ctx: AppContext) -> None:
    """UI-10: the console keeps the feed in the menu while items still hold releases."""
    await _setup(flow, ctx)
    me = await flow.api.request("GET", "/api/v1/me", "u-wc", claims=COUNCIL)
    assert me.json()["ui_profile"]["works_council_pending"] == 0
    await _release(flow, "absences", "absence_statistics_aggregated")
    await _release(flow, "planning", "workforce_planning")
    me = await flow.api.request("GET", "/api/v1/me", "u-wc", claims=COUNCIL)
    assert me.json()["ui_profile"]["works_council_pending"] == 2
    ctx.clock.now = ctx.clock.now + timedelta(days=30)  # type: ignore[attr-defined]
    await _run(ctx)
    me = await flow.api.request("GET", "/api/v1/me", "u-wc", claims=COUNCIL)
    # The case-by-case item still waits for its review.
    assert me.json()["ui_profile"]["works_council_pending"] == 1


async def _review(flow: Any, ctx: AppContext, release_id: str) -> Review:
    async with ctx.db.session() as session:
        return (
            await session.execute(select(Review).where(Review.release_id == uuid.UUID(release_id)))
        ).scalar_one()


async def _own_release(flow: Any, app_id: str) -> dict[str, Any]:
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/releases", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return dict(response.json()["items"][0])


async def test_a_rejected_version_asks_the_council_for_nothing(flow: Any, ctx: AppContext) -> None:
    await _setup(flow, ctx)
    app_id, release = await _release(flow, "absences", "absence_statistics_aggregated")
    [item] = await _feed(flow, status="open")
    # Silence is not enough here: the review needs the council's own approval.
    review = await _review(flow, ctx, release["id"])
    assert (item["release_status"], item["review_waiting"]) == ("pending_review", str(review.id))
    dpo = {"roles": ("dpo",), "person": "p-dpo"}
    await flow.touch("u-dpo", **dpo)
    rejected = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review.id}:reject",
        "u-dpo",
        claims=dpo,
        json={"role": "dpo", "reason": "The purpose is not clear"},
    )
    assert rejected.status_code == 200, rejected.text
    assert await _feed(flow, status="open") == []
    [ended] = await _feed(flow)
    assert (ended["release_status"], ended["can_object"]) == ("rejected", False)
    assert ended["review_waiting"] is None
    # Its deadline passes without becoming a consent that the next version would inherit.
    ctx.clock.now = ctx.clock.now + timedelta(days=30)  # type: ignore[attr-defined]
    assert await _run(ctx) == 0
    _, again = await _release(flow, "absences", "absence_statistics_aggregated", app_id=app_id)
    [fresh] = await _feed(flow, status="open")
    assert fresh["carried_from"] is None and again["status"] == "pending_review"


async def test_the_author_learns_that_the_council_holds_a_version_and_why(
    flow: Any, ctx: AppContext
) -> None:
    await _setup(flow, ctx)
    app_id, release = await _release(flow, "absences", "absence_statistics_aggregated")
    waiting = (await _own_release(flow, app_id))["works_council"]
    assert (waiting["status"], waiting["holds"], waiting["reasons"]) == ("open", True, [])
    assert waiting["objection_deadline"] is not None
    [item] = await _feed(flow)
    await _act(flow, item["id"], "object", {"reason": "Teams of three are too small"})
    await _approve(ctx, release["id"])
    held = await _own_release(flow, app_id)
    assert held["status"] == "approved" and held["promoted_at"] is None
    assert held["works_council"]["holds"] is True
    assert held["works_council"]["reasons"] == ["Teams of three are too small"]
    assert "u-wc" not in str(held)
    # An agreement settles the item, not the review.
    await _act(flow, item["id"], "record-agreement", {"agreement_ref": "BV 12/2026"})
    settled = await _own_release(flow, app_id)
    assert (settled["works_council"]["holds"], settled["works_council"]["reasons"]) == (False, [])
