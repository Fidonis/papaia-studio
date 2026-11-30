"""Reviewer deputies, escalation and the capacity metric (S2)."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import Notification, Review, TrailEvent
from papaia_studio_control_plane.services.deputies import run_escalation

REVIEWER = {"roles": ("team_reviewer",), "qual": "Q4"}


def _fresh(claims: dict[str, Any]) -> dict[str, Any]:
    return {**claims, "auth_time": int(time.time())}


async def test_deputies_take_over_and_escalation(flow: Any, ctx: AppContext) -> None:  # noqa: PLR0915 - one scenario
    await flow.touch("u-dep", **REVIEWER)
    await flow.touch("u-nobody")
    now = datetime.now(UTC) - timedelta(minutes=5)  # the test clock started earlier
    period = {"valid_from": now.isoformat(), "valid_until": (now + timedelta(days=7)).isoformat()}
    unqualified = await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        flow.REVIEWER,
        claims=_fresh(REVIEWER),
        json={"deputy_sub": "u-nobody", "roles": ["team_reviewer"], **period},
    )
    assert unqualified.status_code == 422
    assert unqualified.json()["code"] == "deputy_not_qualified"
    too_long = await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        flow.REVIEWER,
        claims=_fresh(REVIEWER),
        json={
            "deputy_sub": "u-dep",
            "roles": ["team_reviewer"],
            "valid_from": now.isoformat(),
            "valid_until": (now + timedelta(days=200)).isoformat(),
        },
    )
    assert too_long.json()["code"] == "deputy_period_invalid"
    myself = await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        flow.REVIEWER,
        claims=_fresh(REVIEWER),
        json={"deputy_sub": flow.REVIEWER, "roles": ["team_reviewer"], **period},
    )
    assert myself.status_code == 422
    added = await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        flow.REVIEWER,
        claims=_fresh(REVIEWER),
        json={"deputy_sub": "u-dep", "roles": ["team_reviewer"], **period},
    )
    assert added.status_code == 201, added.text
    listed = await flow.api.request("GET", "/api/v1/me/deputies", flow.REVIEWER, claims=REVIEWER)
    assert [d["deputy"]["sub"] for d in listed.json()] == ["u-dep"]

    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    claim = f"/api/v1/reviews/{review['id']}:claim"
    claimed = await flow.api.request(
        "POST", claim, flow.REVIEWER, claims=REVIEWER, json={"role": "team_reviewer"}
    )
    assert claimed.status_code == 200, claimed.text
    other = await flow.api.request(
        "POST", claim, "u-other", claims=REVIEWER, json={"role": "team_reviewer"}
    )
    assert other.status_code == 409
    takeover = await flow.api.request(
        "POST", claim, "u-dep", claims=REVIEWER, json={"role": "team_reviewer"}
    )
    assert takeover.status_code == 200, takeover.text

    # Escalation: deputies at the deadline, fallback roles after the grace period.
    async with ctx.db.session() as session:
        row = (
            await session.execute(select(Review).where(Review.id == uuid.UUID(review["id"])))
        ).scalar_one()
        row.claimed_by = flow.REVIEWER
        row.due_at = ctx.clock() - timedelta(days=1)
    async with ctx.db.session() as session:
        assert await run_escalation(ctx, session, ctx.clock()) == 1
    async with ctx.db.session() as session:
        row = (
            await session.execute(select(Review).where(Review.id == uuid.UUID(review["id"])))
        ).scalar_one()
        row.due_at = ctx.clock() - timedelta(days=10)
    async with ctx.db.session() as session:
        assert await run_escalation(ctx, session, ctx.clock()) >= 1
        kinds = (await session.execute(select(Notification.kind))).scalars().all()
        types = (await session.execute(select(TrailEvent.event_type))).scalars().all()
    assert "review.overdue_deputy" in kinds and "reviews.escalated" in kinds
    assert "review.escalated" in types

    capacity = await flow.api.request(
        "GET", "/api/v1/admin/reviewer-capacity", "u-adm", claims={"roles": ("platform_admin",)}
    )
    assert capacity.status_code == 200, capacity.text
    tiers = {t["tier"]: t for t in capacity.json()["per_tier"]}
    assert tiers["T"]["open"] == 1 and tiers["T"]["overdue"] == 1
    assert tiers["T"]["holders_with_deputy"] >= 1
    assert "overdue_share_high" in capacity.json()["warnings"]
    # A person whose realm still maps the legacy ``reviewer`` name counts for T (F12).
    before = tiers["T"]["role_holders"]
    await flow.touch("u-legacy", roles=("reviewer",))
    again = await flow.api.request(
        "GET", "/api/v1/admin/reviewer-capacity", "u-adm", claims={"roles": ("platform_admin",)}
    )
    assert {t["tier"]: t for t in again.json()["per_tier"]}["T"]["role_holders"] == before + 1
    denied = await flow.api.request(
        "GET", "/api/v1/admin/reviewer-capacity", flow.AUTHOR, claims=flow.author_claims()
    )
    assert denied.status_code == 403

    deputy_id = added.json()["id"]
    removed = await flow.api.request(
        "DELETE", f"/api/v1/me/deputies/{deputy_id}", flow.REVIEWER, claims=REVIEWER
    )
    assert removed.status_code == 204
    missing = await flow.api.request(
        "DELETE", f"/api/v1/me/deputies/{deputy_id}", flow.REVIEWER, claims=REVIEWER
    )
    assert missing.status_code == 404


async def _name_deputy(flow: Any, start: datetime, period: timedelta) -> Any:
    return await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        flow.REVIEWER,
        claims=_fresh(REVIEWER),
        json={
            "deputy_sub": "u-dep",
            "roles": ["team_reviewer"],
            "valid_from": start.isoformat(),
            "valid_until": (start + period).isoformat(),
        },
    )


async def test_a_deputy_period_is_at_most_90_days_by_default(flow: Any) -> None:
    """Without configuration the suite default applies: 90 days, not a second more."""
    await flow.touch("u-dep", **REVIEWER)
    start = datetime.now(UTC) + timedelta(days=1)
    too_long = await _name_deputy(flow, start, timedelta(days=90, seconds=1))
    assert too_long.status_code == 422
    assert too_long.json()["code"] == "deputy_period_invalid"
    assert "90 days" in too_long.json()["detail"]
    longest = await _name_deputy(flow, start, timedelta(days=90))
    assert longest.status_code == 201, longest.text


async def test_the_longest_deputy_period_is_a_customer_setting(flow: Any, ctx: AppContext) -> None:
    """ADR-0074: parental leave up to three years; the console reads the bound from /me."""
    ctx.settings = ctx.settings.model_copy(update={"deputy_max_days": 1095})
    await flow.touch("u-dep", **REVIEWER)
    me = await flow.api.request("GET", "/api/v1/me", flow.REVIEWER, claims=REVIEWER)
    assert me.status_code == 200, me.text
    assert me.json()["deputy_max_days"] == 1095
    start = datetime.now(UTC) + timedelta(days=1)
    three_years = await _name_deputy(flow, start, timedelta(days=1095))
    assert three_years.status_code == 201, three_years.text
    beyond = await _name_deputy(flow, start, timedelta(days=1095, seconds=1))
    assert beyond.status_code == 422
    assert "1095 days" in beyond.json()["detail"]


async def test_a_lower_limit_never_shortens_recorded_entries(flow: Any, ctx: AppContext) -> None:
    """Lowering the setting refuses new long periods but keeps the ones already named."""
    ctx.settings = ctx.settings.model_copy(update={"deputy_max_days": 365})
    await flow.touch("u-dep", **REVIEWER)
    start = datetime.now(UTC) + timedelta(days=1)
    recorded = await _name_deputy(flow, start, timedelta(days=300))
    assert recorded.status_code == 201, recorded.text
    ctx.settings = ctx.settings.model_copy(update={"deputy_max_days": 30})
    refused = await _name_deputy(flow, start, timedelta(days=31))
    assert refused.status_code == 422
    listed = await flow.api.request("GET", "/api/v1/me/deputies", flow.REVIEWER, claims=REVIEWER)
    (entry,) = listed.json()
    assert entry["valid_until"] == recorded.json()["valid_until"]


async def test_the_trail_names_the_deputy_only_by_pseudonym(flow: Any, ctx: AppContext) -> None:
    """``deputy.added`` keeps the deputy out of the trail in clear, like the actor."""
    await flow.touch("u-dep", **REVIEWER)
    start = datetime.now(UTC) + timedelta(days=1)
    added = await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        flow.REVIEWER,
        claims=_fresh(REVIEWER),
        json={
            "deputy_sub": "u-dep",
            "roles": ["team_reviewer"],
            "valid_from": start.isoformat(),
            "valid_until": (start + timedelta(days=3)).isoformat(),
        },
    )
    assert added.status_code == 201, added.text
    async with ctx.db.session() as session:
        events = (await session.execute(select(TrailEvent))).scalars().all()
    bodies = [e.body for e in events if e.event_type == "deputy.added"]
    assert len(bodies) == 1
    assert "u-dep" not in str(bodies[0])
    assert bodies[0]["data"]["deputy"] == ctx.trail.pseudonym("acme", "u-dep")


async def test_deputy_candidates_and_unknown_person(flow: Any) -> None:
    """UI-14: people to choose from instead of a raw account id, and a clear unknown error."""
    await flow.touch("u-dep", **REVIEWER)
    await flow.touch("u-dpo", roles=("dpo",))
    await flow.touch("u-nobody")
    listed = await flow.api.request(
        "GET", "/api/v1/me/deputies/candidates", flow.REVIEWER, claims=REVIEWER
    )
    assert listed.status_code == 200, listed.text
    subs = {c["sub"]: c["roles"] for c in listed.json()}
    # Only holders of a role the caller holds, only the shared roles, never the caller.
    assert subs.get("u-dep") == ["team_reviewer"]
    assert "u-dpo" not in subs
    assert "u-nobody" not in subs
    assert flow.REVIEWER not in subs
    # Without a review role the list is empty.
    plain = await flow.api.request("GET", "/api/v1/me/deputies/candidates", "u-nobody")
    assert plain.status_code == 200
    assert plain.json() == []

    now = datetime.now(UTC) - timedelta(minutes=5)
    period = {"valid_from": now.isoformat(), "valid_until": (now + timedelta(days=7)).isoformat()}
    unknown = await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        flow.REVIEWER,
        claims=_fresh(REVIEWER),
        json={"deputy_sub": "someone@example.org", "roles": ["team_reviewer"], **period},
    )
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "deputy_unknown"
