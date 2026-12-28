"""Studio as a task source of "Meine Aufgaben" (STU-22, PLT-81, security 1.4).

``GET /api/v1/me/tasks`` and ``GET /api/v1/me/tasks/summary`` answer the
calling person's own open tasks in ``papaia.task-item/1``. The bodies are
checked against the schema of the contract package (``task-item.v1``, copied
into ``fixtures/`` until the vendored package carries it), so the shared
collector accepts them as they are.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from sqlalchemy import select

from papaia_studio_control_plane.api import tasks as tasks_api
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import PrincipalRecord, ReviewerDeputy

SCHEMA = json.loads(
    (Path(__file__).parent / "fixtures" / "task-item.v1.schema.json").read_text(encoding="utf-8")
)
_REGISTRY: Registry[Any] = Registry().with_resource(SCHEMA["$id"], Resource.from_contents(SCHEMA))

REVIEWER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
OTHER_REVIEWER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-frank"}
KILL = {"roles": ("killswitch",)}
TASKS = "/api/v1/me/tasks"
SUMMARY = "/api/v1/me/tasks/summary"


def _check(document: Any, pointer: str) -> None:
    validator = Draft202012Validator(
        {"$ref": SCHEMA["$id"] + pointer}, registry=_REGISTRY, format_checker=FormatChecker()
    )
    problems = [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(document)]
    assert problems == []


async def _list(flow: Any, sub: str, claims: dict[str, Any]) -> list[dict[str, Any]]:
    response = await flow.api.request("GET", TASKS, sub, claims=claims)
    assert response.status_code == 200, response.text
    body = response.json()
    _check(body, "#/$defs/list")
    ids = [item["id"] for item in body["tasks"]]
    assert len(ids) == len(set(ids))
    assert {item["source"] for item in body["tasks"]} <= {"studio"}
    tasks: list[dict[str, Any]] = body["tasks"]
    return tasks


async def _summary(flow: Any, sub: str, claims: dict[str, Any]) -> dict[str, Any]:
    response = await flow.api.request("GET", SUMMARY, sub, claims=claims)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    _check(body, "#/$defs/summary")
    assert body["overdue"] <= body["open"]
    return body


async def _trigger_kill(flow: Any) -> str:
    app = await flow.create_app("calc")
    triggered = await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "app", "target": app["id"], "reason": "Suspicious exports"},
    )
    assert triggered.status_code == 201, triggered.text
    return str(triggered.json()["id"])


async def test_list_and_summary_follow_the_shared_task_format(flow: Any) -> None:
    _, release = await flow.shared_app_in_review()
    await flow.touch(flow.REVIEWER, **REVIEWER)
    items = await _list(flow, flow.REVIEWER, REVIEWER)
    (item,) = [i for i in items if i["kind"] == "review"]
    assert item["ref"]["release_id"] == release["id"]
    assert item["decide"] == {"where": "studio", "max_age_s": 300, "one_click": False}
    # Timestamps carry an offset (RFC 3339), as the shared format requires.
    assert item["due_at"].endswith(("Z", "+00:00"))
    summary = await _summary(flow, flow.REVIEWER, REVIEWER)
    assert summary["open"] == len(items)
    assert summary["overdue"] == 0


async def test_another_persons_task_is_never_returned(
    flow: Any, ctx: AppContext, clock: Any
) -> None:
    _, release = await flow.shared_app_in_review()
    await flow.touch(flow.REVIEWER, **REVIEWER)
    await flow.touch("u-frank", **OTHER_REVIEWER)
    review = await flow.review_of(release["id"], **REVIEWER)
    # Both reviewers may take the open review.
    assert [i["kind"] for i in await _list(flow, "u-frank", OTHER_REVIEWER)] == ["review"]
    claim = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:claim",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer"},
    )
    assert claim.status_code == 200, claim.text
    # Claimed, it is Carol's task: Frank no longer gets it, Carol still does.
    assert await _list(flow, "u-frank", OTHER_REVIEWER) == []
    assert (await _summary(flow, "u-frank", OTHER_REVIEWER))["open"] == 0
    assert [i["kind"] for i in await _list(flow, flow.REVIEWER, REVIEWER)] == ["review"]
    # The requester never gets the review of their own request.
    author = flow.author_claims(roles=("team_reviewer",), qual="Q4")
    assert await _list(flow, flow.AUTHOR, author) == []
    # The same subject in another tenant is another person.
    foreign = {**REVIEWER, "tenant": "globex"}
    assert await _list(flow, flow.REVIEWER, foreign) == []
    assert (await _summary(flow, flow.REVIEWER, foreign))["open"] == 0
    # An overdue claimed review reaches the deputy, but nobody else.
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
    clock.now += timedelta(days=30)
    dan = {"groups": ("sales",), "qual": "Q3", "person": "p-dan"}
    (deputy,) = await _list(flow, "u-dan", dan)
    assert deputy["kind"] == "deputy_review"
    assert await _list(flow, "u-eve", dan) == []
    assert await _list(flow, "u-frank", OTHER_REVIEWER) == []


async def test_kill_switch_task_counts_as_overdue_after_its_deadline(flow: Any, clock: Any) -> None:
    await _trigger_kill(flow)
    assert await _list(flow, "u-ops", KILL) == []
    before = await _summary(flow, "u-ops2", KILL)
    assert (before["open"], before["overdue"]) == (1, 0)
    clock.now += timedelta(hours=49)
    after = await _summary(flow, "u-ops2", KILL)
    assert (after["open"], after["overdue"]) == (1, 1)
    # Only the list changes the revision; time passing alone does not.
    assert after["revision"] == before["revision"]


async def test_revision_changes_whenever_the_list_changes(flow: Any) -> None:
    kill_id = await _trigger_kill(flow)
    first = await _summary(flow, "u-ops2", KILL)
    assert (await _summary(flow, "u-ops2", KILL))["revision"] == first["revision"]
    empty = await _summary(flow, "u-ops", KILL)
    assert empty["open"] == 0
    assert empty["revision"] != first["revision"]
    confirmed = await flow.api.request(
        "POST", f"/api/v1/killswitches/{kill_id}:confirm", "u-ops2", claims=KILL
    )
    assert confirmed.status_code == 200, confirmed.text
    done = await _summary(flow, "u-ops2", KILL)
    assert done["open"] == 0
    assert done["revision"] != first["revision"]


@pytest.mark.parametrize("path", [TASKS, SUMMARY])
@pytest.mark.parametrize("query", ["sub=u-carol", "limit=5", "x"])
async def test_task_routes_take_no_query_parameters(flow: Any, path: str, query: str) -> None:
    response = await flow.api.request("GET", f"{path}?{query}", "u-ops2", claims=KILL)
    assert response.status_code == 422, response.text


async def test_the_task_channel_reaches_only_the_task_routes(flow: Any) -> None:
    claims = {**KILL, "ty_channel": "tasks"}
    for path in (TASKS, SUMMARY):
        allowed = await flow.api.request("GET", path, "u-ops2", claims=claims)
        assert allowed.status_code == 200, allowed.text
    for method, path in (
        ("GET", "/api/v1/me"),
        ("GET", "/api/v1/apps"),
        ("POST", "/api/v1/apps"),
        ("POST", "/api/v1/killswitches"),
        ("GET", "/api/v1/killswitches"),
    ):
        refused = await flow.api.request(method, path, "u-ops2", claims=claims, json={})
        assert refused.status_code == 403, (method, path, refused.text)
        assert refused.json()["code"] == "channel_forbidden"


@pytest.mark.parametrize(
    "caller", [None, "papaia-me", "papaia-studio-gateway", "papaia-work", "flow-console", "evil"]
)
async def test_the_control_plane_checks_the_caller_again(flow: Any, caller: str | None) -> None:
    """A gateway that forgot its own check still opens nothing beyond the table (ADR-0091)."""
    claims = {**KILL, "ty_channel": "tasks", **({"ty_caller": caller} if caller else {})}
    apps = "/api/v1/apps/catalog"
    expected = {
        TASKS: caller != "evil",
        SUMMARY: caller != "evil",
        f"{apps}?limit=200": caller == "flow-console",
        apps: False,
        f"{apps}?limit=50": False,
        f"{apps}?limit=200&q=x": False,
        "/api/v1/apps/facets": False,
        "/api/v1/apps": False,
        "/api/v1/me": False,
        "/api/v1/me/apps": False,
        "/api/v1/me/section": False,
        "/api/v1/killswitches": False,
    }
    for path, allowed in expected.items():
        answer = await flow.api.request("GET", path, "u-ops2", claims=claims)
        assert answer.status_code == (200 if allowed else 403), (path, answer.text)


@pytest.mark.parametrize(
    "extra",
    [
        {"ty_channel": "tasks", "ty_caller": "papaia-me"},
        {"ty_channel": "builder", "ty_caller": "papaia-work"},
    ],
)
async def test_a_call_of_another_module_never_rewrites_the_person(
    flow: Any, ctx: AppContext, extra: dict[str, str]
) -> None:
    """Exchanged tokens may lack groups and roles; the console's sign-in stays what counts."""
    await flow.touch(flow.REVIEWER, groups=("sales",), **REVIEWER)
    thin = {"roles": (), "groups": (), "person": "p-carol", **extra}
    assert (await flow.api.request("GET", TASKS, flow.REVIEWER, claims=thin)).status_code == 200
    async with ctx.db.session() as session:
        record = (
            await session.execute(
                select(PrincipalRecord).where(
                    PrincipalRecord.tenant_id == "acme", PrincipalRecord.sub == flow.REVIEWER
                )
            )
        ).scalar_one()
        assert (record.roles, record.groups) == (["team_reviewer"], ["sales"])


async def test_the_level_of_the_last_sign_in_counts_for_a_token_without_one(flow: Any) -> None:
    """The exchange of Me and the workplace names no level; the reviews still belong there."""
    await flow.shared_app_in_review()
    thin = {**REVIEWER, "qual": None, "ty_channel": "tasks", "ty_caller": "papaia-me"}

    async def reviews(claims: dict[str, Any]) -> list[str]:
        return [
            i["kind"] for i in await _list(flow, flow.REVIEWER, claims) if i["kind"] == "review"
        ]

    # Never signed in to the console: nothing to go by.
    assert await reviews(thin) == []
    await flow.touch(flow.REVIEWER, **REVIEWER)
    assert await reviews(thin) == ["review"]
    own = await flow.api.request("GET", "/api/v1/me/data", flow.REVIEWER, claims=REVIEWER)
    (level,) = own.json()["qualifications"]
    assert (level["level"], level["source"]) == (4, "idp_claim")
    # A level the token does name wins, and a level taken away is gone with the next sign-in.
    assert await reviews({**thin, "qual": "Q1"}) == []
    await flow.touch(flow.REVIEWER, **{**REVIEWER, "qual": None})
    assert await reviews(thin) == []


async def test_studio_administration_holds_no_duty(flow: Any) -> None:
    """What ``studio-admin`` gives (gateway ``claims.BASE_ROLES``) opens no duty (ADR-0091)."""
    app_id, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"], **REVIEWER)
    admin = {
        "roles": ("studio-admin", "platform_admin", "connector_admin", "inventory_admin"),
        "qual": "Q4",
        "person": "p-admin",
        "groups": ("sales",),
    }
    stop = {"level": "app", "target": app_id, "reason": "no duty role held"}
    refused = await flow.api.request(
        "POST", "/api/v1/killswitches", "u-admin", claims=admin, json=stop
    )
    assert refused.status_code == 403, refused.text
    resolved = await flow.api.request(
        "POST",
        "/api/v1/trail:reidentify",
        "u-admin",
        claims=admin,
        json={
            "pseudonyms": ["0" * 64],
            "justification": "no duty role is held by administering",
            "incident_reference": "INC-1",
        },
    )
    assert resolved.status_code == 403, resolved.text
    for role in ("dpo", "iso", "works_council", "data_owner", "team_reviewer"):
        approved = await flow.api.request(
            "POST",
            f"/api/v1/reviews/{review['id']}:approve",
            "u-admin",
            claims=admin,
            json={"role": role},
        )
        # 422 where the review asks for no such role, 403 where it does.
        assert approved.status_code in {403, 422}, (role, approved.text)
        assert role != "team_reviewer" or approved.status_code == 403
    after = await flow.review_of(release["id"], **REVIEWER)
    assert after["status"] == review["status"]


def test_texts_become_one_line_of_at_most_200_characters() -> None:
    line = tasks_api.one_line("Prüfung:\n" + "x" * 300 + "\x7f")
    assert len(line) == 200
    assert "\n" not in line
    assert "\x7f" not in line
    assert tasks_api.one_line(" \t ") == "-"
    assert tasks_api.label(None) is None
    assert tasks_api.label("a\tb") == "a b"
    assert tasks_api.ref_value("crm/Pipeline Tool") == "crm_Pipeline_Tool"
    assert tasks_api.ref_value("") == "-"


def test_timestamps_always_carry_an_offset() -> None:
    naive = datetime(2026, 11, 23, 8, 30)  # noqa: DTZ001 - a database without zones
    assert tasks_api.instant(naive) == datetime(2026, 11, 23, 8, 30, tzinfo=UTC)
    assert tasks_api.instant(None) is None
