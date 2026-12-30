"""Flow processes and enabling requests for the console (ADR-0092)."""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import jwt
import pytest
import respx
from gateway_testkit import (
    PUBLIC_URL,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    release_doc,
)
from issuer_double import IssuerDouble, claims_of
from test_flow_seam import FLOW, FLOW_TEXT, TOKEN_ENDPOINT, platform_flow, problem

from papaia_studio_core.screens import validate_screens
from papaia_studio_gateway.flow_steps import parse_processes
from papaia_studio_gateway.sessions import KioskInfo
from papaia_studio_gateway.web import CSRF_HEADER

PROCESSES = "/gw/v1/flow/processes"
REQUESTS = "/gw/v1/flow/enable-requests"
REQUEST_ID = "6f1c2b9e-1111-4c4c-8888-0123456789ab"
#: The one query Flow's relay forwards for Studio.
LISTING = f"{FLOW}/api/v1/workflows?startable=true&channel=studio"

SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["item", "due", "missing", "lines"],
    "additionalProperties": False,
    "properties": {
        "item": {"type": "string", "maxLength": 40, "title": "Gegenstand"},
        "reason": {"type": "string", "maxLength": 2000},
        "due": {"type": "string", "format": "date"},
        "kind": {"type": "string", "enum": ["Kauf", "Miete"]},
        "count": {"type": "integer", "minimum": 1},
        "price": {"type": "number"},
        "urgent": {"type": "boolean"},
        "lines": {"type": "array", "items": {"type": "string"}},
        "level": {"enum": [1, 2]},
        "password": {"type": "string", "writeOnly": True},
    },
}


def listing(*workflows: dict[str, Any]) -> dict[str, Any]:
    """Flow's answer for ``startable=true&channel=studio`` (its real members)."""
    return {
        "channel": "studio",
        "workflows": [
            {
                "title": None,
                "description": None,
                "input_schema": {"type": "object"},
                "digest": "sha256:" + "a" * 64,
                "version": 3,
                **w,
            }
            for w in workflows
        ],
    }


class RequestsControlPlane(FakeControlPlane):
    """The control plane's routes for enabling requests."""

    def __init__(self) -> None:
        super().__init__()
        self.filed: list[tuple[str, dict[str, Any]]] = []
        self.declined: list[str] = []
        self.reasons: list[Any] = []
        #: ``None``: a control plane of an older version, which names no answers.
        self.answers: list[dict[str, Any]] | None = None
        self.status = 202
        self.deciders = {"u-alice"}

    def handler(  # noqa: PLR0911 - one answer per route
        self, request: httpx.Request
    ) -> httpx.Response:
        path = request.url.path
        if not path.startswith("/internal/v1/flow-enable-requests"):
            return super().handler(request)
        assertion = request.headers["x-papaia-studio-principal"]
        sub = jwt.decode(assertion, options={"verify_signature": False})["sub"]
        if path.endswith("/open"):
            answer: dict[str, Any] = {"workflows": [b["workflow"] for _, b in self.filed]}
            if self.answers is not None:
                answer["declined"] = self.answers
            return httpx.Response(200, json=answer)
        if path.endswith("/decline"):
            if sub not in self.deciders:
                return httpx.Response(403, json={"code": "role_required"})
            self.declined.append(path.split("/")[4])
            self.reasons.append(json.loads(request.content or b"null"))
            return httpx.Response(204 if path.split("/")[4] == REQUEST_ID else 404)
        if request.method == "POST":
            if self.status == 202:
                self.filed.append((sub, json.loads(request.content)))
            return httpx.Response(self.status, json={"state": "requested"})
        if sub not in self.deciders:
            return httpx.Response(403, json={"code": "role_required"})
        item = {
            "id": REQUEST_ID,
            "workflow": "purchase",
            "title": "Einkauf",
            "requested_by": "Ben Beispiel",
            "created_at": "2026-12-24T09:00:00Z",
        }
        return httpx.Response(200, json={"items": [item]})


@pytest.fixture
def control_plane() -> RequestsControlPlane:
    cp = RequestsControlPlane()
    cp.add_release(release_doc())
    start = {"channel": "flow", "workflow": "leave-request"}
    cp.bundle["egress_targets"] = [
        {**start, "target": "z-leave", "mode": "start"},
        {**start, "target": "leave", "mode": "start"},
        {"channel": "flow", "target": "wake", "workflow": "purchase", "mode": "signal"},
    ]
    return cp


async def _harness(control_plane: FakeControlPlane, **options: Any) -> Harness:
    h = build_harness(control_plane, **options)
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    await h.gateway.state.poll_once()
    await h.login()
    return h


@pytest.fixture
async def console(control_plane: RequestsControlPlane) -> AsyncIterator[Harness]:
    h = await _harness(control_plane, flow=platform_flow())
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


class Links:
    """What the routes read of ``SuiteLinks``."""

    def __init__(self, state: str) -> None:
        self.state = state

    def flow_state(self) -> str:
        return self.state

    def delegation_page(self) -> str | None:
        return "https://flow.example.com/delegation" if self.state == "ready" else None

    def flow(self) -> None:
        return None


def _flow(router: respx.MockRouter, answer: Any) -> respx.Route:
    router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
    route = router.get(LISTING)
    if isinstance(answer, Exception):
        route.mock(side_effect=answer)
    else:
        route.mock(
            return_value=answer
            if isinstance(answer, httpx.Response)
            else httpx.Response(200, json=answer)
        )
    return route


async def _post(h: Harness, path: str, body: Any = None, **headers: str) -> httpx.Response:
    return await h.client.post(
        path, json=body, headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL, **headers}
    )


# ------------------------------------------------------------------ processes


async def test_the_person_sees_their_own_processes_with_fields_and_target(
    console: Harness, control_plane: RequestsControlPlane
) -> None:
    control_plane.filed.append(("u-ben", {"workflow": "purchase"}))
    with respx.mock() as router:
        route = _flow(
            router,
            listing(
                {"workflow": "purchase", "title": "Einkauf", "input_schema": SCHEMA},
                {"workflow": "leave-request", "title": "Abwesenheit", "description": "Urlaub"},
            ),
        )
        response = await console.client.get(PROCESSES)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["state"] == "ready"
    # Links to a workflow or a run in Flow start at its console, https only.
    assert body["console"] == "https://flow.corp.example"
    leave, purchase = body["items"]
    assert leave == {
        "workflow": "leave-request",
        "title": {"de": "Abwesenheit", "en": "Abwesenheit"},
        "description": {"de": "Urlaub", "en": "Urlaub"},
        "target": "leave",
        "requested": False,
        "declined": None,
        "fields": [],
        "unsupported": [],
    }
    # A signal target starts nothing, so the process is not enabled yet.
    assert (purchase["target"], purchase["requested"]) == (None, True)
    assert purchase["fields"] == [
        {"name": n, "type": t, "label": label, "required": r, "options": o}
        for n, t, label, r, o in (
            ("item", "text", "Gegenstand", True, []),
            ("reason", "longtext", "reason", False, []),
            ("due", "date", "due", True, []),
            ("kind", "choice", "kind", False, ["Kauf", "Miete"]),
            ("count", "number", "count", False, []),
            ("price", "number", "price", False, []),
            ("urgent", "boolean", "urgent", False, []),
        )
    ]
    # Optional inputs that fit no field ("level", "password") do not stand in the way.
    assert purchase["unsupported"] == ["lines", "missing"]
    token = route.calls.last.request.headers["authorization"].removeprefix("Bearer ")
    assert (claims_of(token)["aud"], claims_of(token)["sub"]) == ("flow", "u-alice")
    assert route.calls.last.request.headers["x-papaia-correlation-id"]


@pytest.mark.parametrize(
    ("links", "state"), [("absent", "absent"), ("stopped", "stopped"), (None, "absent")]
)
async def test_a_missing_flow_is_a_state_without_an_error(
    control_plane: RequestsControlPlane, links: str | None, state: str
) -> None:
    h = await _harness(control_plane)
    if links is not None:
        h.gateway.links = Links(links)  # type: ignore[assignment]
    with respx.mock(assert_all_called=False) as router:
        calls = router.route()
        response = await h.client.get(PROCESSES)
    assert (response.status_code, response.json()) == (
        200,
        {"state": state, "items": [], "console": None},
    )
    assert not calls.called


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError("refused"),
        httpx.Response(503),
        problem(401, "FLOW-API-UNAUTHENTICATED"),
        problem(403, "FLOW-STUDIO-PERSON-ONLY"),
        httpx.Response(200, content=b"<html>"),
        httpx.Response(200, json={"workflows": "none"}),
    ],
    ids=["unreachable", "down", "token", "refused", "not-json", "malformed"],
)
async def test_a_failing_flow_is_unavailable_with_an_empty_list(
    console: Harness, answer: Any
) -> None:
    with respx.mock() as router:
        _flow(router, answer)
        response = await console.client.get(PROCESSES)
    assert (response.status_code, response.json()) == (
        200,
        {"state": "unavailable", "items": [], "console": None},
    )


async def test_the_list_works_without_the_requests(
    console: Harness, control_plane: RequestsControlPlane, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(**_: Any) -> set[str]:
        from papaia_studio_gateway.controlplane import ControlPlaneError  # noqa: PLC0415

        raise ControlPlaneError("down")

    monkeypatch.setattr(console.gateway.control_plane, "flow_requested", down)
    with respx.mock() as router:
        _flow(router, listing({"workflow": "purchase", "title": "Einkauf"}))
        body = (await console.client.get(PROCESSES)).json()
    assert body["state"] == "ready" and body["items"][0]["requested"] is False


def _process(properties: dict[str, Any], required: list[str]) -> Any:
    schema = {"type": "object", "properties": properties, "required": required}
    found = parse_processes(listing({"workflow": "p", "input_schema": schema}, {"workflow": "q"}))
    assert found is not None
    assert [p.workflow for p in found] == ["p", "q"]
    return found[0]


def test_an_odd_type_never_breaks_the_list() -> None:
    process = _process(
        {
            "note": {"type": ["string", "null"], "title": "Notiz"},
            "count": {"type": ["null", "integer"]},
            "kind": {"type": ["string", "null"], "enum": ["Kauf", "Miete", None]},
            "mixed": {"type": ["string", "integer"]},
            "nothing": {"type": ["null"]},
            "nested": {"type": [["string"]]},
            "object": {"type": {"a": 1}, "enum": ["x"]},
        },
        ["note", "mixed", "nothing", "nested", "object"],
    )
    assert [(f["name"], f["type"], f["options"]) for f in process.fields] == [
        ("note", "text", []),
        ("count", "number", []),
        ("kind", "choice", ["Kauf", "Miete"]),
    ]
    assert set(process.unsupported) == {"mixed", "nothing", "nested", "object"}


def test_every_offered_field_fits_a_workflow_block() -> None:
    names = ["cost-center", "ok_1", "_x", "1st", "a.b", "ä", "n" * 64, "n" * 65]
    process = _process({name: {"type": "string"} for name in names}, names)
    fields = [{k: f[k] for k in ("name", "type")} for f in process.fields]
    assert [f["name"] for f in fields] == ["ok_1", "_x", "n" * 64]
    assert "cost-center" in process.unsupported
    screens = {
        "version": 1,
        "screens": [
            {
                "id": "start",
                "title": "Antrag",
                "blocks": [{"type": "workflow", "id": "w", "target": "p", "fields": fields}],
            }
        ],
    }
    assert [i for i in validate_screens(screens) if i.severity == "error"] == []


def test_malformed_entries_are_left_out() -> None:
    found = parse_processes(
        {"workflows": [{"workflow": "../x"}, "x", {"workflow": "ok", "input_schema": []}]}
    )
    assert found is not None
    assert [(p.workflow, p.title["de"], p.fields) for p in found] == [("ok", "ok", ())]
    assert parse_processes([]) is None


# ------------------------------------------------------------------ enabling


async def test_an_author_asks_to_enable_a_process_of_their_own_list(
    console: Harness, control_plane: RequestsControlPlane
) -> None:
    with respx.mock() as router:
        _flow(router, listing({"workflow": "purchase", "title": "Einkauf"}))
        ok = await _post(console, REQUESTS, {"workflow": "purchase"})
        foreign = await _post(console, REQUESTS, {"workflow": "payroll"})
        titled = await _post(console, REQUESTS, {"workflow": "purchase", "title": "Mein Titel"})
    assert (ok.status_code, ok.json()) == (202, {"state": "requested"})
    assert foreign.status_code == 404
    assert titled.status_code == 400
    # The title is Flow's, the person is the session's.
    assert control_plane.filed == [("u-alice", {"workflow": "purchase", "title": "Einkauf"})]


@pytest.mark.parametrize(
    ("status", "expected"),
    [(403, (403, "forbidden_or_not_found")), (409, (409, "flow_process_enabled")), (500, None)],
)
async def test_refusals_of_the_control_plane(
    console: Harness,
    control_plane: RequestsControlPlane,
    status: int,
    expected: tuple[int, str] | None,
) -> None:
    control_plane.status = status
    with respx.mock() as router:
        _flow(router, listing({"workflow": "purchase"}))
        response = await _post(console, REQUESTS, {"workflow": "purchase"})
    error = response.json()["error"]
    if expected is None:
        assert response.status_code == 503
    else:
        assert (response.status_code, error["reason_codes"][0]) == expected
    if status == 403:
        assert error["module_code"] == "STUDIO-BUILD-001"


async def test_the_person_reads_the_answer_to_their_request(
    console: Harness, control_plane: RequestsControlPlane
) -> None:
    answer = {"closed_at": "2026-12-23T09:00:00Z", "reason": "Not for apps.", "expired": False}
    control_plane.answers = [
        {"workflow": name, **answer} for name in ("purchase", "leave-request", "travel")
    ]
    control_plane.filed = [("u-ben", {"workflow": "travel"})]
    names = ("purchase", "leave-request", "travel", "other")
    with respx.mock() as router:
        _flow(router, listing(*({"workflow": name} for name in names)))
        items = (await console.client.get(PROCESSES)).json()["items"]
    shown = {i["workflow"]: i["declined"] for i in items}
    assert shown == {
        "purchase": {
            "at": "2026-12-23T09:00:00+00:00",
            "reason": "Not for apps.",
            "expired": False,
        },
        # Enabled since, asked again since, never asked: nothing to say.
        "leave-request": None,
        "travel": None,
        "other": None,
    }


async def test_a_request_needs_a_reachable_flow(console: Harness) -> None:
    with respx.mock() as router:
        _flow(router, problem(503, "FLOW-RELAY-UNAVAILABLE"))
        response = await _post(console, REQUESTS, {"workflow": "purchase"})
    assert response.status_code == 503
    assert FLOW_TEXT not in response.text


async def test_administrators_see_and_decline_requests(
    console: Harness, control_plane: RequestsControlPlane
) -> None:
    listed = await console.client.get(REQUESTS)
    assert listed.json() == {
        "items": [
            {
                "id": REQUEST_ID,
                "workflow": "purchase",
                "title": "Einkauf",
                "requested_by": "Ben Beispiel",
                "created_at": "2026-12-24T09:00:00Z",
            }
        ]
    }
    declined = await _post(console, f"{REQUESTS}/{REQUEST_ID}/decline")
    assert (declined.status_code, declined.content) == (204, b"")
    reason = {"reason": "Bitte die App „Urlaub“ nutzen. " + "ü" * 460}
    assert (await _post(console, f"{REQUESTS}/{REQUEST_ID}/decline", reason)).status_code == 204
    assert control_plane.reasons == [None, reason]
    long = {"reason": "x" * 501}
    assert (await _post(console, f"{REQUESTS}/{REQUEST_ID}/decline", long)).status_code == 400
    unknown = await _post(console, f"{REQUESTS}/{uuid.uuid4()}/decline", {})
    assert unknown.status_code == 404
    assert (await _post(console, f"{REQUESTS}/x/decline")).status_code == 400
    assert (await _post(console, f"{REQUESTS}/{REQUEST_ID}/decline", {"a": 1})).status_code == 400
    await console.login(default_identity(sub="u-ben", display_name="Ben"))
    assert (await console.client.get(REQUESTS)).status_code == 403
    assert (await _post(console, f"{REQUESTS}/{REQUEST_ID}/decline")).status_code == 403


# ------------------------------------------------------------------ who may call


async def test_the_shell_learns_where_the_delegation_is_granted(console: Harness) -> None:
    path = "/gw/v1/flow/delegation"
    assert (await console.client.get(path)).json() == {"url": None}
    console.gateway.links = Links("ready")  # type: ignore[assignment]
    answer = await console.client.get(path)
    assert answer.json() == {"url": "https://flow.example.com/delegation"}
    assert answer.headers["cache-control"] == "no-store"
    assert (await console.client.get(path, params={"next": "x"})).status_code == 400
    cross = await console.client.get(path, headers={"Origin": "https://evil.example"})
    assert cross.status_code == 403
    console.client.cookies.clear()
    assert (await console.client.get(path)).status_code == 401


async def test_the_routes_need_the_consoles_session_and_csrf(console: Harness) -> None:
    for path in (PROCESSES, REQUESTS):
        cross = await console.client.get(path, headers={"Origin": "https://evil.example"})
        assert cross.status_code == 403
        assert (await console.client.get(path, params={"sub": "u-ben"})).status_code == 400
    for path in (REQUESTS, f"{REQUESTS}/{REQUEST_ID}/decline"):
        response = await console.client.post(path, json={}, headers={"Origin": PUBLIC_URL})
        assert response.status_code == 403, path
    big = await _post(console, REQUESTS, {"workflow": "a" * 2000})
    assert big.status_code == 400
    console.client.cookies.clear()
    assert (await console.client.get(PROCESSES)).status_code == 401
    assert (await console.client.post(REQUESTS, json={})).status_code == 401


async def test_a_shared_terminal_is_refused(console: Harness) -> None:
    session = await console.login()
    device = KioskInfo(REQUEST_ID, "T", 60, 30, False, frozenset())
    await console.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    for response in (
        await console.client.get(PROCESSES),
        await console.client.get(REQUESTS),
        await _post(console, REQUESTS, {"workflow": "purchase"}),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden_or_not_found"
