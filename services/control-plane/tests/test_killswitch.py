"""Kill switches: monotonic versions for gateway polling, four eyes, impact preview."""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.jobs import run_jobs_once

INTERNAL = {"Authorization": "Bearer " + "i" * 40}
KILL = {"roles": ("killswitch",)}


async def _version(api: Any) -> int:
    response = await api.client.get("/internal/v1/killswitch/version", headers=INTERNAL)
    assert response.status_code == 200, response.text
    return int(response.json()["version"])


async def test_version_increases_on_every_change(flow: Any) -> None:
    api = flow.api
    app = await flow.create_app("calc")
    await flow.request_release(app["id"])
    start = await _version(api)

    triggered = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "app", "target": app["id"], "reason": "Suspicious exports"},
    )
    assert triggered.status_code == 201, triggered.text
    after_trigger = await _version(api)
    assert after_trigger > start

    current = await api.client.get("/internal/v1/killswitch", headers=INTERNAL)
    switches = current.json()["switches"]
    assert {"tenant": "acme", "level": "app", "target": app["id"]} in switches
    assert current.json()["version"] >= after_trigger

    state = await api.request(
        "GET", f"/api/v1/apps/{app['id']}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert state.json()["state"] == "killed"

    switch_id = triggered.json()["id"]
    # the trigger is "own" for its author only, so the console can disable confirm
    assert triggered.json()["is_own"] is True
    listing = await api.request("GET", "/api/v1/killswitches", "u-ops2", claims=KILL)
    assert [k["is_own"] for k in listing.json()["items"] if k["id"] == switch_id] == [False]
    same_person = await api.request(
        "POST", f"/api/v1/killswitches/{switch_id}:confirm", "u-ops", claims=KILL
    )
    assert same_person.status_code == 403
    confirmed = await api.request(
        "POST", f"/api/v1/killswitches/{switch_id}:confirm", "u-ops2", claims=KILL
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["is_own"] is False

    # Lifting needs a second person (KE-15): u-ops requests, u-ops2 completes;
    # the person who set the switch never completes the lift.
    requested = await api.request(
        "POST",
        f"/api/v1/killswitches/{switch_id}:lift",
        "u-ops",
        claims=KILL,
        json={"reason": "False positive, exports were legitimate"},
    )
    assert requested.status_code == 200, requested.text
    assert requested.json()["active"] is True
    assert requested.json()["lift_requested_at"] is not None
    assert requested.json()["lift_requested_by_me"] is True
    assert await _version(api) == after_trigger
    lifted = await api.request(
        "POST",
        f"/api/v1/killswitches/{switch_id}:lift",
        "u-ops2",
        claims=KILL,
        json={"reason": "Agreed, exports were legitimate"},
    )
    assert lifted.status_code == 200, lifted.text
    assert lifted.json()["active"] is False
    assert await _version(api) > after_trigger
    remaining = (await api.client.get("/internal/v1/killswitch", headers=INTERNAL)).json()
    assert remaining["switches"] == []
    state = await api.request(
        "GET", f"/api/v1/apps/{app['id']}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert state.json()["state"] == "released"


async def _trail_types(ctx: AppContext) -> list[str]:
    async with ctx.db.session() as session:
        return [e.event_type async for e in ctx.trail.iter_events(session, "acme")]


async def test_trigger_needs_role_and_valid_target(api: Any, ctx: AppContext) -> None:
    start = await _version(api)
    body = {"level": "tenant", "target": "acme", "reason": "Major incident"}
    denied = await api.request("POST", "/api/v1/killswitches", "u-alice", json=body)
    assert denied.status_code == 403
    other = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={**body, "target": "globex"},
    )
    assert other.status_code == 422
    # Neither refusal changed what the gateways poll, or wrote a trail entry.
    assert await _version(api) == start
    current = await api.client.get("/internal/v1/killswitch", headers=INTERNAL)
    assert current.json()["switches"] == []
    assert "kill.triggered" not in await _trail_types(ctx)
    listing = await api.request("GET", "/api/v1/killswitches", "u-ops", claims=KILL)
    assert listing.json()["items"] == []


async def test_lifting_needs_a_recent_sign_in_and_keeps_the_switch(
    flow: Any, ctx: AppContext
) -> None:
    """Pulling is fast; lifting re-enables an app and needs a step-up (SR-03)."""
    api = flow.api
    app = await flow.create_app("calc")
    await flow.request_release(app["id"])
    triggered = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims={**KILL, "auth_time": int(time.time()) - 3600},
        json={"level": "app", "target": app["id"], "reason": "Suspicious exports"},
    )
    assert triggered.status_code == 201, triggered.text
    version = await _version(api)
    lifted = await api.request(
        "POST",
        f"/api/v1/killswitches/{triggered.json()['id']}:lift",
        "u-ops2",
        claims={**KILL, "auth_time": int(time.time()) - 3600},
        json={"reason": "False positive, exports were legitimate"},
    )
    assert lifted.status_code == 401, lifted.text
    assert lifted.json()["code"] == "step_up_required"
    assert await _version(api) == version
    current = await api.client.get("/internal/v1/killswitch", headers=INTERNAL)
    assert {"tenant": "acme", "level": "app", "target": app["id"]} in current.json()["switches"]
    assert "kill.lifted" not in await _trail_types(ctx)


async def test_preview_counts_affected_apps(flow: Any) -> None:
    app = await flow.create_app("calc")
    await flow.request_release(app["id"])
    response = await flow.api.request(
        "GET", "/api/v1/killswitches:preview?level=tenant&target=acme", "u-ops", claims=KILL
    )
    assert response.status_code == 200, response.text
    assert response.json()["apps"] >= 1


async def test_unconfirmed_switch_escalates(api: Any, ctx: AppContext, clock: Any) -> None:
    response = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "connector", "target": "crm", "reason": "Credential leak suspected"},
    )
    assert response.status_code == 201, response.text
    clock.now += timedelta(hours=49)
    results = await run_jobs_once(ctx)
    assert results["killswitch_escalation"] == 1
    assert all(value is not None for value in results.values()), results


async def test_internal_endpoints_reject_missing_secret(api: Any) -> None:
    response = await api.client.get("/internal/v1/killswitch/version")
    assert response.status_code == 401
    wrong = await api.client.get(
        "/internal/v1/killswitch/version", headers={"Authorization": "Bearer " + "x" * 40}
    )
    assert wrong.status_code == 401


async def test_owner_level_target_is_pseudonymous_in_the_trail(api: Any, ctx: AppContext) -> None:
    """The immutable trail must never hold a raw subject id (spec section 7)."""
    from sqlalchemy import select  # noqa: PLC0415

    from papaia_studio_control_plane.models import TrailActorMapping, TrailEvent  # noqa: PLC0415

    owner_sub = "u-owner-raw-subject"
    response = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "owner", "target": owner_sub, "reason": "Account compromised"},
    )
    assert response.status_code == 201, response.text
    async with ctx.db.session() as session:
        events = (
            (await session.execute(select(TrailEvent).where(TrailEvent.tenant_id == "acme")))
            .scalars()
            .all()
        )
        pseudonym = ctx.trail.pseudonym("acme", owner_sub)
        mapped = (
            await session.execute(
                select(TrailActorMapping.pseudonym).where(
                    TrailActorMapping.tenant_id == "acme", TrailActorMapping.pseudonym == pseudonym
                )
            )
        ).first()
    assert owner_sub not in str([e.body for e in events])
    assert pseudonym in str([e.body for e in events])
    assert mapped is not None  # break-glass re-identification stays possible


async def test_switches_name_their_target(flow: Any) -> None:
    """Nobody confirms a bare id: app and release switches carry the app name and version."""
    api = flow.api
    app = await flow.create_app("calc")
    release = (await flow.request_release(app["id"])).json()
    await flow.touch("u-person", name="Pat Person")
    for level, target in (
        ("app", app["id"]),
        ("release", release["id"]),
        ("owner", "u-person"),
        ("view", "open-orders"),
    ):
        triggered = await api.request(
            "POST",
            "/api/v1/killswitches",
            "u-ops",
            claims=KILL,
            json={"level": level, "target": target, "reason": "Incident drill"},
        )
        assert triggered.status_code == 201, triggered.text
    listing = await api.request("GET", "/api/v1/killswitches", "u-ops2", claims=KILL)
    named = {
        k["level"]: (k["target_name"], k["target_app_id"], k["target_release_number"])
        for k in listing.json()["items"]
    }
    assert named["app"] == ("KPI board", app["id"], None)
    assert named["release"] == ("KPI board", app["id"], release["number"])
    assert named["owner"] == ("Pat Person", None, None)
    assert named["view"] == (None, None, None)


async def test_lifting_needs_a_second_person(api: Any, ctx: AppContext) -> None:
    """KE-15: setting needs one person, lifting two; the switch holds until the second."""
    triggered = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "connector", "target": "crm", "reason": "Credential leak suspected"},
    )
    assert triggered.status_code == 201, triggered.text
    switch_id = triggered.json()["id"]
    lift = f"/api/v1/killswitches/{switch_id}:lift"
    body = {"reason": "Credentials rotated"}

    requested = await api.request("POST", lift, "u-ops", claims=KILL, json=body)
    assert requested.status_code == 200, requested.text
    version = await _version(api)
    # The same person cannot complete their own request ...
    again = await api.request("POST", lift, "u-ops", claims=KILL, json=body)
    assert again.status_code == 403, again.text
    assert again.json()["code"] == "four_eyes_required"
    # ... nor can someone without the role, and nothing changed in between.
    no_role = await api.request("POST", lift, "u-alice", json=body)
    assert no_role.status_code == 403
    assert await _version(api) == version
    current = await api.client.get("/internal/v1/killswitch", headers=INTERNAL)
    assert {"tenant": "acme", "level": "connector", "target": "crm"} in current.json()["switches"]
    listing = await api.request("GET", "/api/v1/killswitches?active=true", "u-ops2", claims=KILL)
    [item] = [k for k in listing.json()["items"] if k["id"] == switch_id]
    assert item["lift_requested_at"] is not None
    assert item["lift_requested_by_me"] is False

    done = await api.request("POST", lift, "u-ops2", claims=KILL, json=body)
    assert done.status_code == 200, done.text
    assert done.json()["active"] is False
    current = await api.client.get("/internal/v1/killswitch", headers=INTERNAL)
    assert current.json()["switches"] == []
    types = await _trail_types(ctx)
    assert types.count("kill.lift_requested") == 1
    assert types.count("kill.lifted") == 1
    assert types.index("kill.lift_requested") < types.index("kill.lifted")
    finished = await api.request("POST", lift, "u-ops", claims=KILL, json=body)
    assert finished.status_code == 409


async def test_lifting_compares_persons_not_accounts(api: Any) -> None:
    """KE-15: a second account of the person who asked cannot complete the lift."""
    triggered = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops2",
        claims=KILL,
        json={"level": "connector", "target": "crm", "reason": "Credential leak suspected"},
    )
    assert triggered.status_code == 201, triggered.text
    lift = f"/api/v1/killswitches/{triggered.json()['id']}:lift"
    body = {"reason": "Credentials rotated"}
    same = {**KILL, "person": "p-ops"}

    requested = await api.request("POST", lift, "u-ops", claims=same, json=body)
    assert requested.status_code == 200, requested.text
    version = await _version(api)
    twin = await api.request("POST", lift, "u-ops-admin", claims=same, json=body)
    assert twin.status_code == 403, twin.text
    assert twin.json()["code"] == "four_eyes_required"
    assert await _version(api) == version
    current = await api.client.get("/internal/v1/killswitch", headers=INTERNAL)
    assert {"tenant": "acme", "level": "connector", "target": "crm"} in current.json()["switches"]

    other = await api.request(
        "POST", lift, "u-ops3", claims={**KILL, "person": "p-ops3"}, json=body
    )
    assert other.status_code == 200, other.text
    assert other.json()["active"] is False


async def test_a_lift_request_needs_a_reason(api: Any) -> None:
    triggered = await api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "connector", "target": "crm", "reason": "Credential leak suspected"},
    )
    switch_id = triggered.json()["id"]
    for body in ({}, {"reason": ""}, {"reason": "ok", "extra": 1}):
        refused = await api.request(
            "POST", f"/api/v1/killswitches/{switch_id}:lift", "u-ops2", claims=KILL, json=body
        )
        assert refused.status_code == 422, (body, refused.text)
