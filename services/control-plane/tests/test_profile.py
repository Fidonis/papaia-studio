"""Size profiles (M9, ADR-0037): proposal through four eyes, role minimums, revert job.

A profile only *proposes* its preset; one administrator cannot switch the
organisation to a weaker rule set alone. Hidden areas are display hints for
the console. Small organisations that let releases go live before review get
them turned back to private when nobody reviews in time.
"""

from __future__ import annotations

import time
import uuid
from datetime import timedelta
from typing import Any

import yaml
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import App, Notification, Release, Review, TrailEvent
from papaia_studio_control_plane.roles import review_recipients
from papaia_studio_control_plane.services.lifecycle import run_post_review_revert

ADMIN = {"roles": ("platform_admin",), "person": "p-admin"}
ADMIN2 = {"roles": ("platform_admin",), "person": "p-admin2"}


def _fresh(claims: dict[str, Any]) -> dict[str, Any]:
    return {**claims, "auth_time": int(time.time())}


async def test_profile_proposes_preset_with_four_eyes(flow: Any) -> None:
    await flow.touch("u-adm", **ADMIN)
    await flow.touch("u-adm2", **ADMIN2)
    await flow.touch("u-ks", roles=("killswitch",))
    await flow.touch("u-dora", roles=("data_owner",))
    current = await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)
    assert current.status_code == 200, current.text
    body = current.json()
    assert body["size_profile"] is None and body["preset_name"] == "midsize"
    assert body["role_counts"]["platform_admin"] == 2
    # A role without a minimum is counted as well: a missing number would read as "nobody".
    assert body["role_counts"]["data_owner"] == 1
    assert body["role_counts"]["dpo"] == 0
    assert "killswitch" in body["unmet"]  # midsize asks for two
    denied = await flow.api.request("GET", "/api/v1/admin/profile", "u-x", claims={})
    assert denied.status_code == 403
    chosen = await flow.api.request(
        "PUT",
        "/api/v1/admin/profile",
        "u-adm",
        claims=_fresh(ADMIN),
        json={"size_profile": "small", "works_council_present": False},
    )
    assert chosen.status_code == 202, chosen.text
    pending = chosen.json()["pending_policy_id"]
    assert pending and chosen.json()["preset_name"] == "midsize"  # nothing changed yet
    me = await flow.api.request("GET", "/api/v1/me", "u-adm", claims=ADMIN)
    assert me.json()["ui_profile"] == {
        "size_profile": "small",
        "hidden_areas": [],
        "works_council_features": False,
        "works_council_pending": 0,
        "module_audit_view": True,
    }
    approved = await flow.api.request(
        "POST", f"/api/v1/policies/{pending}:approve", "u-adm2", claims=_fresh(ADMIN2)
    )
    assert approved.status_code == 200, approved.text
    after = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    assert after["preset_name"] == "small"
    assert "data-flows" in after["hidden_areas"]
    assert after["unmet"] == []
    me = await flow.api.request("GET", "/api/v1/me", "u-adm", claims=ADMIN)
    assert "data-flows" in me.json()["ui_profile"]["hidden_areas"]
    same = await flow.api.request(
        "PUT",
        "/api/v1/admin/profile",
        "u-adm",
        claims=_fresh(ADMIN),
        json={"size_profile": "small"},
    )
    assert same.status_code == 200


def test_peer_reviews_notify_the_fallback_roles() -> None:
    assert [r.value for r in review_recipients("peer", ["platform_admin", "nobody"])] == [
        "platform_admin"
    ]
    assert [r.value for r in review_recipients("dpo", ["platform_admin"])] == ["dpo"]


async def test_overdue_post_review_reverts_to_private(flow: Any, ctx: AppContext) -> None:
    ctx.settings = ctx.settings.model_copy(update={"default_preset": "small"})
    app_id, release = await _team_release(flow, "shared")
    async with ctx.db.session() as session:
        row = (
            await session.execute(select(Release).where(Release.id == uuid.UUID(release["id"])))
        ).scalar_one()
        app = (await session.execute(select(App).where(App.id == row.app_id))).scalar_one()
        row.status = "approved"
        app.current_release_id = row.id
        app.state = "released"
        app.reach = "team"
        for review in (
            await session.execute(select(Review).where(Review.release_id == row.id))
        ).scalars():
            review.kind = "post"
            review.due_at = ctx.clock() - timedelta(days=1)
    assert await _revert(ctx) == 1
    assert await _revert(ctx) == 0  # already private
    async with ctx.db.session() as session:
        app = (await session.execute(select(App).where(App.id == uuid.UUID(app_id)))).scalar_one()
        private = (
            await session.execute(select(Release).where(Release.id == app.current_release_id))
        ).scalar_one()
        assert app.reach == "private"
        assert private.manifest["spec"]["visibility"] == {"reach": "private"}
        assert private.digest == release["digest"]
        assert private.requested_by == "system:post-review"
        kinds = (await session.execute(select(Notification.kind))).scalars().all()
        types = (await session.execute(select(TrailEvent.event_type))).scalars().all()
    assert "release.post_review_reverted" in kinds
    assert "release.post_review_reverted" in types


async def test_notify_mode_does_not_revert(flow: Any, ctx: AppContext) -> None:
    _, release = await _team_release(flow, "other")
    async with ctx.db.session() as session:
        for review in (
            await session.execute(
                select(Review).where(Review.release_id == uuid.UUID(release["id"]))
            )
        ).scalars():
            review.kind = "post"
            review.due_at = ctx.clock() - timedelta(days=1)
    assert await _revert(ctx) == 0


def manifest_yaml(slug: str) -> str:
    """Team-reach manifest reading the internal ``open-orders`` view."""
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {
                "slug": slug,
                "name": slug.title(),
                "team": "controlling",
                "purpose": "KPIs",
            },
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": {"reach": "team", "groups": ["controlling"]},
                "permissions": [{"kind": "view", "view": "open-orders"}],
            },
        }
    )


async def _team_release(flow: Any, slug: str) -> tuple[str, dict[str, Any]]:
    await flow.register_view()
    app = await flow.create_app(slug)
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest_yaml(slug)})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    return str(app["id"]), dict(response.json())


async def _revert(ctx: AppContext) -> int:
    async with ctx.db.session() as session:
        return await run_post_review_revert(ctx, session, ctx.clock())


async def test_switching_codetermination_off_needs_the_works_council(
    flow: Any, ctx: AppContext
) -> None:
    """RT-10: two administrators alone cannot switch the works council's rights off."""
    ctx.settings = ctx.settings.model_copy(update={"default_preset": "codetermined"})
    council = {"roles": ("works_council",), "person": "p-wc"}
    await flow.touch("u-adm", **ADMIN)
    await flow.touch("u-adm2", **ADMIN2)
    await flow.touch("u-wc", **council)
    chosen = await flow.api.request(
        "PUT",
        "/api/v1/admin/profile",
        "u-adm",
        claims=_fresh(ADMIN),
        json={"size_profile": "midsize", "works_council_present": False},
    )
    assert chosen.status_code == 202, chosen.text
    pending = chosen.json()["pending_policy_id"]
    path = f"/api/v1/policies/{pending}:approve"
    admin = await flow.api.request("POST", path, "u-adm2", claims=_fresh(ADMIN2))
    assert admin.status_code == 403, admin.text
    assert admin.json()["code"] == "works_council_approval_required"
    readable = await flow.api.request("GET", f"/api/v1/policies/{pending}", "u-wc", claims=council)
    assert readable.status_code == 200, readable.text
    async with ctx.db.session() as session:
        kinds = list((await session.execute(select(Notification.kind))).scalars())
    assert "policy.works_council_consent_required" in kinds
    consented = await flow.api.request("POST", path, "u-wc", claims=_fresh(council))
    assert consented.status_code == 200, consented.text
    after = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    assert after["preset_name"] == "midsize"


async def test_a_works_council_member_cannot_activate_other_policy_changes(
    flow: Any, ctx: AppContext
) -> None:
    """The works-council approval path covers codetermination settings only."""
    council = {"roles": ("works_council",), "person": "p-wc"}
    await flow.touch("u-adm", **ADMIN)
    chosen = await flow.api.request(
        "PUT",
        "/api/v1/admin/profile",
        "u-adm",
        claims=_fresh(ADMIN),
        json={"size_profile": "small", "works_council_present": False},
    )
    pending = chosen.json()["pending_policy_id"]
    response = await flow.api.request(
        "POST", f"/api/v1/policies/{pending}:approve", "u-wc", claims=_fresh(council)
    )
    assert response.status_code == 403


# --- First activation by the only administrator (ADR-0055, UI-07) -------------------


async def _put(flow: Any, sub: str, claims: dict[str, Any], **body: Any) -> Any:
    return await flow.api.request(
        "PUT", "/api/v1/admin/profile", sub, claims=_fresh(claims), json=body
    )


async def test_profile_answer_carries_every_option_from_the_presets(flow: Any) -> None:
    """UI-06: the console reads hints from the presets, not from hard-coded texts."""
    await flow.touch("u-adm", **ADMIN)
    body = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    options = {(o["size_profile"], o["works_council_present"]): o for o in body["options"]}
    assert len(options) == 8
    small = options[("small", False)]
    assert small["role_minimums"] == {"platform_admin": 1, "killswitch": 1}
    assert small["max_tier"] == "H" and small["post_review"] is True
    professional = options[("professional", False)]
    assert professional["hidden_areas"] == small["hidden_areas"]
    assert professional["role_minimums"] == {"platform_admin": 1, "killswitch": 2}
    assert options[("midsize", False)]["role_minimums"] == {"platform_admin": 2, "killswitch": 2}
    assert options[("midsize", True)]["preset_name"] == "codetermined"
    assert options[("midsize", True)]["works_council_features"] is True
    assert options[("large", False)]["hidden_areas"] == []


async def test_only_administrator_activates_small_once(flow: Any, ctx: AppContext) -> None:
    await flow.touch("u-adm", **ADMIN)
    before = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    assert before["bootstrap_available"] is True
    allowed = {o["preset_name"] for o in before["options"] if o["bootstrap_allowed"]}
    assert allowed == {"small", "professional"}  # presets that ask for two admins never qualify
    two_admins = await _put(flow, "u-adm", ADMIN, size_profile="midsize", activate_now=True)
    assert two_admins.status_code == 409
    assert two_admins.json()["code"] == "profile_bootstrap_not_allowed"
    activated = await _put(flow, "u-adm", ADMIN, size_profile="small", activate_now=True)
    assert activated.status_code == 200, activated.text
    after = activated.json()
    assert after["preset_name"] == "small" and after["pending_policy_id"] is None
    assert after["bootstrap_available"] is False
    assert not any(o["bootstrap_allowed"] for o in after["options"])
    async with ctx.db.session() as session:
        events = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "profile.bootstrap_activated")
                )
            )
            .scalars()
            .all()
        )
        kinds = list((await session.execute(select(Notification.kind))).scalars())
    assert len(events) == 1
    assert events[0].actor  # pseudonymised actor, on the hash chain like every event
    assert "small" in str(events[0].body)
    assert kinds.count("policy.bootstrap_activated") == 2  # administrators and works council
    policies_list = await flow.api.request("GET", "/api/v1/policies", "u-adm", claims=ADMIN)
    assert policies_list.status_code == 200
    # Never a second time: the next change goes through four eyes again.
    again = await _put(flow, "u-adm", ADMIN, size_profile="professional", activate_now=True)
    assert again.status_code == 409, again.text
    proposed = await _put(flow, "u-adm", ADMIN, size_profile="professional")
    assert proposed.status_code == 202, proposed.text


async def test_no_bootstrap_with_a_second_administrator(flow: Any) -> None:
    await flow.touch("u-adm", **ADMIN)
    await flow.touch("u-adm2", **ADMIN2)
    body = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    assert body["bootstrap_available"] is False
    refused = await _put(flow, "u-adm", ADMIN, size_profile="small", activate_now=True)
    assert refused.status_code == 409
    current = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    assert current["preset_name"] == "midsize" and current["size_profile"] is None


async def test_no_bootstrap_after_a_preset_was_activated(flow: Any) -> None:
    await flow.touch("u-adm", **ADMIN)
    await flow.touch("u-adm2", **ADMIN2)
    chosen = await _put(flow, "u-adm", ADMIN, size_profile="small")
    pending = chosen.json()["pending_policy_id"]
    approved = await flow.api.request(
        "POST", f"/api/v1/policies/{pending}:approve", "u-adm2", claims=_fresh(ADMIN2)
    )
    assert approved.status_code == 200, approved.text
    # The second administrator leaves; the remaining one is alone again.
    await flow.touch("u-adm2", roles=(), person="p-admin2")
    body = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    assert body["role_counts"]["platform_admin"] == 1
    assert body["bootstrap_available"] is False
    refused = await _put(flow, "u-adm", ADMIN, size_profile="professional", activate_now=True)
    assert refused.status_code == 409


async def test_bootstrap_never_switches_codetermination_off(flow: Any, ctx: AppContext) -> None:
    """RT-10 stays: with an active works council the only admin cannot pick small alone."""
    ctx.settings = ctx.settings.model_copy(update={"default_preset": "codetermined"})
    await flow.touch("u-adm", **ADMIN)
    body = (await flow.api.request("GET", "/api/v1/admin/profile", "u-adm", claims=ADMIN)).json()
    assert body["bootstrap_available"] is True
    assert not any(o["bootstrap_allowed"] for o in body["options"])
    refused = await _put(flow, "u-adm", ADMIN, size_profile="small", activate_now=True)
    assert refused.status_code == 409
    assert refused.json()["code"] == "profile_bootstrap_not_allowed"
