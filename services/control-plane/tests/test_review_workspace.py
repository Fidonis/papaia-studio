"""Review workspace (ADR-0065): release summary, actionable roles and deciders.

The queue and the review header tell equal app names apart and say who asked
for the review, by display name only. ``my_roles`` offers only the roles the
caller may really act under, and the requester never gets one.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import Release, Review

TEAM = "controlling"
MANIFEST = """
apiVersion: papaia-studio/v1
kind: App
metadata: {slug: kpi-board, name: KPI board, team: controlling, purpose: KPIs}
spec:
  runtime: static
  entry: index.html
  visibility: {reach: REACH, groups: [controlling]}
  permissions: [{kind: view, view: open-orders}]
"""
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


async def _code(flow: Any, review_id: str, sub: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request(
        "GET", f"/api/v1/reviews/{review_id}/code-diff", sub, claims=claims
    )


def _added(body: dict[str, Any], path: str) -> list[str]:
    (file,) = [f for f in body["files"] if f["path"] == path]
    return [line["text"] for h in file["hunks"] for line in h["lines"] if line["op"] == "+"]


async def test_the_reviewer_sees_every_change_since_the_last_approved_version(
    flow: Any, ctx: AppContext
) -> None:
    """Not only the last saved step, which can be a harmless one (audience, data sheet)."""
    await flow.touch(flow.AUTHOR, **flow.author_claims())
    await flow.touch(flow.REVIEWER, **REVIEWER)
    await flow.register_view()
    app = await flow.create_app("kpi-board")
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"texts.json": '{"text": "first"}\n'})
    await flow.commit(app["id"], {"papaia-studio.yaml": MANIFEST.replace("REACH", "team")})
    release = (await flow.request_release(app["id"])).json()
    review = await flow.review_of(release["id"], **REVIEWER)
    first = await _code(flow, review["id"], flow.REVIEWER, REVIEWER)
    assert first.status_code == 200, first.text
    # The first version: every file, although the last commit changed only the manifest.
    assert (first.json()["release_number"], first.json()["base_release_number"]) == (1, None)
    assert _added(first.json(), "texts.json") == ['{"text": "first"}']
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer"},
    )
    assert approved.status_code == 200, approved.text

    # A text change goes live without a review; nobody has looked at it.
    await flow.commit(app["id"], {"texts.json": '{"text": "enter your password"}\n'})
    unseen = (await flow.request_release(app["id"])).json()
    assert unseen["status"] == "approved", unseen
    wider = MANIFEST.replace("REACH", "department")
    await flow.commit(app["id"], {"papaia-studio.yaml": wider})
    third = (await flow.request_release(app["id"])).json()
    assert third["status"] == "pending_review", third
    async with ctx.db.session() as session:
        row = (
            await session.execute(select(Review).where(Review.release_id == uuid.UUID(third["id"])))
        ).scalar_one()
    seen = await _code(flow, str(row.id), "u-audit", {"roles": ("auditor",)})
    assert seen.status_code == 200, seen.text
    assert (seen.json()["release_number"], seen.json()["base_release_number"]) == (3, 1)
    assert _added(seen.json(), "texts.json") == ['{"text": "enter your password"}']
    assert _added(seen.json(), "papaia-studio.yaml")
    # Whoever may not decide the review gets the answer of an unknown one.
    assert (await _code(flow, str(row.id), "u-sam", {"qual": "Q3"})).status_code == 404


async def test_nobody_approves_code_they_put_live_without_a_review(flow: Any) -> None:
    """Authors count since the last approved version, like the changes the reviewer sees."""
    second = flow.author_claims(flow.DEPUTY) | {"roles": ("team_reviewer",), "qual": "Q4"}
    await flow.touch(flow.AUTHOR, **flow.author_claims())
    await flow.touch(flow.DEPUTY, **second)
    await flow.register_view()
    app = await flow.create_app("kpi-board")
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": MANIFEST.replace("REACH", "private")})
    await flow.commit(app["id"], {"texts.json": '{"text": "mine"}\n'}, sub=flow.DEPUTY)
    live = (await flow.request_release(app["id"])).json()
    assert live["status"] == "approved", live
    await flow.commit(app["id"], {"papaia-studio.yaml": MANIFEST.replace("REACH", "team")})
    wider = (await flow.request_release(app["id"])).json()
    assert wider["status"] == "pending_review", wider
    review = await flow.review_of(wider["id"], sub=flow.DEPUTY, **second)
    response = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.DEPUTY,
        claims=second,
        json={"role": "team_reviewer"},
    )
    assert response.status_code == 403, response.text
    assert response.json()["reason_code"] == "separation_of_duties"


async def test_the_author_reads_who_must_approve_and_why_it_was_refused(flow: Any) -> None:
    app_id, release, review = await _setup(flow)

    async def releases(sub: str, claims: dict[str, Any]) -> Any:
        return await flow.api.request("GET", f"/api/v1/apps/{app_id}/releases", sub, claims=claims)

    waiting = (await releases(flow.AUTHOR, flow.author_claims())).json()["items"][0]["review"]
    assert (waiting["status"], waiting["required_roles"]) == ("open", ["team_reviewer"])
    assert waiting["decisions"] == [] and waiting["due_at"] == review["due_at"]
    rejected = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:reject",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "reason": "The purpose does not match the data."},
    )
    assert rejected.status_code == 200, rejected.text
    # The reviewer finds it again on the review itself.
    assert rejected.json()["decisions"][0]["reason"] == "The purpose does not match the data."
    told = await releases(flow.AUTHOR, flow.author_claims())
    (decision,) = told.json()["items"][0]["review"]["decisions"]
    assert (decision["role"], decision["decision"]) == ("team_reviewer", "reject")
    assert decision["reason"] == "The purpose does not match the data."
    # By role, never by person.
    assert "Carol" not in told.text and flow.REVIEWER not in told.text
    one = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/releases/{release['id']}",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert one.json()["review"]["decisions"] == [decision]


async def test_the_reason_reaches_only_the_people_responsible(flow: Any) -> None:
    """A team member who may open the app reads its versions, not what reviewers wrote."""
    app_id, _, review = await _setup(flow)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "comment": "fine for me"},
    )
    assert approved.status_code == 200, approved.text
    path = f"/api/v1/apps/{app_id}/releases"
    owner = await flow.api.request("GET", path, flow.AUTHOR, claims=flow.author_claims())
    # A comment on an approval is for the other reviewers, not for the author.
    assert owner.json()["items"][0]["review"]["decisions"][0]["reason"] is None
    member = await flow.api.request("GET", path, "u-tom", claims={"groups": (TEAM,)})
    assert member.status_code == 200, member.text
    assert member.json()["items"][0]["review"] is None
    assert "fine for me" not in member.text


async def test_the_audit_of_an_app_holds_the_decisions_about_it(flow: Any, ctx: AppContext) -> None:
    app_id, release, review = await _setup(flow)
    rejected = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:reject",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "reason": "Not like this"},
    )
    assert rejected.status_code == 200, rejected.text
    # As an older version wrote it: without the app. The chain is never rewritten.
    for subject in ({"review_id": review["id"]}, {"release_id": release["id"]}):
        async with ctx.db.session() as session:
            await ctx.trail.append(
                session,
                tenant="acme",
                event_type=TrailEventType.REVIEW_APPROVED,
                actor_sub=flow.REVIEWER,
                now=ctx.clock(),
                subject=subject,
            )
    found = await flow.api.request(
        "GET", f"/api/v1/trail?app_id={app_id}", "u-audit", claims={"roles": ("auditor",)}
    )
    events = [e for e in found.json()["items"] if e["event_type"].startswith("review.")]
    assert [e["event_type"] for e in events] == [
        "review.created",
        "review.rejected",
        "review.approved",
        "review.approved",
    ]
    assert {e["app_id"] for e in events} == {app_id}
    assert all(e["app_name"] for e in events)


async def test_the_review_names_the_models_that_get_what_the_company_keeps(
    flow: Any, ctx: AppContext
) -> None:
    _, release, review = await _setup(flow)
    url = f"/api/v1/reviews/{review['id']}/diff"
    plain = await flow.api.request("GET", url, flow.REVIEWER, claims=REVIEWER)
    assert plain.status_code == 200, plain.text
    assert plain.json()["company_memory_models"] == []

    # What a reviewer sees comes from the frozen manifest of the version (ADR-0102).
    async with ctx.db.session() as session:
        row = await session.get(Release, uuid.UUID(release["id"]))
        assert row is not None
        manifest = dict(row.manifest)
        spec = dict(manifest["spec"])
        spec["permissions"] = [
            *spec["permissions"],
            {"kind": "llm", "models": ["chat-small"]},
            {"kind": "llm", "models": ["chat-large", "chat-mini"], "company_memory": True},
        ]
        manifest["spec"] = spec
        await session.execute(update(Release).where(Release.id == row.id).values(manifest=manifest))
    asks = await flow.api.request("GET", url, flow.REVIEWER, claims=REVIEWER)
    assert asks.status_code == 200, asks.text
    assert asks.json()["company_memory_models"] == ["chat-large", "chat-mini"]


async def _preview(flow: Any, review_id: str, sub: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request("GET", f"/api/v1/reviews/{review_id}/preview", sub, claims=claims)


async def test_the_review_page_gets_the_screens_of_a_block_app_for_a_preview(flow: Any) -> None:
    """Usability review: a decider sees the app on sample data, before the code."""
    await flow.touch(flow.AUTHOR, **flow.author_claims())
    await flow.touch(flow.REVIEWER, **REVIEWER)
    await flow.register_view()
    app = await flow.create_app("kpi-board")
    await flow.set_owners(app["id"])
    screens = '{"version": 1, "screens": [{"id": "start", "title": "Start", "blocks": []}]}\n'
    await flow.commit(
        app["id"],
        {"papaia-studio.yaml": MANIFEST.replace("REACH", "team"), "app.screens.json": screens},
    )
    release = (await flow.request_release(app["id"])).json()
    review = await flow.review_of(release["id"], **REVIEWER)
    shown = await _preview(flow, review["id"], flow.REVIEWER, REVIEWER)
    assert shown.status_code == 200, shown.text
    assert shown.json()["kind"] == "blocks"
    assert shown.json()["screens"]["screens"][0]["title"] == "Start"
    # Whoever may not read the version gets the answer of an unknown review.
    assert (await _preview(flow, review["id"], "u-sam", {"qual": "Q3"})).status_code == 404


async def test_a_code_app_gets_no_preview_outside_the_sandbox(flow: Any) -> None:
    _, _, review = await _setup(flow)
    shown = await _preview(flow, review["id"], flow.REVIEWER, REVIEWER)
    assert shown.status_code == 200, shown.text
    assert shown.json() == {"kind": "code", "screens": None}
