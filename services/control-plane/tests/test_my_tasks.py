"""``GET /me/tasks`` (ADR-0066): second-person work as ``papaia.task-item/1``.

Each test checks who sees an item and who does not: the person who started
the work never gets it as a task, and roles that cannot decide never see it.
"""

from __future__ import annotations

import os
from datetime import timedelta
from typing import Any

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import PolicyVersion, ReviewerDeputy, SubjectRequest

REVIEWER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
KILL = {"roles": ("killswitch",)}
ADMIN = {"roles": ("platform_admin",)}


async def _tasks(flow: Any, sub: str, claims: dict[str, Any]) -> list[dict[str, Any]]:
    response = await flow.api.request("GET", "/api/v1/me/tasks", sub, claims=claims)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["format"] == "papaia.task-item/1"
    items: list[dict[str, Any]] = body["tasks"]
    for item in items:
        assert item["format"] == "papaia.task-item/1"
        assert item["source"] == "studio"
        assert item["decide"]["one_click"] is False
        assert item["href"].startswith("/")
    return items


async def test_reviews_reach_the_reviewer_but_never_the_requester(flow: Any) -> None:
    _, release = await flow.shared_app_in_review()
    await flow.touch(flow.REVIEWER, **REVIEWER)
    items = await _tasks(flow, flow.REVIEWER, REVIEWER)
    (item,) = [i for i in items if i["kind"] == "review"]
    assert item["ref"]["release_id"] == release["id"]
    assert item["title"]["de"].startswith("Prüfung: ")
    assert item["risk_level"] == release["tier"]
    assert item["due_at"] is not None
    assert flow.AUTHOR not in str(items)

    author = flow.author_claims(roles=("team_reviewer",), qual="Q4")
    assert [i for i in await _tasks(flow, flow.AUTHOR, author) if i["kind"] == "review"] == []
    auditor = {"roles": ("auditor",)}
    assert await _tasks(flow, "u-audit", auditor) == []
    nobody = {"groups": ("sales",), "qual": "Q1"}
    assert await _tasks(flow, "u-nobody", nobody) == []


async def test_kill_switch_confirmation_goes_to_the_second_person(flow: Any) -> None:
    app = await flow.create_app("calc")
    triggered = await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "app", "target": app["id"], "reason": "Suspicious exports"},
    )
    assert triggered.status_code == 201, triggered.text
    (item,) = await _tasks(flow, "u-ops2", KILL)
    assert item["kind"] == "kill_confirmation"
    assert item["subject"] == "KPI board"
    assert item["href"] == "/admin/emergency-stop"
    assert await _tasks(flow, "u-ops", KILL) == []
    assert await _tasks(flow, "u-admin", ADMIN) == []
    confirmed = await flow.api.request(
        "POST", f"/api/v1/killswitches/{triggered.json()['id']}:confirm", "u-ops2", claims=KILL
    )
    assert confirmed.status_code == 200, confirmed.text
    assert await _tasks(flow, "u-ops2", KILL) == []


async def test_policy_proposals_and_privacy_requests_need_another_person(
    flow: Any, ctx: AppContext
) -> None:
    async with ctx.db.session() as session:
        session.add(
            PolicyVersion(
                tenant_id="acme",
                kind="preset",
                version=99,
                name="strict",
                content="name: strict\n",
                content_hash="0" * 64,
                status="proposed",
                proposed_by="u-admin1",
            )
        )
        session.add(
            SubjectRequest(
                tenant_id="acme",
                reference="REQ-1 Jane Doe",
                kind="access",
                status="searched",
                nonce=os.urandom(12),
                identifiers_ciphertext=b"x",
                results=[],
                created_by="u-priv1",
            )
        )
    (policy,) = await _tasks(flow, "u-admin2", ADMIN)
    assert policy["kind"] == "policy_change"
    assert await _tasks(flow, "u-admin1", ADMIN) == []
    privacy = {"roles": ("privacy_coordinator",)}
    (request,) = await _tasks(flow, "u-priv2", privacy)
    assert request["kind"] == "privacy_request"
    # the reference may name the person concerned; it never leaves the privacy page
    assert "Jane" not in str(request)
    assert await _tasks(flow, "u-priv1", privacy) == []
    assert await _tasks(flow, "u-dpo", {"roles": ("dpo_reader",)}) == []


async def test_deputy_sees_overdue_reviews_of_the_person_they_stand_in_for(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    _, release = await flow.shared_app_in_review()
    await flow.touch(flow.REVIEWER, **REVIEWER)
    review = await flow.review_of(release["id"], **REVIEWER)
    claim = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:claim",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer"},
    )
    assert claim.status_code == 200, claim.text
    async with ctx.db.session() as session:
        session.add(
            ReviewerDeputy(
                tenant_id="acme",
                principal_sub=flow.REVIEWER,
                deputy_sub="u-dan",
                roles=["team_reviewer"],
                valid_from=clock.now - timedelta(days=1),
                valid_until=clock.now + timedelta(days=60),
            )
        )
    dan = {"groups": ("sales",), "qual": "Q3", "person": "p-dan"}
    assert await _tasks(flow, "u-dan", dan) == []  # not overdue yet
    clock.now += timedelta(days=30)
    (item,) = await _tasks(flow, "u-dan", dan)
    assert item["kind"] == "deputy_review"
    assert item["href"] == f"/reviews/{review['id']}"
    # someone without a deputy record sees nothing
    assert await _tasks(flow, "u-eve", dan) == []
