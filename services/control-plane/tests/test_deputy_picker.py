"""Choosing a deputy from the own team, and the app's team following the manifest (ADR-0060).

The picker is a privacy boundary: only the accountable person of a shared app
sees names, only of the team the manifest names, only people who could own
the app, and only names with an opaque handle that works for this app and
this requester alone.
"""

from __future__ import annotations

import base64
from typing import Any

import yaml
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import TrailEvent

TEAM = "controlling"
OTHER = "purchasing"


def _manifest(slug: str, *, team: str = TEAM, reach: str = "team") -> str:
    visibility: dict[str, Any] = {"reach": reach}
    if reach == "team":
        visibility["groups"] = [team]
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": slug, "name": slug.title(), "team": team, "purpose": "KPIs"},
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": visibility,
                "permissions": [{"kind": "view", "view": "open-orders"}],
            },
        },
        sort_keys=False,
    )


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _person(name: str | None, *groups: str, qual: str = "Q3", **extra: Any) -> dict[str, Any]:
    claims: dict[str, Any] = {"groups": groups or (TEAM,), "qual": qual, **extra}
    if name is not None:
        claims["name"] = name
    return claims


async def _team(flow: Any) -> None:
    """The author's colleagues as the principal cache knows them."""
    await flow.touch("u-bob", **_person("Bob Builder", person="p-bob"))
    await flow.touch("u-bea", **_person("Bea Becker", person="p-bea"))
    # Qualification asserted at sign-in is not stored for others: the bar is
    # the owner rule at the live reach (private here), as for the owner change.
    await flow.touch("u-dora", **_person("Dora Dahl", qual="Q1", person="p-dora"))
    # Another team: never offered, whatever the qualification.
    await flow.touch("u-erin", **_person("Erin Eck", OTHER, person="p-erin"))
    # No display name: the author could not tell who it is, and no id is shown.
    await flow.touch("u-nameless", **_person(None, person="p-nameless"))
    # A second account of the author (same person): not a deputy.
    await flow.touch("u-alice-2", **_person("Alice Second", person="p-u-alice"))
    # A shared mailbox account: never an owner.
    await flow.touch("u-shared", **_person("Front desk", ty_account="shared"))


async def _shared_draft(flow: Any, slug: str = "kpi-board", **kwargs: Any) -> str:
    await flow.register_view()
    app = await flow.create_app(slug)
    await flow.commit(app["id"], {"papaia-studio.yaml": _manifest(slug, **kwargs)})
    return str(app["id"])


async def _candidates(flow: Any, app_id: str, sub: str | None = None, **params: str) -> Any:
    sub = sub or flow.AUTHOR
    return await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/deputy-candidates",
        sub,
        claims=flow.author_claims(sub),
        params=params,
    )


async def _choose(flow: Any, app_id: str, handle: str, sub: str | None = None) -> Any:
    sub = sub or flow.AUTHOR
    return await flow.api.request(
        "PUT",
        f"/api/v1/apps/{app_id}/deputy",
        sub,
        claims=flow.author_claims(sub),
        json={"handle": handle},
    )


async def test_lists_only_eligible_team_members_with_minimal_data(flow: Any) -> None:
    app_id = await _shared_draft(flow)
    await _team(flow)

    response = await _candidates(flow, app_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["team"] == TEAM and body["current"] is None and body["truncated"] is False
    assert [c["display_name"] for c in body["items"]] == ["Bea Becker", "Bob Builder", "Dora Dahl"]
    for item in body["items"]:
        assert set(item) == {"handle", "display_name", "current"}
        assert len(item["handle"]) == 22  # noqa: PLR2004 - 128-bit handle
    # No account ids, person ids or anybody outside the list in the answer.
    for leaked in (
        "u-bob",
        "u-bea",
        "p-bob",
        "u-dora",
        "p-dora",
        "Erin",
        "u-nameless",
        "Alice",
        "desk",
    ):
        assert leaked not in response.text

    narrowed = await _candidates(flow, app_id, q="bob")
    assert [c["display_name"] for c in narrowed.json()["items"]] == ["Bob Builder"]
    # A wildcard is a plain character, not "everyone".
    for wildcard in ("%", "*", "_"):
        found = await _candidates(flow, app_id, q=wildcard)
        assert found.status_code == 200 and found.json()["items"] == [], wildcard


async def test_choosing_a_deputy_sets_the_owner_and_trails_it(flow: Any, ctx: AppContext) -> None:
    app_id = await _shared_draft(flow)
    await _team(flow)
    preview = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/drafts/main/publish-preview",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    owners = preview.json()["owners"]
    assert owners["required"] and owners["deputy_missing"] and owners["may_choose_deputy"]
    assert preview.json()["authorization"]["reason_code"] == "owners_required"

    bob = next(
        c
        for c in (await _candidates(flow, app_id)).json()["items"]
        if c["display_name"] == "Bob Builder"
    )
    chosen = await _choose(flow, app_id, bob["handle"])
    assert chosen.status_code == 200, chosen.text
    assert chosen.json() == {"deputy": "Bob Builder"}

    stored = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/owners", flow.AUTHOR, claims=flow.author_claims()
    )
    assert stored.json()["accountable"] == flow.AUTHOR
    assert stored.json()["deputy"] == "u-bob"
    # The management page names people instead of showing account ids.
    assert stored.json()["deputy_name"] == "Bob Builder"
    again = (await _candidates(flow, app_id)).json()
    assert again["current"] == "Bob Builder"
    assert [c["current"] for c in again["items"]] == [False, True, False]

    async with ctx.db.session() as session:
        events = (await session.execute(select(TrailEvent))).scalars().all()
    (owner_change,) = [e.body for e in events if e.event_type == "owner.changed"]
    assert owner_change["data"]["via"] == "team_picker"
    assert owner_change["data"]["deputy"] == ctx.trail.pseudonym("acme", "u-bob")
    assert "u-bob" not in str(owner_change)

    after = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/drafts/main/publish-preview",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert after.json()["owners"]["deputy_missing"] is False
    assert after.json()["owners"]["deputy"] == "Bob Builder"
    assert after.json()["authorization"]["allowed"] is True
    released = await flow.request_release(app_id)
    assert released.status_code == 201, released.text


async def _handover(
    flow: Any, app_id: str, path: str, sub: str | None = None, **kwargs: Any
) -> Any:
    method = "PUT" if path == "accountable" else "GET"
    claims = flow.author_claims() if sub is None else _person("Bea Becker", person="p-bea")
    return await flow.api.request(
        method, f"/api/v1/apps/{app_id}/{path}", sub or flow.AUTHOR, claims=claims, **kwargs
    )


async def test_hands_the_app_over_by_name_and_keeps_the_deputy(flow: Any, ctx: AppContext) -> None:
    app_id = await _shared_draft(flow, "notes", reach="private")
    await _team(flow)
    # A private app needs no deputy, but it can still be handed over by name.
    listed = await _handover(flow, app_id, "accountable-candidates")
    assert listed.status_code == 200, listed.text
    names = [c["display_name"] for c in listed.json()["items"]]
    assert names == ["Bea Becker", "Bob Builder", "Dora Dahl"]
    assert "u-bob" not in listed.text
    bea = next(c for c in listed.json()["items"] if c["display_name"] == "Bea Becker")
    # A handle of the handover list never makes a deputy and the other way round.
    assert (await _choose(flow, app_id, bea["handle"])).status_code == 422

    moved = await _handover(flow, app_id, "accountable", json={"handle": bea["handle"]})
    assert moved.status_code == 200, moved.text
    assert moved.json() == {"accountable": "Bea Becker"}
    stored = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/owners",
        "u-bea",
        claims=_person("Bea Becker", person="p-bea"),
    )
    assert stored.json()["accountable"] == "u-bea"
    assert stored.json()["accountable_name"] == "Bea Becker"
    async with ctx.db.session() as session:
        events = (await session.execute(select(TrailEvent))).scalars().all()
    (owner_change,) = [e.body for e in events if e.event_type == "owner.changed"]
    assert owner_change["data"]["via"] == "team_picker"
    # The former accountable person can no longer look.
    assert (await _handover(flow, app_id, "accountable-candidates")).status_code == 404

    forged = await _handover(flow, app_id, "accountable", "u-bea", json={"handle": "A" * 22})
    assert forged.status_code == 422 and forged.json()["code"] == "owner_unknown"


async def test_only_the_accountable_person_hands_over_and_only_with_a_handover_handle(
    flow: Any,
) -> None:
    app_id = await _shared_draft(flow)
    await _team(flow)
    # A colleague of the team who does not own the app sees no list and moves nothing.
    stranger = await _handover(flow, app_id, "accountable-candidates", "u-bob")
    assert stranger.status_code == 404, stranger.text
    bea = next(
        c
        for c in (await _handover(flow, app_id, "accountable-candidates")).json()["items"]
        if c["display_name"] == "Bea Becker"
    )
    taken = await _handover(flow, app_id, "accountable", "u-bob", json={"handle": bea["handle"]})
    assert taken.status_code == 404, taken.text
    # A handle of the deputy list never hands the app over.
    deputy = next(
        c
        for c in (await _candidates(flow, app_id)).json()["items"]
        if c["display_name"] == "Bea Becker"
    )
    refused = await _handover(flow, app_id, "accountable", json={"handle": deputy["handle"]})
    assert refused.status_code == 422 and refused.json()["code"] == "owner_unknown"
    owners = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/owners", flow.AUTHOR, claims=flow.author_claims()
    )
    assert owners.json()["accountable"] == flow.AUTHOR


async def test_handles_are_bound_to_app_and_requester(flow: Any) -> None:
    first = await _shared_draft(flow, "kpi-board")
    second = await flow.create_app("other-board")
    await flow.commit(second["id"], {"papaia-studio.yaml": _manifest("other-board")})
    await _team(flow)
    handle = (await _candidates(flow, first)).json()["items"][0]["handle"]
    other = (await _candidates(flow, second["id"])).json()["items"][0]["handle"]
    assert handle != other

    for app_id, value in ((second["id"], handle), (first, "A" * 22)):
        refused = await _choose(flow, app_id, value)
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "deputy_unknown"
    malformed = await _choose(flow, first, "u-bob")
    assert malformed.status_code == 422


async def test_only_the_accountable_person_of_a_shared_app_may_look(flow: Any) -> None:
    app_id = await _shared_draft(flow)
    await _team(flow)
    # A colleague who is no owner learns nothing, not even that the app exists.
    stranger = await _candidates(flow, app_id, "u-bob")
    assert stranger.status_code == 404
    bob = (await _candidates(flow, app_id, q="bob")).json()["items"][0]
    assert (await _choose(flow, app_id, bob["handle"])).status_code == 200
    # Being the deputy is not enough: only the accountable person chooses.
    deputy = await _candidates(flow, app_id, "u-bob")
    assert deputy.status_code == 404

    private_id = await _shared_draft(flow, "notes", reach="private")
    private = await _candidates(flow, private_id)
    assert private.status_code == 422 and private.json()["code"] == "deputy_not_needed"


async def test_requires_membership_of_the_manifest_team(flow: Any) -> None:
    app_id = await _shared_draft(flow, team=OTHER)
    await _team(flow)
    # The author is not in ``purchasing``: the manifest cannot open that team's list.
    response = await _candidates(flow, app_id)
    assert response.status_code == 403
    assert response.json()["code"] == "team_membership_required"


async def test_bearer_channels_never_reach_the_picker(flow: Any) -> None:
    app_id = await _shared_draft(flow)
    for channel in ("cli", "builder"):
        response = await flow.api.request(
            "GET",
            f"/api/v1/apps/{app_id}/deputy-candidates",
            flow.AUTHOR,
            claims=flow.author_claims(ty_channel=channel),
        )
        assert response.status_code == 403, (channel, response.text)


async def test_lookups_are_rate_limited(flow: Any, ctx: AppContext) -> None:
    app_id = await _shared_draft(flow)
    for _ in range(ctx.people_lookups.limit):
        assert (await _candidates(flow, app_id)).status_code == 200
    limited = await _candidates(flow, app_id)
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert limited.headers["retry-after"] == "60"


async def test_team_follows_the_manifest_and_its_reviewers_decide(flow: Any) -> None:
    """A draft that moves the app to another team is reviewed by that team (ADR-0060)."""
    both = (TEAM, OTHER)
    await flow.register_view()
    app = await flow.create_app("orders", flow.AUTHOR)
    app_id = str(app["id"])
    claims = flow.author_claims(groups=both)
    await flow.touch("u-bob", **_person("Bob Builder", *both, person="p-bob"))
    await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/commits",
        flow.AUTHOR,
        claims=claims,
        json={
            "parent": await flow.head(app_id),
            "message": "move",
            "changes": [
                {
                    "path": "papaia-studio.yaml",
                    "content_base64": _b64(_manifest("orders", team=OTHER)),
                }
            ],
        },
    )
    preview = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/publish-preview", flow.AUTHOR, claims=claims
    )
    assert preview.json()["team_change"] == {"before": TEAM, "after": OTHER}
    bob = (
        await flow.api.request(
            "GET", f"/api/v1/apps/{app_id}/deputy-candidates", flow.AUTHOR, claims=claims
        )
    ).json()["items"][0]
    chosen = await flow.api.request(
        "PUT",
        f"/api/v1/apps/{app_id}/deputy",
        flow.AUTHOR,
        claims=claims,
        json={"handle": bob["handle"]},
    )
    assert chosen.status_code == 200, chosen.text
    requested = await flow.api.request(
        "POST", f"/api/v1/apps/{app_id}/releases", flow.AUTHOR, claims=claims, json={}
    )
    assert requested.status_code == 201, requested.text
    release = requested.json()
    detail = await flow.api.request("GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=claims)
    assert detail.json()["team"] == OTHER

    reviews = await flow.api.request(
        "GET", "/api/v1/reviews", "u-rita", claims={"groups": (OTHER,), "qual": "Q4"}
    )
    review = next(r for r in reviews.json()["items"] if r["release_id"] == release["id"])
    # A Q4 member of the old team is not a reviewer of this release.
    outsider = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        "u-otto",
        claims={"groups": (TEAM,), "qual": "Q4"},
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert outsider.status_code == 403, outsider.text
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        "u-rita",
        claims={"groups": (OTHER,), "qual": "Q4"},
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text


async def test_moving_to_a_team_the_author_is_not_in_is_refused(flow: Any) -> None:
    app_id = await _shared_draft(flow, "moved", team=OTHER, reach="private")
    response = await flow.request_release(app_id)
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "team_membership_required"
    detail = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert detail.json()["team"] == TEAM


async def _release_detail(flow: Any, app_id: str, release_id: str, sub: str, **claims: Any) -> Any:
    return await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/releases/{release_id}", sub, claims=claims
    )


async def test_reviewer_of_the_new_team_reads_the_release_under_review(flow: Any) -> None:
    """A live app moves to another team: that team's reviewer sees the release they decide.

    Only the release under review opens up, only for reviewers of its open
    review; everyone else keeps the 404 of an unknown app.
    """
    both = (TEAM, OTHER)
    app_id, first = await flow.shared_app_in_review("orders")
    carol = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
    await flow.touch(flow.REVIEWER, **carol)
    review = await flow.review_of(first["id"], **carol)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=carol,
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text

    # The live app belongs to TEAM; the next release moves it to OTHER.
    claims = flow.author_claims(groups=both)
    await flow.touch(flow.DEPUTY, **flow.author_claims(flow.DEPUTY, groups=both))
    moved = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/commits",
        flow.AUTHOR,
        claims=claims,
        json={
            "parent": await flow.head(app_id),
            "message": "move",
            "changes": [
                {
                    "path": "papaia-studio.yaml",
                    "content_base64": _b64(_manifest("orders", team=OTHER)),
                }
            ],
        },
    )
    assert moved.status_code == 201, moved.text
    requested = await flow.api.request(
        "POST", f"/api/v1/apps/{app_id}/releases", flow.AUTHOR, claims=claims, json={}
    )
    assert requested.status_code == 201, requested.text
    second = requested.json()
    assert second["status"] == "pending_review", second
    app = await flow.api.request("GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=claims)
    assert app.json()["team"] == TEAM  # changes only at promotion

    rita = {"groups": (OTHER,), "qual": "Q4", "person": "p-rita"}
    await flow.touch("u-rita", **rita)
    detail = await _release_detail(flow, app_id, second["id"], "u-rita", **rita)
    assert detail.status_code == 200, detail.text
    assert detail.json()["id"] == second["id"]
    assert detail.json()["manifest"]["metadata"]["team"] == OTHER

    # Not beyond the release under review: the live release, the app record
    # and its history stay closed to the new team's reviewer.
    live = await _release_detail(flow, app_id, first["id"], "u-rita", **rita)
    assert live.status_code == 404, live.text
    assert (
        await flow.api.request("GET", f"/api/v1/apps/{app_id}", "u-rita", claims=rita)
    ).status_code == 404
    assert (
        await flow.api.request("GET", f"/api/v1/apps/{app_id}/commits", "u-rita", claims=rita)
    ).status_code == 404

    # Not a reviewer of this review: a Q4 of a third team, and a member of the
    # new team below Q4, get the same 404 as for an unknown release.
    for sub, outsider in (
        ("u-sam", {"groups": ("sales",), "qual": "Q4", "person": "p-sam"}),
        ("u-olga", {"groups": (OTHER,), "qual": "Q3", "person": "p-olga"}),
    ):
        await flow.touch(sub, **outsider)
        refused = await _release_detail(flow, app_id, second["id"], sub, **outsider)
        assert refused.status_code == 404, refused.text
        unknown = await _release_detail(
            flow, app_id, "00000000-0000-4000-8000-000000000000", sub, **outsider
        )
        assert unknown.status_code == 404
        assert refused.json()["detail"] == unknown.json()["detail"]
        assert refused.json()["code"] == unknown.json()["code"] == "not_found"

    # Once decided, the review no longer opens the release.
    review = await flow.review_of(second["id"], "u-rita", **rita)
    rejected = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:reject",
        "u-rita",
        claims=rita,
        json={"role": "team_reviewer", "reason": "Not yet"},
    )
    assert rejected.status_code == 200, rejected.text
    closed = await _release_detail(flow, app_id, second["id"], "u-rita", **rita)
    assert closed.status_code == 404, closed.text
