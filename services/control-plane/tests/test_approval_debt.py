"""A version that went live before its review stays owed a review (ADR-0108).

Small organisations let versions go live first. The open review must survive
the next version, the comparison must not start from a version nobody approved,
and a version nobody looked at is never called reviewed.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import App, Release, Review, TrailEvent
from papaia_studio_control_plane.services.lifecycle import run_post_review_revert

TEAM = "controlling"
PEER = "u-paul"
PEER_CLAIMS: dict[str, Any] = {"qual": "Q2", "person": "p-paul", "groups": (TEAM,)}


def _manifest(slug: str, *, view: bool = False, reach: str = "team") -> str:
    visibility = {"reach": "team", "groups": [TEAM]} if reach == "team" else {"reach": reach}
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "KPIs"},
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": visibility,
                "permissions": [{"kind": "view", "view": "open-orders"}] if view else [],
            },
        },
        sort_keys=False,
    )


@pytest.fixture
def small(ctx: AppContext) -> AppContext:
    """The preset that lets T and H go live before the review (peer, 14 days, back to private)."""
    ctx.settings = ctx.settings.model_copy(update={"default_preset": "small"})
    return ctx


async def _app(flow: Any, slug: str = "board") -> str:
    await flow.register_view()
    app = await flow.create_app(slug)
    await flow.set_owners(app["id"])
    return str(app["id"])


async def _release(flow: Any, app_id: str, files: dict[str, str]) -> dict[str, Any]:
    await flow.commit(app_id, files)
    response = await flow.request_release(app_id)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _reviews(ctx: AppContext, app_id: str) -> list[Review]:
    async with ctx.db.session() as session:
        rows = await session.execute(
            select(Review)
            .join(Release, Release.id == Review.release_id)
            .where(Review.app_id == uuid.UUID(app_id))
            .order_by(Release.number, Review.created_at)
        )
        return list(rows.scalars())


async def _set_due(ctx: AppContext, review_id: uuid.UUID, due: datetime) -> None:
    async with ctx.db.session() as session:
        row = await session.get(Review, review_id)
        assert row is not None
        row.due_at = due


async def _decide(flow: Any, review_id: Any, action: str = "approve") -> Any:
    await flow.touch(PEER, **PEER_CLAIMS)
    body = {"role": "peer"} | ({"reason": "Not like this"} if action == "reject" else {})
    return await flow.api.request(
        "POST", f"/api/v1/reviews/{review_id}:{action}", PEER, claims=PEER_CLAIMS, json=body
    )


async def _status(flow: Any, slug: str = "board") -> str:
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{slug}/launch", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return str(response.json()["status"])


async def test_the_open_review_passes_to_the_next_version(flow: Any, small: AppContext) -> None:
    """Defect a: a harmless second version made the open review of the first pointless."""
    app_id = await _app(flow)
    first = await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board")})
    assert first["status"] == "approved"
    [owed] = await _reviews(small, app_id)
    deadline = owed.due_at - timedelta(days=5)
    await _set_due(small, owed.id, deadline)

    second = await _release(flow, app_id, {"index.html": "<!doctype html><title>New</title>"})
    old, now = await _reviews(small, app_id)
    assert (old.status, now.status) == ("superseded", "open")
    assert str(now.release_id) == second["id"] and now.kind == "post"
    assert now.due_at == deadline  # no new period
    assert await _status(flow) == "post_review_pending"
    async with small.db.session() as session:
        types = (await session.execute(select(TrailEvent.event_type))).scalars().all()
    assert "review.passed_on" in types

    assert (await _decide(flow, now.id)).status_code == 200
    assert await _status(flow) == "reviewed"
    third = await _release(flow, app_id, {"index.html": "<!doctype html><title>Third</title>"})
    assert third["status"] == "approved"
    assert not [
        r for r in await _reviews(small, app_id) if r.status == "open" and r.kind != "sample"
    ]


async def test_overdue_turns_the_running_version_back(flow: Any, small: AppContext) -> None:
    """Defect a: an overdue review acts on the version that runs now."""
    app_id = await _app(flow)
    await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board")})
    second = await _release(flow, app_id, {"index.html": "<!doctype html><title>New</title>"})
    owed = (await _reviews(small, app_id))[-1]
    await _set_due(small, owed.id, small.clock() - timedelta(days=1))
    async with small.db.session() as session:
        assert await run_post_review_revert(small, session, small.clock()) == 1
    async with small.db.session() as session:
        app = await session.get(App, uuid.UUID(app_id))
        assert app is not None and app.reach == "private"
        private = await session.get(Release, app.current_release_id)
        assert private is not None and private.digest == second["digest"]


async def test_a_successor_from_before_the_update_is_turned_back_too(
    flow: Any, small: AppContext
) -> None:
    """Rows of an earlier image: the successor went live, the open review stayed behind."""
    app_id = await _app(flow)
    await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board")})
    second = await _release(flow, app_id, {"index.html": "<!doctype html><title>New</title>"})
    old, new = await _reviews(small, app_id)
    async with small.db.session() as session:
        row = await session.get(Review, new.id)
        await session.delete(row)
        stale = await session.get(Review, old.id)
        release = await session.get(Release, uuid.UUID(second["id"]))
        assert stale is not None and release is not None
        stale.status, stale.closed_at = "open", None
        stale.due_at = small.clock() - timedelta(days=1)
        release.risk = {k: v for k, v in release.risk.items() if k != "compared_with"}
        release.diff = []
    assert await _status(flow) == "post_review_pending"
    async with small.db.session() as session:
        assert await run_post_review_revert(small, session, small.clock()) == 1


async def test_a_passed_period_is_not_renewed(flow: Any, small: AppContext) -> None:
    """After the period the next version is reviewed before it goes live."""
    app_id = await _app(flow)
    await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board")})
    [owed] = await _reviews(small, app_id)
    await _set_due(small, owed.id, small.clock() - timedelta(days=1))
    async with small.db.session() as session:
        assert await run_post_review_revert(small, session, small.clock()) == 1
    again = await _release(flow, app_id, {"index.html": "<!doctype html><title>Again</title>"})
    assert again["status"] == "pending_review"
    review = (await _reviews(small, app_id))[-1]
    assert (await _decide(flow, review.id)).status_code == 200
    assert [r.status for r in await _reviews(small, app_id)] == ["superseded", "approved"]
    assert await _status(flow) == "reviewed"


async def test_the_next_review_shows_what_nobody_approved(flow: Any, small: AppContext) -> None:
    """Defect b: the comparison starts from the last version that met its requirement."""
    app_id = await _app(flow)
    await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board")})
    [first] = await _reviews(small, app_id)
    assert (await _decide(flow, first.id)).status_code == 200
    added = await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board", view=True)})
    assert {c["subject"] for c in added["diff"]} == {"view:open-orders"}
    after = await _release(flow, app_id, {"index.html": "<!doctype html><title>New</title>"})
    assert {c["subject"] for c in after["diff"]} == {"view:open-orders"}
    preview = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/drafts/main/publish-preview",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert preview.status_code == 200, preview.text
    assert {c["subject"] for c in preview.json()["capability_diff"]} == {"view:open-orders"}
    assert preview.json()["outcome"] == "post_review"


async def test_a_colleague_decides_as_peer(flow: Any, small: AppContext) -> None:
    """Defect c: ``peer`` was refused by the request schema."""
    app_id = await _app(flow)
    await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board")})
    [review] = await _reviews(small, app_id)
    await flow.touch(PEER, **PEER_CLAIMS)
    mine = await flow.api.request("GET", "/api/v1/qualifications/me", PEER, claims=PEER_CLAIMS)
    assert mine.json()["reviewer"] is True
    claimed = await _decide(flow, review.id, "claim")
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["my_roles"] == ["peer"]
    approved = await _decide(flow, review.id)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"


async def test_who_has_no_reviews_is_no_reviewer(flow: Any) -> None:
    claims = {"qual": "Q2", "groups": (TEAM,)}
    answer = await flow.api.request("GET", "/api/v1/qualifications/me", PEER, claims=claims)
    assert answer.json()["reviewer"] is False


async def test_a_team_version_nobody_reviewed_is_not_called_reviewed(
    flow: Any, ctx: AppContext
) -> None:
    """Defect e: a live team version without any review showed "reviewed"."""
    app_id = await _app(flow)
    await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board", reach="private")})
    async with ctx.db.session() as session:
        release = (await session.execute(select(Release))).scalar_one()
        manifest = dict(release.manifest)
        manifest["spec"] = {**manifest["spec"], "visibility": {"reach": "team", "groups": [TEAM]}}
        release.manifest = manifest
    assert await _status(flow) == "no_approval_needed"


async def test_a_rejected_live_version_says_so(flow: Any, small: AppContext) -> None:
    app_id = await _app(flow)
    await _release(flow, app_id, {"papaia-studio.yaml": _manifest("board")})
    [review] = await _reviews(small, app_id)
    assert (await _decide(flow, review.id, "reject")).status_code == 200
    assert await _status(flow) == "rejected"
