"""Notices to recipients of a shared app and to the author of a reviewed app (S-14 no. 5, 6).

The control plane has no network path to the mail relay, ``prefs`` or the
assistant (ADR-0056). When a review is decided it queues one notice per
event: the review result for the author, and for the shares that took effect
the named people and the group ids (never a member list). The gateway claims
the notices, delivers them and reports how many people each channel reached;
the report becomes one ``studio.share.notified`` (or ``studio.review.notified``)
trail event without names. Every person to whom a share newly opens the app
also gets the entry "App ansehen" in "Meine Aufgaben" for 14 days, until
they open the app; it is computed per request from the shares and the
session, so a group of any size needs no member list.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.jobs import JOBS, run_jobs_once
from papaia_studio_control_plane.models import SharedAppView, StudioNotice, TrailEvent
from papaia_studio_control_plane.services.studio_notices import CLAIM_LEASE, MAX_ATTEMPTS
from papaia_studio_control_plane.settings import Settings

REASON = "Die Spalte Gehalt darf hier nicht erscheinen."
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
READER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
TEAM = "controlling"
VERTRIEB = "6f1c2d9e-0b7a-4c55-9d1e-7a1b2c3d4e5f"
BEN = {"groups": ("/vertrieb",)}


@pytest.fixture
def settings(settings: Settings, tmp_path: Path) -> Settings:
    """The group directory with one group people can share with."""
    path = tmp_path / "platform" / "groups.json"
    path.parent.mkdir()
    group = {
        "id": VERTRIEB,
        "path": "/vertrieb",
        "display_name": {"de": "Vertrieb", "en": "Sales"},
        "technical": False,
    }
    document = {
        "format": "papaia.platform-groups/1",
        "generated_at": "2026-11-23T08:00:00Z",
        "groups": [group],
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    return settings.model_copy(update={"platform_groups_file": path})


async def _app_in_review(flow: Any, slug: str = "kpi-board") -> tuple[dict[str, Any], str]:
    """App with owners and a team-reach release waiting for review; returns (app, release id)."""
    app_id, release = await flow.shared_app_in_review(slug)
    return {"id": app_id, "slug": slug}, str(release["id"])


async def _share(flow: Any, app_id: str, body: dict[str, Any]) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/shares",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json=body,
    )


async def _resolve(flow: Any, app: dict[str, Any], sub: str, **claims: Any) -> int:
    current = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}", flow.AUTHOR, claims=flow.author_claims()
    )
    response = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={
            "tenant": "acme",
            "slug": app["slug"],
            "release": current.json()["current_release_id"],
        },
        headers={**INTERNAL, **flow.api.as_(sub, **claims)},
    )
    return int(response.status_code)


async def _claim(flow: Any, **body: Any) -> list[dict[str, Any]]:
    response = await flow.api.client.post(
        "/internal/v1/studio-notices:claim", json={"limit": 20, **body}, headers=INTERNAL
    )
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


async def _report(flow: Any, notice_id: str, **counts: Any) -> Any:
    body: dict[str, Any] = {
        "mail": 0,
        "chat_window": 0,
        "failed": 0,
        "task_only": 0,
        "task_only_groups": 0,
    }
    body.update(counts)
    return await flow.api.client.post(
        f"/internal/v1/studio-notices/{notice_id}:result", json=body, headers=INTERNAL
    )


async def _review_id(flow: Any, release_id: str) -> str:
    await flow.touch(flow.REVIEWER, name="Carla Prüferin", **READER)
    review = await flow.review_of(release_id, **READER)
    return str(review["id"])


async def _decide(flow: Any, release_id: str, verdict: str, **body: Any) -> None:
    review = await _review_id(flow, release_id)
    response = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review}:{verdict}",
        flow.REVIEWER,
        claims={"name": "Carla Prüferin", **READER},
        json={"role": "team_reviewer", **body},
    )
    assert response.status_code == 200, response.text


async def _views(ctx: AppContext) -> list[str]:
    async with ctx.db.session() as session:
        return sorted((await session.execute(select(SharedAppView.sub))).scalars())


async def _events(ctx: AppContext, event_type: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = await session.execute(select(TrailEvent).where(TrailEvent.event_type == event_type))
        return list(rows.scalars())


async def _tasks(flow: Any, sub: str, claims: dict[str, Any]) -> list[dict[str, Any]]:
    response = await flow.api.request("GET", "/api/v1/me/tasks", sub, claims=claims)
    assert response.status_code == 200, response.text
    return [i for i in response.json()["tasks"] if i["kind"] == "app_view"]


# -- queued at the decision ------------------------------------------------------------------


async def test_an_approved_group_share_queues_one_notice_with_the_group_and_no_members(
    flow: Any,
) -> None:
    await flow.touch(flow.AUTHOR, **flow.author_claims(name="Alice Autorin"))
    app, release = await _app_in_review(flow)
    shared = await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    assert shared.status_code == 201, shared.text
    await _decide(flow, release, "approve")
    assert await _claim(flow, requested_by="u-someone-else") == []
    items = await _claim(flow, requested_by=flow.REVIEWER)
    by_kind = {i["kind"]: i for i in items}
    assert set(by_kind) == {"review_result", "app_shared"}
    result, notice = by_kind["review_result"], by_kind["app_shared"]
    assert result["persons"] == [flow.AUTHOR]
    assert result["decision"] == "approved"
    assert result["version"] == 1
    assert result["shared_with"] == "Vertrieb"
    assert result["actor_name"] == "Carla Prüferin"
    assert result["link"] == f"/apps/{app['id']}/versions"
    # Only the group the author added: the team copied from the manifest
    # could open the app before and learns nothing new.
    assert notice["groups"] == [VERTRIEB]
    assert notice["persons"] == []
    assert notice["organisation"] is False
    assert notice["title"] == "Kpi-Board"
    assert notice["link"] == f"/a/{app['slug']}"
    # The author shared; the reviewer only released the share.
    assert notice["actor_name"] == "Alice Autorin"
    # Leased once: a second claim gets nothing until the lease runs out.
    assert await _claim(flow) == []


async def test_named_people_are_listed_without_the_owners(flow: Any) -> None:
    app, release = await _app_in_review(flow)
    await flow.touch("u-ben", **BEN)
    for sub in ("u-ben", flow.DEPUTY):
        shared = await _share(flow, app["id"], {"audience_kind": "persons", "principal": sub})
        assert shared.status_code == 201, shared.text
    await _decide(flow, release, "approve")
    (notice,) = [i for i in await _claim(flow) if i["kind"] == "app_shared"]
    assert notice["persons"] == ["u-ben"]
    assert notice["groups"] == []


async def test_a_review_without_a_new_share_queues_only_the_result(flow: Any) -> None:
    _, release = await _app_in_review(flow)
    await _decide(flow, release, "approve")
    items = await _claim(flow)
    assert [i["kind"] for i in items] == ["review_result"]
    assert items[0]["shared_with"] is None


async def test_a_rejection_reaches_the_author_without_the_reason(
    flow: Any, ctx: AppContext
) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _decide(flow, release, "reject", reason=REASON)
    items = await _claim(flow)
    assert [i["kind"] for i in items] == ["review_result"]
    assert items[0]["decision"] == "rejected"
    assert items[0]["persons"] == [flow.AUTHOR]
    # The reason stays in Studio under "Versionen"; it never reaches a channel.
    assert REASON not in json.dumps(items)
    async with ctx.db.session() as session:
        rows = (await session.execute(select(StudioNotice))).scalars().all()
        assert REASON not in json.dumps([r.payload for r in rows])


# -- the gateway reports, the trail records ---------------------------------------------------


async def test_the_report_writes_one_event_with_counts_and_no_names(
    flow: Any, ctx: AppContext
) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _decide(flow, release, "approve")
    notice = next(i for i in await _claim(flow) if i["kind"] == "app_shared")
    reported = await _report(flow, notice["id"], mail=2, chat_window=1)
    assert reported.status_code == 200, reported.text
    assert reported.json() == {"recorded": True}
    again = await _report(flow, notice["id"], mail=2, chat_window=1)
    assert again.json() == {"recorded": False}
    async with ctx.db.session() as session:
        events = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "studio.share.notified")
                )
            )
            .scalars()
            .all()
        )
        row = await session.get(StudioNotice, notice["id"])
        assert row is not None and row.done_at is not None
        # Names, titles and the recipients are dropped once the notice is served.
        assert row.payload == {}
    (event,) = events
    data = event.body["data"]
    assert event.body["subject"] == {"app_id": app["id"]}
    assert data["version"] == 1
    assert data["notified"] == {"mail": 2, "chat_window": 1}
    assert data["failed"] == 0
    assert data["task_only"] == 0
    assert data["correlation_id"]
    dumped = json.dumps(event.body)
    assert "u-ben" not in dumped and "Alice" not in dumped and "Kpi-Board" not in dumped


async def test_a_group_over_fifty_is_recorded_as_task_entries_only(
    flow: Any, ctx: AppContext
) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _decide(flow, release, "approve")
    notice = next(i for i in await _claim(flow) if i["kind"] == "app_shared")
    reported = await _report(flow, notice["id"], task_only_groups=1)
    assert reported.status_code == 200, reported.text
    async with ctx.db.session() as session:
        (event,) = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "studio.share.notified")
                )
            )
            .scalars()
            .all()
        )
    assert event.body["data"]["notified"] == {"mail": 0, "chat_window": 0}
    assert event.body["data"]["task_only_groups"] == 1


async def test_review_results_are_recorded_as_their_own_event(flow: Any, ctx: AppContext) -> None:
    _, release = await _app_in_review(flow)
    await _decide(flow, release, "reject", reason=REASON)
    (notice,) = await _claim(flow)
    assert (await _report(flow, notice["id"], mail=1)).status_code == 200  # noqa: PLR2004
    async with ctx.db.session() as session:
        types = (
            (
                await session.execute(
                    select(TrailEvent.event_type).where(TrailEvent.event_type.like("studio.%"))
                )
            )
            .scalars()
            .all()
        )
    assert list(types) == ["studio.review.notified"]


async def test_people_in_quiet_hours_are_handed_back_until_the_given_time(
    flow: Any, clock: Any
) -> None:
    _, release = await _app_in_review(flow)
    await _decide(flow, release, "approve")
    (notice,) = await _claim(flow)
    until = (clock.now + timedelta(hours=9)).isoformat()
    deferred = await _report(flow, notice["id"], deferred=[flow.AUTHOR], not_before=until)
    assert deferred.status_code == 200, deferred.text
    clock.now += timedelta(hours=8)
    assert await _claim(flow) == []
    clock.now += timedelta(hours=2)
    (again,) = await _claim(flow)
    assert again["id"] == notice["id"]
    assert again["persons"] == [flow.AUTHOR]


async def test_only_listed_people_may_be_handed_back(flow: Any) -> None:
    _, release = await _app_in_review(flow)
    await _decide(flow, release, "approve")
    (notice,) = await _claim(flow)
    refused = await _report(
        flow, notice["id"], deferred=["u-mallory"], not_before="2030-01-01T00:00:00+00:00"
    )
    assert refused.status_code == 422, refused.text  # noqa: PLR2004


async def test_the_report_is_a_closed_schema(flow: Any) -> None:
    _, release = await _app_in_review(flow)
    await _decide(flow, release, "approve")
    (notice,) = await _claim(flow)
    for body in (
        {"mail": 1, "members": ["u-ben"]},
        {"mail": -1},
        {"mail": 100_000},
        {"deferred": ["u-alice"]},
    ):
        response = await flow.api.client.post(
            f"/internal/v1/studio-notices/{notice['id']}:result", json=body, headers=INTERNAL
        )
        assert response.status_code == 422, (body, response.text)  # noqa: PLR2004


async def test_the_notice_routes_are_internal_only(flow: Any) -> None:
    response = await flow.api.client.post("/internal/v1/studio-notices:claim", json={"limit": 1})
    assert response.status_code == 401  # noqa: PLR2004
    response = await flow.api.request(
        "POST", "/internal/v1/studio-notices:claim", flow.AUTHOR, json={"limit": 1}
    )
    assert response.status_code == 401  # noqa: PLR2004


async def test_an_approval_shared_with_everyone_flags_the_organisation_without_a_label(
    flow: Any,
) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "organisation", "principal": None})
    await _decide(flow, release, "approve")
    result = next(i for i in await _claim(flow) if i["kind"] == "review_result")
    # The gateway words "the whole organisation" in the installation's language.
    assert result["shared_with"] is None
    assert result["shared_with_organisation"] is True


async def test_a_notice_given_up_after_its_attempts_leaves_one_event_without_names(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    app, release = await _app_in_review(flow)
    await flow.touch("u-ben", **BEN)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    shared = await _share(flow, app["id"], {"audience_kind": "persons", "principal": "u-ben"})
    assert shared.status_code == 201, shared.text
    await _decide(flow, release, "approve")
    for _ in range(MAX_ATTEMPTS):
        assert len(await _claim(flow)) == 2  # noqa: PLR2004 - result and share
        clock.now += CLAIM_LEASE + timedelta(seconds=1)
    assert await _claim(flow) == []
    async with ctx.db.session() as session:
        rows = (await session.execute(select(StudioNotice))).scalars().all()
        assert all(r.done_at is not None and r.payload == {} for r in rows)
    (shared_event,) = await _events(ctx, "studio.share.notified")
    (result_event,) = await _events(ctx, "studio.review.notified")
    data = shared_event.body["data"]
    assert data["given_up"] is True
    assert data["notified"] == {"mail": 0, "chat_window": 0}
    assert data["failed"] == 1
    assert data["task_only_groups"] == 1
    assert result_event.body["data"]["given_up"] is True
    assert result_event.body["data"]["failed"] == 1
    dumped = json.dumps(shared_event.body)
    assert "u-ben" not in dumped and "Kpi-Board" not in dumped


# -- "App ansehen" in "Meine Aufgaben" (S-14 no. 6, S-19) --------------------------------------


async def test_new_recipients_see_the_task_until_they_open_the_app(flow: Any) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _decide(flow, release, "approve")
    (item,) = await _tasks(flow, "u-ben", BEN)
    assert item["title"] == {"de": "App ansehen: Kpi-Board", "en": "View app: Kpi-Board"}
    assert item["href"] == f"/a/{app['slug']}"
    assert item["ref"] == {"app_id": app["id"]}
    # Owners and members of the team that could open it before get none.
    assert await _tasks(flow, flow.AUTHOR, flow.author_claims()) == []
    assert await _tasks(flow, "u-tom", {"groups": ("controlling",)}) == []
    assert await _tasks(flow, "u-eve", {"groups": ("/einkauf",)}) == []
    assert await _resolve(flow, app, "u-ben", **BEN) == 200  # noqa: PLR2004
    assert await _tasks(flow, "u-ben", BEN) == []


async def test_opening_without_a_task_leaves_no_view_record(flow: Any, ctx: AppContext) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _decide(flow, release, "approve")
    # The team of the manifest reach could open the app before: no task, no record.
    assert await _resolve(flow, app, "u-tom", groups=("controlling",)) == 200  # noqa: PLR2004
    assert await _views(ctx) == []
    assert await _resolve(flow, app, "u-ben", **BEN) == 200  # noqa: PLR2004
    assert await _views(ctx) == ["u-ben"]


async def test_view_records_are_purged_by_the_periodic_job(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    assert "shared_app_views_purge" in [name for name, _ in JOBS]
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _decide(flow, release, "approve")
    assert await _resolve(flow, app, "u-ben", **BEN) == 200  # noqa: PLR2004
    clock.now += timedelta(days=13)
    jobs = tuple(j for j in JOBS if j[0] == "shared_app_views_purge")
    assert (await run_jobs_once(ctx, clock.now, jobs))["shared_app_views_purge"] == 0
    assert await _views(ctx) == ["u-ben"]
    clock.now += timedelta(days=1, minutes=1)
    assert (await run_jobs_once(ctx, clock.now, jobs))["shared_app_views_purge"] == 1
    assert await _views(ctx) == []


async def test_the_task_ends_after_fourteen_days(flow: Any, clock: Any) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "organisation", "principal": None})
    await _decide(flow, release, "approve")
    assert len(await _tasks(flow, "u-eve", {"groups": ("/einkauf",)})) == 1
    clock.now += timedelta(days=14, minutes=1)
    assert await _tasks(flow, "u-eve", {"groups": ("/einkauf",)}) == []


async def test_a_revoked_share_takes_its_task_away(flow: Any) -> None:
    app, release = await _app_in_review(flow)
    shared = await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _decide(flow, release, "approve")
    revoked = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app['id']}/shares/{shared.json()['id']}:revoke",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert revoked.status_code == 200, revoked.text
    assert await _tasks(flow, "u-ben", BEN) == []
