"""Review workspace (ADR-0065): release summary, actionable roles and deciders.

The queue and the review header tell equal app names apart and say who asked
for the review, by display name only. ``my_roles`` offers only the roles the
caller may really act under, and the requester never gets one.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import Review

REVIEWER = {
    "roles": ("team_reviewer",),
    "qual": "Q4",
    "person": "p-carol",
    "name": "Carol Reviewer",
}


async def _setup(flow: Any) -> tuple[str, dict[str, Any], dict[str, Any]]:
    await flow.touch(flow.AUTHOR, **flow.author_claims(name="Alice Author"))
    app_id, release = await flow.shared_app_in_review()
    await flow.touch(flow.REVIEWER, **REVIEWER)
    review = await flow.review_of(release["id"], **REVIEWER)
    return app_id, release, review


async def test_queue_names_release_requester_and_data(flow: Any) -> None:
    _, release, review = await _setup(flow)
    assert review["release_number"] == release["number"]
    assert review["team"] == "controlling"
    assert review["data_class"] == release["data_class"]
    assert review["requested_by_name"] == "Alice Author"
    assert review["purpose"] == "KPIs"
    assert review["reach"] == "team"
    assert review["my_roles"] == ["team_reviewer"]
    queue = await flow.api.request("GET", "/api/v1/reviews", flow.REVIEWER, claims=REVIEWER)
    # people are named, never identified by subject id
    assert flow.AUTHOR not in queue.text


async def test_requester_and_readers_get_no_role(flow: Any) -> None:
    _, _, review = await _setup(flow)
    author = flow.author_claims(roles=("team_reviewer",), qual="Q4")
    mine = await flow.api.request(
        "GET", f"/api/v1/reviews/{review['id']}", flow.AUTHOR, claims=author
    )
    assert mine.status_code == 200, mine.text
    assert mine.json()["my_roles"] == []
    auditor = {"roles": ("auditor",)}
    read = await flow.api.request(
        "GET", f"/api/v1/reviews/{review['id']}", "u-audit", claims=auditor
    )
    assert read.status_code == 200, read.text
    assert read.json()["my_roles"] == []
    # a data owner is not offered a role this review does not need
    owner = {"roles": ("data_owner",), "qual": "Q4"}
    other = await flow.api.request("GET", f"/api/v1/reviews/{review['id']}", "u-dora", claims=owner)
    assert other.status_code == 404 or other.json()["my_roles"] == []


async def test_decisions_name_the_decider_and_close_the_roles(flow: Any) -> None:
    _, _, review = await _setup(flow)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["my_roles"] == []
    assert [(d["role"], d["decided_by_name"]) for d in body["decisions"]] == [
        ("team_reviewer", "Carol Reviewer")
    ]
    assert flow.REVIEWER not in approved.text


async def _diff(flow: Any, app_id: str, sha: str, sub: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/commits/{sha}/diff", sub, claims=claims
    )


async def test_reviewer_reads_the_code_diff_of_the_release_under_review_only(flow: Any) -> None:
    app_id, release, review = await _setup(flow)
    sha = release["commit_sha"]
    seen = await _diff(flow, app_id, sha, flow.REVIEWER, REVIEWER)
    assert seen.status_code == 200, seen.text
    assert any(f["path"] == "papaia-studio.yaml" for f in seen.json()["files"])

    # Not other commits: a draft commit after the release stays closed.
    draft = await flow.commit(app_id, {"notes.md": "unreleased"})
    assert (await _diff(flow, app_id, draft, flow.REVIEWER, REVIEWER)).status_code == 404
    # Not people who cannot decide this review.
    outsider = {"groups": ("sales",), "qual": "Q3", "person": "p-sam"}
    await flow.touch("u-sam", **outsider)
    assert (await _diff(flow, app_id, sha, "u-sam", outsider)).status_code == 404
    # Not the requester's colleague holding a role this review does not need.
    owner = {"roles": ("data_owner",), "qual": "Q4", "person": "p-dora"}
    await flow.touch("u-dora", **owner)
    assert (await _diff(flow, app_id, sha, "u-dora", owner)).status_code == 404
    # And not after the decision.
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text
    assert (await _diff(flow, app_id, sha, flow.REVIEWER, REVIEWER)).status_code == 404


async def test_request_changes_returns_the_release_to_the_author(
    flow: Any, ctx: AppContext
) -> None:
    app_id, release, review = await _setup(flow)
    path = f"/api/v1/reviews/{review['id']}:request-changes"
    short = await flow.api.request(
        "POST", path, flow.REVIEWER, claims=REVIEWER, json={"role": "team_reviewer", "comment": "x"}
    )
    assert short.status_code == 422
    author = flow.author_claims(roles=("team_reviewer",), qual="Q4")
    own = await flow.api.request(
        "POST", path, flow.AUTHOR, claims=author, json={"role": "team_reviewer", "comment": "Fine"}
    )
    assert own.status_code == 403, own.text

    returned = await flow.api.request(
        "POST",
        path,
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "comment": "Please name the purpose more precisely"},
    )
    assert returned.status_code == 200, returned.text
    body = returned.json()
    assert body["status"] == "returned"
    assert [(d["role"], d["decision"]) for d in body["decisions"]] == [("team_reviewer", "changes")]
    detail = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/releases/{release['id']}",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert detail.json()["status"] == "returned"
    app = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert app.json()["state"] == "draft"
    assert app.json()["current_release_id"] is None
    listed = await flow.api.request(
        "GET", "/api/v1/reviews?status=returned", flow.REVIEWER, claims=REVIEWER
    )
    assert [r["id"] for r in listed.json()["items"]] == [review["id"]]
    again = await flow.api.request(
        "POST",
        path,
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "comment": "Again"},
    )
    assert again.status_code == 409
    async with ctx.db.session() as session:
        types = [e.event_type async for e in ctx.trail.iter_events(session, "acme")]
    assert "review.changes_requested" in types


async def test_post_and_sample_reviews_cannot_be_returned(flow: Any, ctx: AppContext) -> None:
    _, _, review = await _setup(flow)
    async with ctx.db.session() as session:
        await session.execute(
            update(Review).where(Review.id == uuid.UUID(review["id"])).values(kind="sample")
        )
    refused = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:request-changes",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "comment": "Please change"},
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "review_not_returnable"
