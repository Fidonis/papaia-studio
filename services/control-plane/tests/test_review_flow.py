"""End-to-end: draft -> commit -> release request -> review -> promotion -> rollback."""

from __future__ import annotations

from typing import Any

from papaia_studio_control_plane.context import AppContext


async def _trail_types(ctx: AppContext, tenant: str = "acme") -> list[str]:
    async with ctx.db.session() as session:
        return [e.event_type async for e in ctx.trail.iter_events(session, tenant)]


async def test_review_approval_promotes_release(flow: Any, ctx: AppContext) -> None:
    app_id, release = await flow.shared_app_in_review()
    assert release["tier"] in {"T", "D", "S"}
    assert any(c["kind"] for c in release["diff"])

    app = (
        await flow.api.request(
            "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
        )
    ).json()
    assert app["state"] == "in_review"

    reviewer = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
    await flow.touch(flow.REVIEWER, **reviewer)
    review = await flow.review_of(release["id"], **reviewer)
    assert "team_reviewer" in review["required_roles"]

    diff = await flow.api.request(
        "GET", f"/api/v1/reviews/{review['id']}/diff", flow.REVIEWER, claims=reviewer
    )
    assert diff.status_code == 200, diff.text
    assert diff.json()["changes"]
    # typed for the console: every change names op and tier, the ampel inputs are present
    changes = diff.json()["changes"]
    assert all(c["op"] in {"added", "removed", "changed"} and c["tier"] for c in changes)
    assert diff.json()["blocked"] is False and isinstance(diff.json()["counts"], dict)

    claim = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:claim",
        flow.REVIEWER,
        claims=reviewer,
        json={"role": "team_reviewer"},
    )
    assert claim.status_code == 200, claim.text
    assert claim.json()["claimed_by"] == flow.REVIEWER

    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=reviewer,
        json={"role": "team_reviewer", "comment": "Looks fine"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"

    detail = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/releases/{release['id']}",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert detail.json()["status"] == "promoted" or detail.json()["promoted_at"] is not None
    app = (
        await flow.api.request(
            "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
        )
    ).json()
    assert app["state"] == "released"
    assert app["current_release_id"] == release["id"]

    types = await _trail_types(ctx)
    for expected in ("release.requested", "review.created", "review.approved", "release.promoted"):
        assert expected in types, types


async def test_reject_keeps_app_out_of_production(flow: Any) -> None:
    app_id, release = await flow.shared_app_in_review()
    reviewer = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
    await flow.touch(flow.REVIEWER, **reviewer)
    review = await flow.review_of(release["id"], **reviewer)
    rejected = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:reject",
        flow.REVIEWER,
        claims=reviewer,
        json={"role": "team_reviewer", "reason": "Uses the wrong view"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    app = (
        await flow.api.request(
            "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
        )
    ).json()
    assert app["current_release_id"] is None


async def test_private_app_releases_without_review(flow: Any) -> None:
    app = await flow.create_app("calc")
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["tier"] == "G"
    assert body["status"] in {"approved", "promoted"}
    app_now = (
        await flow.api.request(
            "GET", f"/api/v1/apps/{app['id']}", flow.AUTHOR, claims=flow.author_claims()
        )
    ).json()
    assert app_now["current_release_id"] == body["id"]


async def test_release_is_reproducible_and_immutable(flow: Any, ctx: AppContext) -> None:
    app = await flow.create_app("calc")
    first = (await flow.request_release(app["id"])).json()
    again = (await flow.request_release(app["id"])).json()
    assert first["digest"] == again["digest"]
    assert again["number"] == first["number"] + 1
    files = ctx.bundles.read("acme", first["digest"])
    assert "papaia-studio.yaml" in files


async def test_app_users_see_only_the_released_commit(flow: Any) -> None:
    """Drafts, history and commit messages stay with owners and compliance readers."""
    app_id, release = await flow.shared_app_in_review()
    reviewer = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
    await flow.touch(flow.REVIEWER, **reviewer)
    review = await flow.review_of(release["id"], **reviewer)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=reviewer,
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text
    draft_sha = await flow.commit(app_id, {"notes.md": "unreleased idea"})
    viewer = "u-viewer"
    viewer_claims = {"groups": ("controlling",)}
    assert (
        await flow.api.request("GET", f"/api/v1/apps/{app_id}", viewer, claims=viewer_claims)
    ).status_code == 200
    commits = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/commits", viewer, claims=viewer_claims
    )
    assert commits.status_code == 404
    released = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/commits/{release['commit_sha']}/files",
        viewer,
        claims=viewer_claims,
    )
    assert released.status_code == 200, released.text
    draft = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/commits/{draft_sha}/files", viewer, claims=viewer_claims
    )
    assert draft.status_code == 404
    owner = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/commits", flow.AUTHOR, claims=flow.author_claims()
    )
    assert owner.status_code == 200
