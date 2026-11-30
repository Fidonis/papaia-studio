"""Separation of duties cannot be bypassed through roles, second accounts or delegation."""

from __future__ import annotations

from typing import Any

from papaia_studio_control_plane.context import AppContext

REVIEWER_ROLES = {"roles": ("team_reviewer",), "qual": "Q4"}


async def _approve(flow: Any, review_id: str, sub: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review_id}:approve",
        sub,
        claims=claims,
        json={"role": "team_reviewer"},
    )


async def test_author_cannot_approve_own_release(flow: Any, ctx: AppContext) -> None:
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    response = await _approve(flow, review["id"], flow.AUTHOR, author)
    assert response.status_code == 403, response.text
    assert response.json()["reason_code"] == "separation_of_duties"
    async with ctx.db.session() as session:
        types = [e.event_type async for e in ctx.trail.iter_events(session, "acme")]
    assert "review.sod_denied" in types


async def test_second_account_of_author_is_rejected(flow: Any) -> None:
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    # Same natural person (ty_person), different account: an admin account of the author.
    linked = {**REVIEWER_ROLES, "person": f"p-{flow.AUTHOR}"}
    await flow.touch("u-alice-admin", **linked)
    response = await _approve(flow, review["id"], "u-alice-admin", linked)
    assert response.status_code == 403, response.text
    assert response.json()["reason_code"] == "separation_of_duties"


async def test_delegation_to_author_is_rejected(flow: Any) -> None:
    _, release = await flow.shared_app_in_review()
    reviewer = {**REVIEWER_ROLES, "person": "p-carol"}
    await flow.touch(flow.REVIEWER, **reviewer)
    review = await flow.review_of(release["id"], **reviewer)
    delegated = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:delegate",
        flow.REVIEWER,
        claims=reviewer,
        json={"role": "team_reviewer", "to": flow.AUTHOR},
    )
    # The delegation itself is recorded; approving through it must still fail.
    assert delegated.status_code == 200, delegated.text
    response = await _approve(flow, review["id"], flow.AUTHOR, flow.author_claims(qual="Q4"))
    assert response.status_code == 403, response.text
    assert response.json()["reason_code"] == "separation_of_duties"


async def test_role_delegated_by_an_involved_person_cannot_approve(flow: Any) -> None:
    """Team-role detour: the author holds the reviewer role and hands it to a colleague."""
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    # Q4 but outside the team: Frank can act as team reviewer only through the delegation.
    colleague = {"groups": ("sales",), "qual": "Q4", "person": "p-frank"}
    await flow.touch("u-frank", **colleague)
    delegated = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:delegate",
        flow.AUTHOR,
        claims=author,
        json={"role": "team_reviewer", "to": "u-frank"},
    )
    assert delegated.status_code == 200, delegated.text
    response = await _approve(flow, review["id"], "u-frank", colleague)
    assert response.status_code == 403, response.text
    assert response.json()["reason_code"] == "separation_of_duties"


async def test_deputy_owner_who_wrote_nothing_may_approve(flow: Any) -> None:
    """Ownership alone is not involvement: only the requester and the commit authors are."""
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    deputy = {**flow.author_claims(flow.DEPUTY), **REVIEWER_ROLES}
    response = await _approve(flow, review["id"], flow.DEPUTY, deputy)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"


async def test_reviewer_without_role_or_q4_cannot_approve(flow: Any) -> None:
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    stranger = {"roles": (), "qual": "Q2", "person": "p-dave"}
    await flow.touch("u-dave", **stranger)
    response = await _approve(flow, review["id"], "u-dave", stranger)
    assert response.status_code in {403, 404}, response.text


async def test_raw_principal_headers_are_never_trusted(flow: Any) -> None:
    response = await flow.api.client.get(
        "/api/v1/me", headers={"X-Papaia-Studio-Principal": "u-alice", "X-User": "u-alice"}
    )
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
