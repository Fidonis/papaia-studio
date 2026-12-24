"""Module API for the personal area, contract version 2 (S-23, D-08, STU-40, PLT-57, ME-20).

The gateway verifies the person's token for the audience ``papaia-studio-me``
and forwards with a principal assertion of the channel ``me``; these tests
send that assertion directly and check the contract the kit's ``me-v2`` suite
checks against the running module: groups, ETags, idempotency, field errors,
fresh sign-in, summary, export and deletion with a receipt.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select

from papaia_studio_control_plane.api.my_data import MAX_OPEN_CORRECTIONS
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import (
    FlowEnableRequest,
    FlowRunStart,
    LegacyTool,
    MeErasure,
    PersonalApp,
    PrincipalRecord,
    QualificationEvidence,
    ReviewerDeputy,
    SubjectRequest,
    TrailEvent,
)
from papaia_studio_control_plane.services import flow_requests, subjects
from papaia_studio_control_plane.services.me_declaration import DECLARATION

BASE = "/api/v1/me/section"
PERSON = "u-anna"
WORKS_COUNCIL = {"roles": ("works_council",)}
CORRELATION = "c0a8-4e2f-91"
VIEWER = "u-viewer"
VIEWER_CLAIMS: dict[str, Any] = {"groups": ("controlling",), "person": "p-viewer"}
REVIEWER_CLAIMS: dict[str, Any] = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}


async def released_app(flow: Any, slug: str = "kpi-board") -> tuple[str, dict[str, Any]]:
    """A team app whose first release was reviewed and promoted."""
    app_id, release = await flow.shared_app_in_review(slug)
    await flow.touch(flow.REVIEWER, **REVIEWER_CLAIMS)
    review = await flow.review_of(release["id"], **REVIEWER_CLAIMS)
    for action, body in (
        ("claim", {"role": "team_reviewer"}),
        ("approve", {"role": "team_reviewer", "comment": "ok"}),
    ):
        response = await flow.api.request(
            "POST",
            f"/api/v1/reviews/{review['id']}:{action}",
            flow.REVIEWER,
            claims=REVIEWER_CLAIMS,
            json=body,
        )
        assert response.status_code == 200, response.text  # noqa: PLR2004
    return str(app_id), release


def me(claims: dict[str, Any] | None = None, *, auth_age: int = 0) -> dict[str, Any]:
    """Claims of an assertion the gateway mints for the channel ``me``."""
    return {**(claims or {}), "ty_channel": "me", "auth_time": int(time.time()) - auth_age}


def key() -> str:
    return str(uuid.uuid4())


async def call(  # noqa: PLR0913 - one request with its parts
    api: Any,
    method: str,
    path: str,
    *,
    sub: str = PERSON,
    claims: dict[str, Any] | None = None,
    auth_age: int = 0,
    if_match: str | None = None,
    idempotency: str | None = None,
    body: Any = None,
) -> httpx.Response:
    headers = {"X-Papaia-Correlation-Id": CORRELATION}
    if if_match is not None:
        headers["If-Match"] = if_match
    if idempotency is not None:
        headers["Idempotency-Key"] = idempotency
    kwargs: dict[str, Any] = {}
    if body is not None:
        kwargs["json"] = body
    response: httpx.Response = await api.request(
        method,
        BASE + path,
        sub,
        claims=me(claims, auth_age=auth_age),
        headers=headers,
        **kwargs,
    )
    return response


def problem(response: httpx.Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert "no-store" in response.headers["cache-control"]
    body: dict[str, Any] = response.json()
    assert body["code"] == code and body["status"] == status
    # contract error members only (kit schema $defs/error)
    assert set(body) <= {"status", "code", "detail", "etag", "max_age", "errors", "correlation_id"}
    return body


async def read(api: Any, sub: str = PERSON, claims: dict[str, Any] | None = None) -> Any:
    response = await call(api, "GET", "", sub=sub, claims=claims)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    return response.json()


# --------------------------------------------------------------------- reading


async def test_read_answers_the_declared_groups_a_person_may_use(api: Any) -> None:
    body = await read(api)
    assert body["contract"] == 2 and body["module"] == "papaia-studio"  # noqa: PLR2004
    assert set(body["groups"]) == {"apps"}
    apps = body["groups"]["apps"]
    assert apps["values"] == {"remember_recent": True}
    assert apps["etag"].startswith('"') and apps["etag"].endswith('"')


def digest_on(ctx: AppContext, on: bool = True) -> None:
    """The operator's switch of the works-council mail digest."""
    ctx.settings = ctx.settings.model_copy(update={"wc_digest_enabled": on})


async def test_works_council_members_also_get_their_mail_reminder(
    api: Any, ctx: AppContext
) -> None:
    digest_on(ctx)
    body = await read(api, claims=WORKS_COUNCIL)
    assert set(body["groups"]) == {"apps", "works_council_digest"}
    assert body["groups"]["works_council_digest"]["values"] == {
        "enabled": True,
        "cadence": "weekly",
        "immediate": True,
        "language": "auto",
    }


async def test_every_declared_group_and_category_is_served() -> None:
    """PLT-57-A1 / ME-20-A1: one group with at least one setting, data with export and deletion."""
    assert DECLARATION["api"] == 2  # noqa: PLR2004
    assert DECLARATION["module"] == "papaia-studio"
    assert DECLARATION["exposes"] == "studio.me"
    groups = {g["id"]: g for g in DECLARATION["groups"]}
    assert set(groups) == {"apps", "works_council_digest"}
    assert all(g["settings"] for g in groups.values())
    data = DECLARATION["data"]
    assert data["summary"] == f"{BASE}/data/summary"
    assert data["export"] == f"{BASE}/data/export"
    assert data["erasure"] == "self"
    modes = {c["id"]: c["erasure"] for c in data["categories"]}
    assert modes == {
        "favourites": "self",
        "recent_apps": "self",
        "started_processes": "self",
        "process_requests": "none",
        "owned_apps": "none",
        "app_rows": "request",
        "profile": "none",
        "qualifications": "none",
        "legacy_tools": "none",
        "problem_reports": "none",
        "deputies": "none",
    }


async def test_only_the_me_channel_reaches_the_section(api: Any) -> None:
    shell = await api.request("GET", BASE, PERSON)
    assert shell.status_code == 403  # noqa: PLR2004
    other = await api.request("GET", "/api/v1/me", PERSON, claims=me())
    assert other.status_code == 403  # noqa: PLR2004


# --------------------------------------------------------------------- writing


async def test_a_write_needs_if_match_and_an_idempotency_key(api: Any) -> None:
    etag = (await read(api))["groups"]["apps"]["etag"]
    body = {"remember_recent": False}
    problem(
        await call(api, "PUT", "/apps", idempotency=key(), body=body),
        428,
        "precondition_required",
    )
    problem(await call(api, "PUT", "/apps", if_match=etag, body=body), 400, "malformed_request")
    problem(
        await call(api, "PUT", "/apps", if_match="*", idempotency=key(), body=body),
        412,
        "stale",
    )
    stale = problem(
        await call(api, "PUT", "/apps", if_match='"apps-old"', idempotency=key(), body=body),
        412,
        "stale",
    )
    assert stale["etag"] == etag
    problem(
        await call(api, "PUT", "/apps", if_match=etag, idempotency="not-a-uuid", body=body),
        400,
        "malformed_request",
    )


async def test_a_write_answers_once_and_repeats_its_first_answer(api: Any, ctx: AppContext) -> None:
    etag = (await read(api))["groups"]["apps"]["etag"]
    once = key()
    first = await call(
        api, "PUT", "/apps", if_match=etag, idempotency=once, body={"remember_recent": False}
    )
    assert first.status_code == 200, first.text
    answer = first.json()
    assert answer["values"] == {"remember_recent": False}
    assert answer["etag"] != etag and first.headers["etag"] == answer["etag"]
    assert answer["operation_id"].startswith("op-")
    again = await call(
        api, "PUT", "/apps", if_match=etag, idempotency=once, body={"remember_recent": False}
    )
    assert again.status_code == 200 and again.json() == answer  # noqa: PLR2004
    problem(
        await call(
            api, "PUT", "/apps", if_match=etag, idempotency=once, body={"remember_recent": True}
        ),
        409,
        "conflict",
    )
    assert (await read(api))["groups"]["apps"] == {
        "etag": answer["etag"],
        "values": {"remember_recent": False},
    }
    async with ctx.db.session() as session:
        events = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "me.settings_changed")
                )
            )
            .scalars()
            .all()
        )
    # one row for the one change; the key, not the value; with the correlation id
    assert len(events) == 1
    data = events[0].body["data"]
    assert data == {
        "group": "apps",
        "keys": ["remember_recent"],
        "operation_id": answer["operation_id"],
        "correlation_id": CORRELATION,
    }


async def test_field_errors_name_their_place(api: Any) -> None:
    etag = (await read(api))["groups"]["apps"]["etag"]
    body = problem(
        await call(
            api,
            "PUT",
            "/apps",
            if_match=etag,
            idempotency=key(),
            body={"remember_recent": "yes", "colour": "red"},
        ),
        422,
        "invalid",
    )
    assert {(e["pointer"], e["code"]) for e in body["errors"]} == {
        ("/remember_recent", "wrong_type"),
        ("/colour", "unknown_key"),
    }
    missing = problem(
        await call(api, "PUT", "/apps", if_match=etag, idempotency=key(), body={}),
        422,
        "invalid",
    )
    assert missing["errors"] == [{"pointer": "/remember_recent", "code": "required"}]
    problem(
        await call(api, "PUT", "/apps", if_match=etag, idempotency=key(), body=["x"]),
        400,
        "malformed_request",
    )


async def test_groups_the_person_may_not_use_are_refused(api: Any) -> None:
    problem(
        await call(
            api,
            "PUT",
            "/works_council_digest",
            if_match='"x"',
            idempotency=key(),
            body={"enabled": False},
        ),
        403,
        "forbidden",
    )
    problem(
        await call(api, "PUT", "/nothing", if_match='"x"', idempotency=key(), body={}),
        404,
        "unknown_group",
    )


async def test_a_digest_the_operator_switched_off_is_not_offered(api: Any, ctx: AppContext) -> None:
    """The group is hidden and refused; the export still names a stored choice."""
    values = {"enabled": False, "cadence": "daily", "immediate": False, "language": "en"}
    untouched = await call(api, "GET", "/data/export", claims=WORKS_COUNCIL)
    assert set(untouched.json()["settings"]) == {"apps"}

    digest_on(ctx)
    etag = (await read(api, claims=WORKS_COUNCIL))["groups"]["works_council_digest"]["etag"]
    stored = await call(
        api,
        "PUT",
        "/works_council_digest",
        claims=WORKS_COUNCIL,
        if_match=etag,
        idempotency=key(),
        body=values,
    )
    assert stored.status_code == 200, stored.text

    digest_on(ctx, False)
    assert set((await read(api, claims=WORKS_COUNCIL))["groups"]) == {"apps"}
    problem(
        await call(
            api,
            "PUT",
            "/works_council_digest",
            claims=WORKS_COUNCIL,
            if_match=stored.json()["etag"],
            idempotency=key(),
            body={**values, "enabled": True},
        ),
        403,
        "forbidden",
    )
    export = await call(api, "GET", "/data/export", claims=WORKS_COUNCIL)
    assert export.status_code == 200, export.text
    assert export.json()["settings"]["works_council_digest"] == values


async def test_the_mail_reminder_is_changed_through_the_digest_settings(
    api: Any, ctx: AppContext
) -> None:
    digest_on(ctx)
    etag = (await read(api, claims=WORKS_COUNCIL))["groups"]["works_council_digest"]["etag"]
    values = {"enabled": False, "cadence": "daily", "immediate": False, "language": "en"}
    written = await call(
        api,
        "PUT",
        "/works_council_digest",
        claims=WORKS_COUNCIL,
        if_match=etag,
        idempotency=key(),
        body=values,
    )
    assert written.status_code == 200, written.text
    assert written.json()["values"] == values
    console = await api.request("GET", "/api/v1/works-council/digest", PERSON, claims=WORKS_COUNCIL)
    assert console.status_code == 200, console.text
    shown = console.json()
    assert (shown["enabled"], shown["cadence"], shown["immediate"], shown["locale"]) == (
        False,
        "daily",
        False,
        "en",
    )
    invalid = problem(
        await call(
            api,
            "PUT",
            "/works_council_digest",
            claims=WORKS_COUNCIL,
            if_match=written.json()["etag"],
            idempotency=key(),
            body={**values, "cadence": "hourly"},
        ),
        422,
        "invalid",
    )
    assert invalid["errors"] == [{"pointer": "/cadence", "code": "not_an_option"}]


async def test_switching_off_recent_apps_stops_and_empties_the_list(flow: Any) -> None:
    await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)

    async def launch() -> None:
        launched = await flow.api.request(
            "GET", "/api/v1/apps/kpi-board/launch", VIEWER, claims=VIEWER_CLAIMS
        )
        assert launched.status_code == 200, launched.text

    async def recent() -> list[str]:
        lists = await flow.api.request("GET", "/api/v1/me/apps", VIEWER, claims=VIEWER_CLAIMS)
        return [item["slug"] for item in lists.json()["recent"]]

    await launch()
    assert await recent() == ["kpi-board"]
    etag = (await read(flow.api, VIEWER, VIEWER_CLAIMS))["groups"]["apps"]["etag"]
    off = await call(
        flow.api,
        "PUT",
        "/apps",
        sub=VIEWER,
        claims=VIEWER_CLAIMS,
        if_match=etag,
        idempotency=key(),
        body={"remember_recent": False},
    )
    assert off.status_code == 200, off.text
    assert await recent() == []
    await launch()
    assert await recent() == []


# --------------------------------------------------------------------- data


async def test_summary_counts_without_content(flow: Any) -> None:
    """ME-20-A2: the person owns one app; the summary names the category with count 1."""
    await flow.create_app("kpi-board")
    response = await call(
        flow.api, "GET", "/data/summary", sub=flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    body = response.json()
    assert body["contract"] == 2  # noqa: PLR2004
    counts = {c["id"]: c["count"] for c in body["categories"]}
    assert counts == {
        "favourites": 0,
        "recent_apps": 0,
        "started_processes": 0,
        "process_requests": 0,
        "owned_apps": 1,
        "app_rows": 0,
        "profile": 1,
        "qualifications": 0,
        "legacy_tools": 0,
        "problem_reports": 0,
        "deputies": 0,
    }
    for category in body["categories"]:
        assert set(category) == {"id", "title", "count", "data_class", "purpose", "retention"}
        assert "kpi" not in str(category).lower()


async def test_export_holds_the_persons_data_and_needs_a_fresh_sign_in(flow: Any) -> None:
    await flow.create_app("kpi-board")
    stale = problem(
        await call(
            flow.api,
            "GET",
            "/data/export",
            sub=flow.AUTHOR,
            claims=flow.author_claims(),
            auth_age=600,
        ),
        403,
        "step_up_required",
    )
    assert stale["max_age"] == 300  # noqa: PLR2004
    response = await call(
        flow.api, "GET", "/data/export", sub=flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    body = response.json()
    assert body["module"] == "papaia-studio" and body["contract"] == 2  # noqa: PLR2004
    assert [a["slug"] for a in body["owned_apps"]] == ["kpi-board"]
    assert body["settings"] == {"apps": {"remember_recent": True}}
    assert body["favourites"] == [] and body["recent_apps"] == []
    assert body["app_rows"] == []


async def test_erasing_favourites_gives_a_receipt_and_journals_it(
    flow: Any, ctx: AppContext
) -> None:
    board_id, _ = await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    star = await flow.api.request(
        "PUT", f"/api/v1/me/favourites/{board_id}", VIEWER, claims=VIEWER_CLAIMS
    )
    assert star.status_code == 204, star.text

    path = "/data/favourites/erase"
    problem(
        await call(
            flow.api,
            "POST",
            path,
            sub=VIEWER,
            claims=VIEWER_CLAIMS,
            auth_age=600,
            idempotency=key(),
            body={},
        ),
        403,
        "step_up_required",
    )
    problem(
        await call(flow.api, "POST", path, sub=VIEWER, claims=VIEWER_CLAIMS, body={}),
        400,
        "malformed_request",
    )
    once = key()
    first = await call(
        flow.api, "POST", path, sub=VIEWER, claims=VIEWER_CLAIMS, idempotency=once, body={}
    )
    assert first.status_code == 200, first.text
    receipt = first.json()
    assert receipt["mode"] == "self" and receipt["state"] == "done"
    assert receipt["deleted"] == 1 and receipt["receipt_id"].startswith("rcpt-")
    again = await call(
        flow.api, "POST", path, sub=VIEWER, claims=VIEWER_CLAIMS, idempotency=once, body={}
    )
    assert again.status_code == 200 and again.json() == receipt  # noqa: PLR2004

    async with ctx.db.session() as session:
        left = (
            (await session.execute(select(PersonalApp).where(PersonalApp.sub == VIEWER)))
            .scalars()
            .all()
        )
        journal = (await session.execute(select(MeErasure))).scalars().all()
        events = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "me.data_erased")
                )
            )
            .scalars()
            .all()
        )
    assert left == []
    assert [(j.category, j.receipt_id, j.deleted, j.app_ids) for j in journal] == [
        ("favourites", receipt["receipt_id"], 1, [board_id])
    ]
    assert len(events) == 1
    assert events[0].body["data"] == {
        "category": "favourites",
        "deleted": 1,
        "receipt_id": receipt["receipt_id"],
        "operation_id": receipt["operation_id"],
        "correlation_id": CORRELATION,
    }


async def test_the_journal_deletes_erased_favourites_again_after_a_restore(
    flow: Any, ctx: AppContext
) -> None:
    board_id, _ = await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    star = f"/api/v1/me/favourites/{board_id}"
    assert (await flow.api.request("PUT", star, VIEWER, claims=VIEWER_CLAIMS)).status_code == 204  # noqa: PLR2004
    erased = await call(
        flow.api,
        "POST",
        "/data/favourites/erase",
        sub=VIEWER,
        claims=VIEWER_CLAIMS,
        idempotency=key(),
        body={},
    )
    assert erased.status_code == 200, erased.text
    # a restore brings the row back
    async with ctx.db.session() as session:
        session.add(
            PersonalApp(
                tenant_id="acme", sub=VIEWER, kind="favourite", app_id=uuid.UUID(board_id), seq=9
            )
        )
    reapplied = await flow.api.request(
        "POST",
        "/api/v1/subjects/journal:reapply",
        "u-priv",
        claims={"roles": ("privacy_coordinator",)},
    )
    assert reapplied.status_code == 200, reapplied.text
    assert reapplied.json()["rows_deleted"] == 1
    async with ctx.db.session() as session:
        assert (await session.execute(select(PersonalApp))).scalars().all() == []


async def test_a_request_for_app_rows_goes_to_the_privacy_coordinators(
    api: Any, ctx: AppContext
) -> None:
    path = "/data/app_rows/erasure-request"
    once = key()
    first = await call(
        api, "POST", path, idempotency=once, body={"kind": "erasure", "note": "Bitte"}
    )
    assert first.status_code == 202, first.text
    receipt = first.json()
    assert receipt["mode"] == "request" and receipt["state"] == "registered"
    assert "deleted" not in receipt
    again = await call(
        api, "POST", path, idempotency=once, body={"kind": "erasure", "note": "Bitte"}
    )
    assert again.status_code == 202 and again.json() == receipt  # noqa: PLR2004
    async with ctx.db.session() as session:
        requests = (await session.execute(select(SubjectRequest))).scalars().all()
    assert [(r.kind, r.origin, r.subject_sub, r.status) for r in requests] == [
        ("erasure", "self", PERSON, "erasure_pending")
    ]
    assert receipt["receipt_id"] == requests[0].reference
    problem(
        await call(api, "POST", path, idempotency=key(), body={"kind": "erasure", "extra": 1}),
        400,
        "malformed_request",
    )


async def test_a_correction_goes_to_the_coordinators_and_starts_no_search(
    api: Any, ctx: AppContext, monkeypatch: Any
) -> None:
    """Art. 16: up to 2000 characters, never a store scan and never an erasure."""

    async def scan(*_args: Any) -> list[dict[str, Any]]:
        raise AssertionError("a correction must not search the app stores")

    monkeypatch.setattr(subjects, "scan_stores", scan)
    path = "/data/app_rows/erasure-request"
    note = "x" * 2000
    first = await call(
        api, "POST", path, idempotency=key(), body={"kind": "rectification", "note": note}
    )
    assert first.status_code == 202, first.text
    receipt = first.json()
    assert set(receipt) == {"receipt_id", "operation_id", "mode", "state"}
    assert (receipt["mode"], receipt["state"]) == ("request", "registered")
    long = problem(
        await call(
            api, "POST", path, idempotency=key(), body={"kind": "rectification", "note": note + "x"}
        ),
        422,
        "invalid",
    )
    assert long["errors"] == [{"pointer": "/note", "code": "too_long"}]
    unknown = problem(
        await call(api, "POST", path, idempotency=key(), body={"kind": "access"}), 422, "invalid"
    )
    assert unknown["errors"] == [{"pointer": "/kind", "code": "not_an_option"}]
    async with ctx.db.session() as session:
        (row,) = (await session.execute(select(SubjectRequest))).scalars().all()
    assert (row.kind, row.status, row.results, row.note) == (
        "rectification",
        "rectification_open",
        [],
        note,
    )
    assert row.erasure_requested_by is None


async def test_open_corrections_are_limited_per_person(api: Any) -> None:
    path = "/data/app_rows/erasure-request"
    for n in range(MAX_OPEN_CORRECTIONS):
        body = {"kind": "rectification", "note": f"Entry {n}"}
        filed = await call(api, "POST", path, idempotency=key(), body=body)
        assert filed.status_code == 202, filed.text
    body = {"kind": "rectification", "note": "One more"}
    problem(await call(api, "POST", path, idempotency=key(), body=body), 409, "not_allowed_now")
    assert (await call(api, "POST", path, idempotency=key(), body={})).status_code == 202


async def test_requests_to_enable_a_process_are_shown_and_exported(
    api: Any, ctx: AppContext
) -> None:
    async with ctx.db.session() as session:
        for sub, workflow in ((PERSON, "leave"), ("u-other", "travel")):
            session.add(
                FlowEnableRequest(
                    tenant_id="acme",
                    workflow=workflow,
                    title=workflow.title(),
                    sub=sub,
                    state="open",
                    created_at=ctx.clock(),
                )
            )
    summary = (await call(api, "GET", "/data/summary")).json()["categories"]
    assert {c["id"]: c["count"] for c in summary}["process_requests"] == 1
    (own,) = (await call(api, "GET", "/data/export")).json()["process_requests"]
    assert (own["workflow"], own["title"], own["state"]) == ("leave", "Leave", "open")
    assert set(own) == {"workflow", "title", "state", "created_at", "closed_at", "reason"}


async def test_started_processes_are_exported_and_erased_with_a_receipt(
    api: Any, ctx: AppContext, monkeypatch: Any
) -> None:
    runs: dict[tuple[str, str], list[dict[str, Any]]] = {
        ("acme", PERSON): [{"run_id": "r-1", "target": "vacation"}, {"run_id": "r-2"}],
        ("acme", "u-other"): [{"run_id": "r-3"}],
    }

    async def runs_of(_session: Any, tenant: str, sub: str) -> list[dict[str, Any]]:
        return runs.get((tenant, sub), [])

    async def erase_runs(_session: Any, tenant: str, sub: str) -> int:
        return len(runs.pop((tenant, sub), []))

    monkeypatch.setattr(flow_requests, "runs_of", runs_of)
    monkeypatch.setattr(flow_requests, "erase_runs", erase_runs)
    export = await call(api, "GET", "/data/export")
    assert [r["run_id"] for r in export.json()["started_processes"]] == ["r-1", "r-2"]
    summary = await call(api, "GET", "/data/summary")
    counts = {c["id"]: c["count"] for c in summary.json()["categories"]}
    assert counts["started_processes"] == 2  # noqa: PLR2004

    path, once = "/data/started_processes/erase", key()
    problem(
        await call(api, "POST", path, auth_age=600, idempotency=key(), body={}),
        403,
        "step_up_required",
    )
    erased = await call(api, "POST", path, idempotency=once, body={})
    assert erased.status_code == 200, erased.text
    receipt = erased.json()
    # exactly the members of the kit's erasure_receipt for mode self
    assert set(receipt) == {"receipt_id", "operation_id", "mode", "state", "deleted"}
    assert (receipt["mode"], receipt["state"], receipt["deleted"]) == ("self", "done", 2)
    again = await call(api, "POST", path, idempotency=once, body={})
    assert again.json() == receipt
    assert list(runs) == [("acme", "u-other")]
    after = await call(api, "GET", "/data/export")
    assert after.json()["started_processes"] == []
    async with ctx.db.session() as session:
        (event,) = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "me.data_erased")
                )
            )
            .scalars()
            .all()
        )
    assert event.body["data"]["category"] == "started_processes"
    assert event.body["data"]["receipt_id"] == receipt["receipt_id"]


async def test_erased_processes_stay_erased_after_a_restore(flow: Any, ctx: AppContext) -> None:
    """The journal removes what was started before the deletion, not what came after it."""
    app = await flow.create_app("vacation")

    def started(run_id: str, at: datetime) -> FlowRunStart:
        return FlowRunStart(
            tenant_id="acme",
            sub=PERSON,
            app_id=uuid.UUID(app["id"]),
            target="vacation",
            run_id=run_id,
            started_at=at,
        )

    now = ctx.clock()
    async with ctx.db.session() as session:
        session.add(started("1", now - timedelta(days=2)))
    erased = await call(
        flow.api, "POST", "/data/started_processes/erase", idempotency=key(), body={}
    )
    assert erased.status_code == 200, erased.text
    assert erased.json()["deleted"] == 1
    # The restored backup brings the old run back; the other one was started later.
    async with ctx.db.session() as session:
        session.add(started("1", now - timedelta(days=2)))
        session.add(started("2", now + timedelta(days=1)))
    reapplied = await flow.api.request(
        "POST",
        "/api/v1/subjects/journal:reapply",
        "u-priv",
        claims={"roles": ("privacy_coordinator",), "auth_time": int(time.time())},
    )
    assert reapplied.status_code == 200, reapplied.text
    assert reapplied.json() == {"rows_deleted": 1}
    export = await call(flow.api, "GET", "/data/export")
    assert [r["run_id"] for r in export.json()["started_processes"]] == ["2"]


async def test_categories_without_a_deletion_route_are_unknown(api: Any) -> None:
    problem(
        await call(api, "POST", "/data/owned_apps/erase", idempotency=key(), body={}),
        404,
        "unknown_operation",
    )


async def test_concurrent_writes_with_one_etag_lose_one_with_stale(api: Any) -> None:
    """Two replacements against the same ETag: one wins, the other answers 412 (no lost update)."""
    etag = (await read(api))["groups"]["apps"]["etag"]
    answers = await asyncio.gather(
        *(
            call(
                api,
                "PUT",
                "/apps",
                if_match=etag,
                idempotency=key(),
                body={"remember_recent": value},
            )
            for value in (False, True)
        )
    )
    assert sorted(a.status_code for a in answers) == [200, 412], [a.text for a in answers]
    (won,) = [a for a in answers if a.status_code == 200]  # noqa: PLR2004
    (lost,) = [a for a in answers if a.status_code != 200]  # noqa: PLR2004
    assert problem(lost, 412, "stale")["etag"] == won.json()["etag"]
    assert (await read(api))["groups"]["apps"] == {
        "etag": won.json()["etag"],
        "values": won.json()["values"],
    }


async def test_the_me_channel_never_rewrites_the_stored_profile(flow: Any, ctx: AppContext) -> None:
    """A Me token with fewer claims than the console's must not drop roles or groups."""
    console = {"roles": ("works_council",), "groups": ("controlling",), "ty_dept": "HR"}
    await flow.touch(PERSON, **console)
    response = await call(flow.api, "GET", "", claims={})
    assert response.status_code == 200, response.text
    async with ctx.db.session() as session:
        record = (
            await session.execute(select(PrincipalRecord).where(PrincipalRecord.sub == PERSON))
        ).scalar_one()
    assert (record.roles, record.groups, record.department) == (
        ["works_council"],
        ["controlling"],
        "HR",
    )


async def _seed_everything(flow: Any, ctx: AppContext) -> str:
    """One row of every category Studio keeps for VIEWER beyond the lists; the app id."""
    board_id, _ = await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    reported = await flow.api.request(
        "POST",
        f"/api/v1/apps/{board_id}/problem-reports",
        VIEWER,
        claims=VIEWER_CLAIMS,
        json={"category": "not_working", "message": "Button does nothing"},
    )
    assert reported.status_code == 201, reported.text
    now = datetime.now(UTC)
    async with ctx.db.session() as session:
        session.add_all(
            [
                QualificationEvidence(
                    tenant_id="acme",
                    sub=VIEWER,
                    level=2,
                    source="course",
                    achieved_at=now - timedelta(days=3),
                    valid_until=now + timedelta(days=300),
                    signature="0" * 64,
                ),
                LegacyTool(
                    tenant_id="acme",
                    name="Urlaubsliste.xlsx",
                    kind="spreadsheet",
                    location="share://team/urlaub.xlsx",
                    team="controlling",
                    accountable_sub=VIEWER,
                    data_class="internal",
                    created_by=flow.AUTHOR,
                ),
                ReviewerDeputy(
                    tenant_id="acme",
                    principal_sub=VIEWER,
                    deputy_sub=flow.AUTHOR,
                    roles=["team_reviewer"],
                    valid_from=now,
                    valid_until=now + timedelta(days=7),
                ),
            ]
        )
    return board_id


async def test_summary_and_export_cover_everything_studio_keeps(flow: Any, ctx: AppContext) -> None:
    """PLT-57-A2 / ME-20-A2: profile, qualifications, legacy tools, reports and deputies too."""
    await _seed_everything(flow, ctx)
    summary = await call(flow.api, "GET", "/data/summary", sub=VIEWER, claims=VIEWER_CLAIMS)
    assert summary.status_code == 200, summary.text
    counts = {c["id"]: c["count"] for c in summary.json()["categories"]}
    assert counts == {
        "favourites": 0,
        "recent_apps": 0,
        "started_processes": 0,
        "process_requests": 0,
        "owned_apps": 0,
        "app_rows": 0,
        "profile": 1,
        "qualifications": 1,
        "legacy_tools": 1,
        "problem_reports": 1,
        "deputies": 1,
    }
    for category in summary.json()["categories"]:
        assert category["purpose"]["de"] and category["purpose"]["en"]
        assert category["retention"]["de"] and category["retention"]["en"]
        assert "urlaub" not in str(category).lower() and "button" not in str(category).lower()

    exported = await call(flow.api, "GET", "/data/export", sub=VIEWER, claims=VIEWER_CLAIMS)
    assert exported.status_code == 200, exported.text
    body = exported.json()
    assert body["profile"]["roles"] == [] and body["profile"]["groups"] == ["controlling"]
    assert [(q["level"], q["source"]) for q in body["qualifications"]] == [(2, "course")]
    assert body["legacy_tools"] == [
        {
            "name": "Urlaubsliste.xlsx",
            "kind": "spreadsheet",
            "team": "controlling",
            "status": "active",
            "role": "accountable",
        }
    ]
    (report,) = body["problem_reports"]
    assert report["message"] == "Button does nothing"
    assert report["category"] == "not_working" and report["app_name"] == "Kpi-Board"
    assert report["support_code"].startswith("TY-")
    (deputy,) = body["deputies"]
    assert deputy["as"] == "principal" and deputy["roles"] == ["team_reviewer"]
    # the other person is named as the console shows them, never by subject
    assert flow.AUTHOR not in str(body["deputies"])


async def test_a_later_star_of_an_erased_app_survives_a_reapply(flow: Any, ctx: AppContext) -> None:
    """The journal removes only what the erasure removed, not what the person added since."""
    board_id, _ = await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    star = f"/api/v1/me/favourites/{board_id}"
    assert (await flow.api.request("PUT", star, VIEWER, claims=VIEWER_CLAIMS)).status_code == 204  # noqa: PLR2004
    erased = await call(
        flow.api,
        "POST",
        "/data/favourites/erase",
        sub=VIEWER,
        claims=VIEWER_CLAIMS,
        idempotency=key(),
        body={},
    )
    assert erased.status_code == 200, erased.text
    # the person stars the same app again; a backup taken now holds both
    assert (await flow.api.request("PUT", star, VIEWER, claims=VIEWER_CLAIMS)).status_code == 204  # noqa: PLR2004
    reapplied = await flow.api.request(
        "POST",
        "/api/v1/subjects/journal:reapply",
        "u-priv",
        claims={"roles": ("privacy_coordinator",)},
    )
    assert reapplied.status_code == 200, reapplied.text
    assert reapplied.json()["rows_deleted"] == 0
    async with ctx.db.session() as session:
        kept = (await session.execute(select(PersonalApp))).scalars().all()
        journal = (await session.execute(select(MeErasure))).scalars().one()
    assert [(row.kind, str(row.app_id)) for row in kept] == [("favourite", board_id)]
    # the receipt keeps how many were deleted; the journal no longer names the app
    assert journal.deleted == 1 and journal.app_ids == []


async def test_the_export_names_the_reason_of_a_rejected_correction(api: Any) -> None:
    """Written for the person, so their copy holds it; requests without one say so."""
    path = "/data/app_rows/erasure-request"
    note = {"kind": "rectification", "note": "Wrong date"}
    asked = await call(api, "POST", path, idempotency=key(), body=note)
    assert asked.status_code == 202, asked.text  # noqa: PLR2004
    (before,) = (await call(api, "GET", "/data/export")).json()["requests"]
    assert before["answer"] is None

    coordinator = {"roles": ("privacy_coordinator",), "auth_time": int(time.time())}
    listed = await api.request("GET", "/api/v1/subjects/requests", "u-priv", claims=coordinator)
    (request,) = listed.json()
    closed = await api.request(
        "POST",
        f"/api/v1/subjects/requests/{request['id']}:close",
        "u-priv",
        claims=coordinator,
        json={"outcome": "rejected", "reason": "The date is right."},
    )
    assert closed.status_code == 200, closed.text  # noqa: PLR2004
    (after,) = (await call(api, "GET", "/data/export")).json()["requests"]
    assert (after["status"], after["answer"]) == ("rectification_rejected", "The date is right.")
    other = await call(api, "GET", "/data/export", sub="u-other")
    assert other.json()["requests"] == []
