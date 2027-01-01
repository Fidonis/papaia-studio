"""Which workflows use an app, and requests for workflows, for the console (ADR-0123).

Flow 0.5 answers both for the person (Flow ADR 0234, ADR 0235); a Flow before
it has no such route, and the console keeps its earlier way.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
import respx
import test_flow_routes
from gateway_testkit import Harness
from issuer_double import IssuerDouble, claims_of
from test_flow_routes import Links, RequestsControlPlane, _harness, _post
from test_flow_seam import FLOW, FLOW_TEXT, TOKEN_ENDPOINT, problem

from papaia_studio_gateway.flow_steps import (
    FlowReference,
    app_uses,
    parse_references,
    parse_requests,
)

#: The console and the control plane of the processes' tests.
console = test_flow_routes.console
control_plane = test_flow_routes.control_plane

USES = "/gw/v1/flow/app-uses"
REQUESTS = "/gw/v1/flow/workflow-requests"
APP = "0f8fad5b-d9cb-469f-a165-70867728950e"
OTHER = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
SLUG = "einkauf"
#: The console names each attempt with a new UUID.
ATTEMPT = str(uuid.UUID(int=0x6F1C2B9E11114C4C88880123456789AB))
OTHER_ATTEMPT = str(uuid.UUID(int=0x6F1C2B9E11114C4C88880123456789AC))
OPERATION = f"{FLOW}/api/v1/catalog-operations/studio.api/assign_entry/workflows"


def references(*workflows: dict[str, Any], truncated: bool = False) -> dict[str, Any]:
    """Flow's answer of a reference route (its real members)."""
    return {
        "workflows": [
            {
                "workflow": "w",
                "title": "W",
                "folder": "/einkauf",
                "status": "active",
                "has_active": True,
                "steps": [],
                **w,
            }
            for w in workflows
        ],
        "truncated": truncated,
    }


def served(workflow: str, title: str, **extra: Any) -> dict[str, Any]:
    step = {"id": "check", "title": "Prüfen", "type": "approval@1", "via": "studio_app"}
    return {"workflow": workflow, "title": title, "steps": [step], **extra}


def assigning(workflow: str, app: str | None) -> dict[str, Any]:
    step = {
        "id": "give",
        "title": "Zuweisen",
        "type": "studio-api/assign-entry@1",
        "via": "operation",
        "app": app,
    }
    return {"workflow": workflow, "title": workflow.title(), "steps": [step]}


def _flow(router: respx.MockRouter, answers: dict[str, Any]) -> dict[str, respx.Route]:
    router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
    routes = {}
    for url, answer in answers.items():
        response = (
            answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)
        )
        routes[url] = router.get(url).mock(return_value=response)
    return routes


def _app(**flags: bool) -> dict[str, Any]:
    return {"id": APP, "slug": SLUG, **flags}


# ------------------------------------------------------------------ app uses


async def test_the_workflows_of_an_app_come_from_flow_for_the_person(console: Harness) -> None:
    with respx.mock() as router:
        routes = _flow(
            router,
            {
                f"{FLOW}/api/v1/studio-apps/{APP}/workflows": references(
                    served("approve-order", "Bestellung freigeben")
                ),
                f"{FLOW}/api/v1/studio-apps/{SLUG}/workflows": references(
                    served("approve-order", "Bestellung freigeben", status="draft"),
                    served("check-note", "Lieferschein prüfen", has_active=False, status="draft"),
                ),
                OPERATION: references(
                    assigning("dispatch", SLUG),
                    assigning("any-app", None),
                    assigning("other-app", "lager"),
                    truncated=True,
                ),
            },
        )
        response = await _post(console, USES, {"apps": [_app(serves=True, assigns=True)]})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert (body["state"], body["console"]) == ("ready", "https://flow.corp.example")
    found = body["apps"][APP]
    # One entry per workflow; a step that fixes another app does not count.
    assert [(u["workflow"], u["serves_step"], u["assigns"]) for u in found["uses"]] == [
        ("any-app", False, "run"),
        ("approve-order", True, None),
        ("dispatch", False, "fixed"),
        ("check-note", True, None),
    ]
    assert found["uses"][1] == {
        "workflow": "approve-order",
        "title": "Bestellung freigeben",
        "status": "active",
        "has_active": True,
        "serves_step": True,
        "assigns": None,
    }
    assert found["truncated"] is True
    for route in routes.values():
        assert route.call_count == 1
        token = route.calls.last.request.headers["authorization"].removeprefix("Bearer ")
        assert (claims_of(token)["aud"], claims_of(token)["sub"]) == ("flow", "u-alice")
        # The relay forwards no query on these routes.
        assert route.calls.last.request.url.query == b""


async def test_the_operation_is_asked_once_for_all_apps_and_only_when_needed(
    console: Harness,
) -> None:
    apps = [
        {"id": APP, "slug": SLUG, "assigns": True},
        {"id": OTHER, "slug": "lager", "assigns": True},
        {"id": "11111111-2222-4333-8444-555555555555", "slug": "nur-lesen"},
    ]
    with respx.mock() as router:
        routes = _flow(router, {OPERATION: references(assigning("dispatch", "lager"))})
        body = (await _post(console, USES, {"apps": apps})).json()
    assert routes[OPERATION].call_count == 1
    assert body["apps"][APP]["uses"] == []
    assert [u["workflow"] for u in body["apps"][OTHER]["uses"]] == ["dispatch"]
    # An app that neither serves a step nor assigns entries needs no call.
    assert body["apps"]["11111111-2222-4333-8444-555555555555"] == {
        "uses": [],
        "truncated": False,
    }


@pytest.mark.parametrize("status", [404, 405, 501])
async def test_an_older_flow_is_unsupported_not_an_error(console: Harness, status: int) -> None:
    with respx.mock() as router:
        _flow(router, {OPERATION: problem(status, "FLOW-RELAY-NOT-FORWARDED")})
        response = await _post(console, USES, {"apps": [_app(assigns=True)]})
    assert (response.status_code, response.json()) == (
        200,
        {"state": "unsupported", "apps": {}, "console": None},
    )
    assert FLOW_TEXT not in response.text


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError("refused"),
        httpx.Response(503),
        problem(401, "FLOW-API-UNAUTHENTICATED"),
        httpx.Response(200, content=b"<html>"),
        httpx.Response(200, json={"workflows": "none"}),
    ],
    ids=["unreachable", "down", "token", "not-json", "malformed"],
)
async def test_a_failing_flow_is_unavailable_without_a_list(console: Harness, answer: Any) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        route = router.get(OPERATION)
        route.mock(side_effect=answer) if isinstance(answer, Exception) else route.mock(
            return_value=answer
        )
        response = await _post(console, USES, {"apps": [_app(assigns=True)]})
    assert (response.status_code, response.json()) == (
        200,
        {"state": "unavailable", "apps": {}, "console": None},
    )


@pytest.mark.parametrize(("links", "state"), [("absent", "absent"), ("stopped", "stopped")])
async def test_a_missing_flow_is_a_state_without_a_call(
    control_plane: RequestsControlPlane,
    links: str,
    state: str,
) -> None:
    h = await _harness(control_plane)
    h.gateway.links = Links(links)  # type: ignore[assignment]
    with respx.mock(assert_all_called=False) as router:
        calls = router.route()
        response = await _post(h, USES, {"apps": [_app(serves=True)]})
        listed = await h.client.get(REQUESTS)
    assert response.json() == {"state": state, "apps": {}, "console": None}
    assert listed.json() == {"state": state, "items": [], "open_max": 0, "console": None}
    assert not calls.called


@pytest.mark.parametrize(
    "body",
    [
        {"apps": []},
        {"apps": [{"id": "x", "slug": SLUG}]},
        {"apps": [{"id": APP, "slug": "Einkauf!"}]},
        {"apps": [{"id": APP, "slug": SLUG, "serves": "yes"}]},
        {"apps": [_app()] * 51},
        {"apps": [_app()], "more": 1},
    ],
    ids=["none", "id", "slug", "flag", "too-many", "unknown"],
)
async def test_the_apps_are_read_strictly(console: Harness, body: Any) -> None:
    with respx.mock(assert_all_called=False) as router:
        calls = router.route()
        response = await _post(console, USES, body)
    assert response.status_code == 400, response.text
    assert not calls.called


async def test_the_uses_need_the_csrf_token(console: Harness) -> None:
    response = await console.client.post(USES, json={"apps": [_app(serves=True)]})
    assert response.status_code == 403


def test_the_references_are_read_strictly() -> None:
    found = parse_references(
        references(
            {"workflow": "Bad Name!", "steps": [{"via": "studio_app"}]},
            {"workflow": "ok", "status": "unknown", "steps": [{"via": "studio_app"}]},
            {"workflow": "no-steps", "steps": [{"via": "elsewhere"}]},
            {
                "workflow": "kept",
                "title": "Titel\nzwei\x00",
                "steps": [{"via": "operation", "app": "${run}"}, {"via": "studio_app"}],
            },
        )
    )
    assert found is not None
    refs, truncated = found
    assert [(r.workflow, r.title, r.steps) for r in refs] == [
        ("kept", "Titel zwei", (("operation", None), ("studio_app", None)))
    ]
    assert truncated is False
    assert parse_references({"workflows": [{}] * 201}) is None


def test_a_step_that_names_the_app_by_its_id_counts_in_any_case() -> None:
    ref = FlowReference("w", "W", "active", True, (("operation", APP.upper()),))
    (use,) = app_uses([ref], app_id=APP, slug=SLUG, assigns=False)
    assert use.assigns == "fixed"
    # A step whose app comes from the run counts only for an app with entries to assign.
    run = FlowReference("r", "R", "active", True, (("operation", None),))
    assert app_uses([run], app_id=APP, slug=SLUG, assigns=False) == ()


# ------------------------------------------------------------------ requests


def my_requests(*items: dict[str, Any]) -> dict[str, Any]:
    base = {
        "id": 7,
        "title": "Reisekosten",
        "description": "Was der Ablauf bekommt: Beleg",
        "app_ref": APP,
        "origin": "Studio / Einkauf",
        "state": "open",
        "reason": None,
        "workflow": None,
        "created_at": "2027-01-01T09:00:00+00:00",
        "decided_at": None,
    }
    return {"requests": [base | i for i in items], "open_max": 20}


async def test_the_person_reads_their_requests_with_state_and_reason(console: Harness) -> None:
    answer = my_requests(
        {
            "id": 9,
            "state": "declined",
            "reason": "Gibt es schon\x00",
            "decided_at": "2027-01-01T10:00:00Z",
        },
        {"id": 8, "state": "done", "workflow": {"name": "travel", "title": "Reise"}},
        {"id": 7, "state": "done", "workflow": None},
        {"id": "x", "state": "open"},
        {"id": 5, "state": "lost"},
    )
    with respx.mock() as router:
        routes = _flow(router, {f"{FLOW}/api/v1/me/workflow-requests": answer})
        response = await console.client.get(REQUESTS)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["state"], body["open_max"], body["console"]) == (
        "ready",
        20,
        "https://flow.corp.example",
    )
    declined, linked, unseen = body["items"]
    assert declined == {
        "id": "9",
        "title": "Reisekosten",
        "description": "Was der Ablauf bekommt: Beleg",
        "app_id": APP,
        "state": "declined",
        "reason": "Gibt es schon",
        "workflow": None,
        "created_at": "2027-01-01T09:00:00+00:00",
        "decided_at": "2027-01-01T10:00:00Z",
    }
    assert linked["workflow"] == {"name": "travel", "title": "Reise"}
    # Done, but with a workflow the person may not see.
    assert (unseen["state"], unseen["workflow"]) == ("done", None)
    # The origin and who decided stay in Flow.
    assert "origin" not in declined
    assert routes[f"{FLOW}/api/v1/me/workflow-requests"].calls.last.request.url.query == b""


@pytest.mark.parametrize(
    ("answer", "state"),
    [
        (problem(404, "FLOW-RELAY-NOT-FORWARDED"), "unsupported"),
        (httpx.Response(502), "unavailable"),
        (httpx.Response(200, json={"requests": {}}), "unavailable"),
    ],
)
async def test_without_the_route_the_list_has_a_state(
    console: Harness, answer: httpx.Response, state: str
) -> None:
    with respx.mock() as router:
        _flow(router, {f"{FLOW}/api/v1/me/workflow-requests": answer})
        response = await console.client.get(REQUESTS)
    assert (response.status_code, response.json()["state"]) == (200, state)


def _submit(router: respx.MockRouter, answer: httpx.Response) -> respx.Route:
    router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
    return router.post(f"{FLOW}/api/v1/workflow-requests").mock(return_value=answer)


async def test_a_request_goes_to_flow_as_the_person_once_per_attempt(console: Harness) -> None:
    body = {
        "title": "  Reisekosten   abrechnen ",
        "description": "Was der Ablauf bekommt: Beleg\nWozu: Erstattung",
        "app": {"id": APP, "slug": SLUG, "name": "Einkäufe"},
        "key": ATTEMPT,
    }
    with respx.mock() as router:
        route = _submit(router, httpx.Response(201, json={"id": 12, "state": "open"}))
        first = await _post(console, REQUESTS, body)
        again = await _post(console, REQUESTS, body)
        other = await _post(console, REQUESTS, body | {"key": OTHER_ATTEMPT})
    assert (first.status_code, first.json()) == (201, {"id": "12", "state": "open"})
    assert again.status_code == 201
    sent = [call.request for call in route.calls]
    assert json.loads(sent[0].content) == {
        "title": "Reisekosten abrechnen",
        "description": "Was der Ablauf bekommt: Beleg\nWozu: Erstattung",
        "app_ref": APP,
    }
    assert sent[0].headers["x-papaia-origin-label"] == "Studio / Einkaeufe"
    keys = [r.headers["idempotency-key"] for r in sent]
    # The same attempt repeats its key; a new one does not, and the console's value stays inside.
    assert keys[0] == keys[1] != keys[2]
    assert keys[0].startswith("studio-request-") and ATTEMPT not in keys[0]
    assert (claims_of(sent[0].headers["authorization"].removeprefix("Bearer "))["aud"]) == "flow"
    assert other.status_code == 201


async def test_a_request_without_an_app_names_studio(console: Harness) -> None:
    with respx.mock() as router:
        route = _submit(router, httpx.Response(201, json={"id": 1, "state": "open"}))
        response = await _post(console, REQUESTS, {"title": "Urlaub", "key": ATTEMPT})
    assert response.status_code == 201
    request = route.calls.last.request
    assert json.loads(request.content) == {"title": "Urlaub"}
    assert request.headers["x-papaia-origin-label"] == "Studio"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (problem(409, "FLOW-REQUEST-LIMIT"), (409, "flow_request_limit")),
        (problem(400, "FLOW-REQUEST-INVALID"), (400, "flow_request_invalid")),
        (problem(422, "FLOW-API-INVALID-REQUEST"), (400, "flow_request_invalid")),
        (problem(404, "FLOW-RELAY-NOT-FORWARDED"), (404, "flow_requests_unsupported")),
        (problem(405, "FLOW-RELAY-NOT-FORWARDED"), (404, "flow_requests_unsupported")),
        (httpx.Response(201, json={"id": "x"}), (503, None)),
        (httpx.Response(500), (503, None)),
    ],
)
async def test_a_refused_request_carries_studios_reason(
    console: Harness, answer: httpx.Response, expected: tuple[int, str | None]
) -> None:
    with respx.mock() as router:
        _submit(router, answer)
        response = await _post(console, REQUESTS, {"title": "Urlaub", "key": ATTEMPT})
    status, reason = expected
    assert response.status_code == status, response.text
    assert FLOW_TEXT not in response.text
    if reason is not None:
        assert response.json()["error"]["reason_codes"][0] == reason


@pytest.mark.parametrize(
    "body",
    [
        {"title": "", "key": ATTEMPT},
        {"title": "   ", "key": ATTEMPT},
        {"title": "x" * 201, "key": ATTEMPT},
        {"title": "Urlaub", "description": "x" * 4001, "key": ATTEMPT},
        {"title": "Urlaub"},
        {"title": "Urlaub", "key": "nope"},
        {"title": "Urlaub", "key": ATTEMPT, "app": {"id": APP}},
        {"title": "Urlaub", "key": ATTEMPT, "origin": "Data"},
    ],
    ids=["empty", "blank", "long", "description", "no-key", "key", "app", "unknown"],
)
async def test_a_request_is_read_strictly(console: Harness, body: Any) -> None:
    with respx.mock(assert_all_called=False) as router:
        calls = router.route()
        response = await _post(console, REQUESTS, body)
    assert response.status_code == 400, response.text
    assert not calls.called


async def test_a_request_without_flow_is_refused_without_a_call(
    control_plane: RequestsControlPlane,
) -> None:
    h = await _harness(control_plane)
    with respx.mock(assert_all_called=False) as router:
        calls = router.route()
        response = await _post(h, REQUESTS, {"title": "Urlaub", "key": ATTEMPT})
    assert response.status_code == 503
    assert not calls.called


def test_requests_are_read_strictly() -> None:
    assert parse_requests({"requests": "x"}) is None
    assert parse_requests({"requests": [{}] * 201}) is None
    found = parse_requests(
        {"requests": [{"id": 1, "title": "a", "state": "open"}], "open_max": True}
    )
    assert found is not None
    (item,), open_max = found
    assert (item.request_id, item.description, item.created_at, open_max) == ("1", "", None, 0)
