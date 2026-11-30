"""Withdrawing a release request that still waits for review (ADR-0062).

Withdrawing only narrows: the release never goes live, the review leaves the
reviewers' queue, the app returns to draft (or its live release), and the step
is on the governance trail. Only owners may do it, only while the request is
pending, and never through a bearer channel.
"""

from __future__ import annotations

from typing import Any

from papaia_studio_control_plane.context import AppContext

Flow = Any
REVIEWER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}


def _path(app_id: str, release_id: str) -> str:
    return f"/api/v1/apps/{app_id}/releases/{release_id}:withdraw"


async def _open_reviews(flow: Flow, release_id: str) -> list[dict[str, Any]]:
    await flow.touch(flow.REVIEWER, **REVIEWER)
    response = await flow.api.request("GET", "/api/v1/reviews", flow.REVIEWER, claims=REVIEWER)
    assert response.status_code == 200, response.text
    return [r for r in response.json()["items"] if r["release_id"] == release_id]


async def _trail_types(ctx: AppContext) -> list[str]:
    async with ctx.db.session() as session:
        return [str(e.event_type) async for e in ctx.trail.iter_events(session, "acme")]


async def test_owner_withdraws_a_pending_request(flow: Flow, ctx: AppContext) -> None:
    app_id, release = await flow.shared_app_in_review("lending")
    assert await _open_reviews(flow, release["id"])
    response = await flow.api.request(
        "POST", _path(app_id, release["id"]), flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "withdrawn"
    assert await _open_reviews(flow, release["id"]) == []
    app = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert app.json()["state"] == "draft"
    assert app.json()["current_release_id"] is None
    assert "release.withdrawn" in await _trail_types(ctx)
    # A new request is possible afterwards.
    again = await flow.request_release(app_id)
    assert again.status_code == 201, again.text


async def test_deputy_may_withdraw(flow: Flow) -> None:
    app_id, release = await flow.shared_app_in_review("lending")
    response = await flow.api.request(
        "POST", _path(app_id, release["id"]), flow.DEPUTY, claims=flow.author_claims(flow.DEPUTY)
    )
    assert response.status_code == 200, response.text


async def test_others_cannot_withdraw(flow: Flow, ctx: AppContext) -> None:
    app_id, release = await flow.shared_app_in_review("lending")
    before = await _trail_types(ctx)
    for sub, claims in (("u-mallory", flow.author_claims("u-mallory")), (flow.REVIEWER, REVIEWER)):
        await flow.touch(sub, **claims)
        response = await flow.api.request("POST", _path(app_id, release["id"]), sub, claims=claims)
        assert response.status_code in {403, 404}, (sub, response.text)
    assert await _open_reviews(flow, release["id"])
    assert await _trail_types(ctx) == before


async def test_only_pending_requests_can_be_withdrawn(flow: Flow) -> None:
    app_id, release = await flow.shared_app_in_review("lending")
    first = await flow.api.request(
        "POST", _path(app_id, release["id"]), flow.AUTHOR, claims=flow.author_claims()
    )
    assert first.status_code == 200, first.text
    second = await flow.api.request(
        "POST", _path(app_id, release["id"]), flow.AUTHOR, claims=flow.author_claims()
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "release_not_pending"


async def test_bearer_channels_cannot_withdraw(flow: Flow) -> None:
    app_id, release = await flow.shared_app_in_review("lending")
    for channel in ("cli", "builder"):
        claims = {**flow.author_claims(), "ty_channel": channel}
        response = await flow.api.request(
            "POST", _path(app_id, release["id"]), flow.AUTHOR, claims=claims
        )
        assert response.status_code == 403, (channel, response.text)
    assert await _open_reviews(flow, release["id"])
