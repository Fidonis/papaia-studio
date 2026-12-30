"""Joiner-mover-leaver via SCIM, handover tasks, recertification and inactivity jobs."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.jobs import run_jobs_once
from papaia_studio_control_plane.models import App, Recertification
from papaia_studio_control_plane.services.apps import set_frozen
from papaia_studio_control_plane.services.lifecycle import run_inactivity

SCIM = {"Authorization": "Bearer " + "s" * 40, "Content-Type": "application/scim+json"}
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"


async def _scim_user(api: Any, sub: str) -> str:
    response = await api.client.post(
        "/scim/v2/Users",
        headers=SCIM,
        json={
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
            "userName": f"{sub}@example.test",
            "externalId": sub,
            "active": True,
            ENTERPRISE: {"employeeNumber": f"p-{sub}"},
        },
    )
    if response.status_code == 409:
        found = await api.client.get(f'/scim/v2/Users?filter=externalId eq "{sub}"', headers=SCIM)
        return str(found.json()["Resources"][0]["id"])
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def test_leaver_deactivates_and_opens_handover(flow: Any, ctx: AppContext) -> None:
    app_id, release = await flow.shared_app_in_review()
    user_id = await _scim_user(flow.api, flow.AUTHOR)

    patched = await flow.api.client.patch(
        f"/scim/v2/Users/{user_id}",
        headers=SCIM,
        json={
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
            "Operations": [{"op": "replace", "path": "active", "value": False}],
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["active"] is False

    # A leaver is rejected even with a still-valid assertion.
    me = await flow.api.request("GET", "/api/v1/me", flow.AUTHOR, claims=flow.author_claims())
    assert me.status_code == 403
    assert me.json()["code"] == "principal_deactivated"

    tasks = await flow.api.request(
        "GET", "/api/v1/handover-tasks", "u-inv", claims={"roles": ("inventory_admin",)}
    )
    assert tasks.status_code == 200, tasks.text
    mine = [t for t in tasks.json()["items"] if t["app_id"] == app_id]
    assert mine and mine[0]["status"] == "open"
    assert "trigger" not in mine[0]  # why someone left is nobody's business here

    # The remaining owner hands the app over to a qualified colleague.
    await flow.touch("u-erin", **flow.author_claims("u-erin"))
    done = await flow.api.request(
        "POST",
        f"/api/v1/handover-tasks/{mine[0]['id']}:complete",
        flow.DEPUTY,
        claims=flow.author_claims(flow.DEPUTY),
        json={"accountable": flow.DEPUTY, "deputy": "u-erin"},
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"
    owners = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/owners", flow.DEPUTY, claims=flow.author_claims(flow.DEPUTY)
    )
    assert owners.json()["accountable"] == flow.DEPUTY
    assert owners.json()["deputy"] == "u-erin"


async def test_unhandled_handover_archives_private_app(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    """A private app of a leaver is archived after the deadline (shared apps freeze)."""
    app = await flow.create_app("calc")
    await flow.request_release(app["id"])
    user_id = await _scim_user(flow.api, flow.AUTHOR)
    deleted = await flow.api.client.delete(f"/scim/v2/Users/{user_id}", headers=SCIM)
    assert deleted.status_code == 204
    clock.now += timedelta(days=31)
    results = await run_jobs_once(ctx)
    assert results["handover_expiry"] is not None and results["handover_expiry"] >= 1
    state = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}", "u-inv", claims={"roles": ("inventory_admin",)}
    )
    assert state.status_code == 200, state.text
    assert state.json()["state"] == "archived"


async def test_scim_rejects_bad_token_and_lists(api: Any) -> None:
    bad = await api.client.get("/scim/v2/Users", headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401
    await _scim_user(api, "u-zoe")
    listed = await api.client.get(
        '/scim/v2/Users?filter=userName eq "u-zoe@example.test"', headers=SCIM
    )
    assert listed.status_code == 200
    assert listed.json()["totalResults"] == 1
    assert listed.headers["content-type"].startswith("application/scim+json")
    unsupported = await api.client.get('/scim/v2/Users?filter=name co "x"', headers=SCIM)
    assert unsupported.status_code == 400
    assert unsupported.json()["scimType"] == "invalidFilter"


async def test_scim_group_removal_is_a_mover(flow: Any) -> None:
    alice = await _scim_user(flow.api, flow.AUTHOR)
    created = await flow.api.client.post(
        "/scim/v2/Groups",
        headers=SCIM,
        json={"displayName": "controlling", "members": [{"value": alice}]},
    )
    assert created.status_code == 201, created.text
    group = created.json()
    assert group["members"][0]["value"] == alice
    removed = await flow.api.client.patch(
        f"/scim/v2/Groups/{group['id']}",
        headers=SCIM,
        json={
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
            "Operations": [{"op": "remove", "path": f'members[value eq "{alice}"]'}],
        },
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["members"] == []


async def test_shared_app_freezes_after_missed_handover(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    reviewer = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
    app_id, release = await flow.shared_app_in_review()
    await flow.touch(flow.REVIEWER, **reviewer)
    review = await flow.review_of(release["id"], **reviewer)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=reviewer,
        json={"role": "team_reviewer"},
    )
    assert approved.status_code == 200, approved.text
    user_id = await _scim_user(flow.api, flow.AUTHOR)
    await flow.api.client.delete(f"/scim/v2/Users/{user_id}", headers=SCIM)
    clock.now += timedelta(days=31)
    await run_jobs_once(ctx)
    state = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}", flow.DEPUTY, claims=flow.author_claims(flow.DEPUTY)
    )
    assert state.json()["state"] == "frozen", state.text
    # Frozen apps keep running for their users (spec 6.1); only changes are blocked.
    resolved = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={"tenant": "acme", "slug": "kpi-board", "release": release["id"]},
        headers={
            "Authorization": "Bearer " + "i" * 40,
            **flow.api.as_("u-reader", groups=("controlling",)),
        },
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "reviewed"
    commit = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/releases",
        flow.DEPUTY,
        claims=flow.author_claims(flow.DEPUTY),
        json={},
    )
    assert commit.status_code == 409, commit.text


async def test_inactivity_and_recertification_jobs_run(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    app = await flow.create_app("calc")
    await flow.request_release(app["id"])
    clock.now += timedelta(days=400)
    results = await run_jobs_once(ctx)
    assert all(value is not None for value in results.values()), results


async def test_reported_usage_keeps_apps_out_of_inactivity(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    """Gateway usage reports advance last_used_at; used apps are never reminded or archived."""
    used = await flow.create_app("used-calc")
    unused = await flow.create_app("idle-calc")
    for app in (used, unused):
        released = await flow.request_release(app["id"])
        assert released.status_code == 201, released.text
    internal = {"Authorization": "Bearer " + "i" * 40}
    for step in range(4):
        clock.now += timedelta(days=60)
        report = await flow.api.client.post(
            "/internal/v1/tenants/acme/usage",
            headers=internal,
            json={
                "entries": [
                    {
                        "app_id": used["id"],
                        "day": clock.now.date().isoformat(),
                        "calls": 10 + step,
                        "distinct_users": 6,
                    }
                ]
            },
        )
        assert report.status_code == 200, report.text
        assert report.json() == {"accepted": 1}
        async with ctx.db.session() as session:
            await run_inactivity(ctx, session, clock.now)
    async with ctx.db.session() as session:
        used_app = await session.get(App, uuid.UUID(used["id"]))
        idle_app = await session.get(App, uuid.UUID(unused["id"]))
        assert used_app is not None and idle_app is not None
        assert used_app.last_used_at is not None
        assert used_app.inactivity_reminders == 0
        assert used_app.state == "released"
        assert idle_app.inactivity_reminders >= 1


async def test_recertification_lifts_only_its_own_freeze(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    """An owner's recertification must not undo an administrator's freeze."""
    app = await flow.create_app("frozen-calc")
    released = await flow.request_release(app["id"])
    assert released.status_code == 201, released.text
    admin = {"roles": ("platform_admin",)}
    frozen = await flow.api.request(
        "POST", f"/api/v1/apps/{app['id']}:freeze", "u-adm", claims=admin
    )
    assert frozen.status_code == 200, frozen.text
    async with ctx.db.session() as session:
        recert = Recertification(
            tenant_id="acme", app_id=uuid.UUID(app["id"]), due_at=clock.now, status="expired"
        )
        session.add(recert)
        await session.flush()
        recert_id = recert.id
        stored = await session.get(App, uuid.UUID(app["id"]))
        assert stored is not None
        await set_frozen(
            ctx, session, stored, frozen=True, actor_sub=None, reason="recertification"
        )
        assert stored.freeze_reasons == ["manual", "recertification"]
    answers = dict.fromkeys(("purpose", "audience", "scopes", "retention", "criticality"), True)
    confirmed = await flow.api.request(
        "POST",
        f"/api/v1/recertifications/{recert_id}:confirm",
        flow.AUTHOR,
        claims=flow.author_claims(flow.AUTHOR),
        json=answers,
    )
    assert confirmed.status_code == 200, confirmed.text
    async with ctx.db.session() as session:
        stored = await session.get(App, uuid.UUID(app["id"]))
        assert stored is not None
        assert stored.state == "frozen"
        assert stored.freeze_reasons == ["manual"]
    thawed = await flow.api.request(
        "POST", f"/api/v1/apps/{app['id']}:unfreeze", "u-adm", claims=admin
    )
    assert thawed.status_code == 200, thawed.text
    assert thawed.json()["state"] == "released"


async def test_review_rejection_freeze_survives_other_resolutions(
    flow: Any, ctx: AppContext
) -> None:
    app = await flow.create_app("rejected-calc")
    await flow.request_release(app["id"])
    async with ctx.db.session() as session:
        stored = await session.get(App, uuid.UUID(app["id"]))
        assert stored is not None
        await set_frozen(
            ctx, session, stored, frozen=True, actor_sub="u-r", reason="review_rejected"
        )
        for lifted in ({"recertification"}, {"handover_expired"}):
            await set_frozen(
                ctx, session, stored, frozen=False, actor_sub="u-o", reason="x", lifts=lifted
            )
            assert stored.state == "frozen"
        await set_frozen(ctx, session, stored, frozen=False, actor_sub="u-adm", reason="manual")
        assert stored.state == "released"
        assert stored.freeze_reasons == []
