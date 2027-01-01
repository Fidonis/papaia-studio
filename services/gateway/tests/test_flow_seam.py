"""The seam to papaia Flow with Flow's real shapes (ADR-0092).

The doubles below answer like Flow's API behind its module relay: a step hands
out its whole configuration, a decision stands in ``output.decision``, a
refusal is a problem document with a stable code, and the relay drops the
header that marks a replay.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
import respx
from gateway_testkit import (
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    FakeControlPlane,
    Harness,
    all_scopes,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble
from papaia_kit.correlation import CORRELATION_HEADER

from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.flow_steps import (
    FLOW_REASONS,
    FlowTasksConfig,
    TaskRef,
    parse_run,
    read_refusal,
    step_input,
)
from papaia_studio_gateway.messages import GATEWAY_MESSAGES
from papaia_studio_gateway.sessions import KioskInfo
from papaia_studio_gateway.web import CSRF_HEADER

FLOW = "http://papaia-flow-api:8080"
OWN_FLOW = "http://flow-api.internal:8080"
TOKEN_ENDPOINT = "https://idp.example.com/token"
APP_UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
FOREIGN_UUID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
#: A text of Flow that must never travel further than the gateway's memory.
FLOW_TEXT = "Klaus Canary darf das nicht"
CORRELATION = "4f6c2a7e-1b3d-4e5f-8a9b-0c1d2e3f4a5b"


def platform_flow() -> FlowTasksConfig:
    return FlowTasksConfig(
        api_url=FLOW,
        console_url="https://flow.corp.example",
        exchange=TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
                "audience": "flow",
            }
        ),
    )


class FlowControlPlane(FakeControlPlane):
    """The control plane with its routes for runs and enabling requests (ADR-0092)."""

    def __init__(self) -> None:
        super().__init__()
        self.runs: list[dict[str, Any]] = []
        self.runs_status = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/internal/v1/flow-runs":
            return super().handler(request)
        if self.runs_status:
            return httpx.Response(self.runs_status)
        assertion = request.headers["x-papaia-studio-principal"]
        sub = jwt.decode(assertion, options={"verify_signature": False})["sub"]
        assert request.url.params["tenant"] == "default"
        if request.method == "POST":
            body = json.loads(request.content)
            assert set(body) == {"app_id", "target", "run_id"}
            started = datetime.now(UTC) + timedelta(seconds=len(self.runs))
            self.runs.insert(0, {**body, "sub": sub, "started_at": started.isoformat()})
            return httpx.Response(204)
        params = request.url.params
        return httpx.Response(
            200,
            json={
                "items": [
                    {"run_id": r["run_id"], "started_at": r["started_at"]}
                    for r in self.runs
                    if (r["sub"], r["app_id"], r["target"])
                    == (sub, params["app_id"], params["target"])
                ]
            },
        )


@pytest.fixture
def control_plane() -> FlowControlPlane:
    cp = FlowControlPlane()
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "egress", "channel": "flow", "targets": ["leave", "own", "wake", "half", "desk"]}
    )
    doc = release_doc(manifest=manifest)
    doc |= {"approved_scopes": all_scopes(manifest), "app_id": APP_UUID, "number": 3}
    cp.add_release(doc)
    cp.bundle["connectors"].append(
        {
            "id": "flow",
            "url": f"{OWN_FLOW}/mcp",
            "auth_mode": "token_exchange",
            "token_exchange": platform_flow().exchange.model_dump(mode="json"),
            "tools": [],
        }
    )
    start = {"channel": "flow", "workflow": "purchase", "mode": "start", "max_class": "personal"}
    cp.bundle["egress_targets"] = [
        {**start, "target": "leave"},
        {**start, "target": "own", "url": OWN_FLOW, "connector": "flow"},
        {**start, "target": "wake", "mode": "signal", "signal": "go"},
        {**start, "target": "half", "url": OWN_FLOW},
        {**start, "target": "desk", "max_class": "internal"},
    ]
    return cp


async def _open(h: Harness) -> Harness:
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    await h.gateway.state.poll_once()
    await h.login()
    return h


async def _close(h: Harness) -> None:
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


@pytest.fixture
async def flow(control_plane: FlowControlPlane) -> AsyncIterator[Harness]:
    """Sending is off (the default); the platform offers Flow."""
    h = build_harness(control_plane, flow=platform_flow())
    h.gateway.rpc._egress._flow_enabled = lambda: True  # noqa: SLF001 - as the wiring passes it
    yield await _open(h)
    await _close(h)


def _start(target: str = "leave", payload: Any = None) -> dict[str, Any]:
    return {"channel": "flow", "target": target, "payload": payload or {"item": "Laptop"}}


async def _call(
    h: Harness, method: str, params: dict[str, Any], *, call: str = "r1", frame: str | None = None
) -> dict[str, Any]:
    body = {
        "v": 1,
        "id": call,
        "app_id": APP_UUID,
        "app_slug": SLUG,
        "version": RELEASE_ID,
        "method": method,
        "params": params,
    } | ({} if frame is None else {"frame": frame})
    response = await h.client.post(
        "/gw/v1/rpc",
        json=body,
        headers={
            CSRF_HEADER: h.csrf,
            "Origin": PUBLIC_URL,
            CORRELATION_HEADER: CORRELATION,
        },
    )
    answer: dict[str, Any] = response.json()
    return answer


def problem(status: int, code: str, **extra: Any) -> httpx.Response:
    """A refusal as Flow words it: with its texts, which must stay out."""
    return httpx.Response(
        status,
        json={
            "type": f"urn:papaia:flow:error:{code}",
            "status": status,
            "code": code,
            "title": FLOW_TEXT,
            "cause": FLOW_TEXT,
            "next": FLOW_TEXT,
            "detail": FLOW_TEXT,
            **extra,
        },
        headers={"Retry-After": "120"} if status == 429 else None,
    )


def run_answer(**changes: Any) -> dict[str, Any]:
    """Flow's ``GET /api/v1/runs/{run}`` for the person who started it."""
    answer: dict[str, Any] = {
        "run_id": 42,
        "workflow": "purchase",
        "folder": "demo",
        "state": "succeeded",
        "started_by": "u-alice",
        "steps": [
            {
                "id": "release",
                "type": "approval@1",
                "status": "succeeded",
                "output": {"decision": "rejected", "form": None, "decided_by": ["P-ben"]},
            },
            {"id": "done", "type": "end@1", "status": "succeeded", "output": None},
        ],
        "decisions": [
            {
                "step": "release",
                "person": "P-ben",
                "name": "Ben Canary",
                "deputy": None,
                "outcome": "rejected",
                "decided_at": "2026-12-20T10:00:00Z",
                "comment": FLOW_TEXT,
                "has_comment": True,
            }
        ],
    }
    answer.update(changes)
    return answer


# ------------------------------------------------------------ 1. app reference


def test_an_app_is_named_by_id_first_and_by_slug_otherwise() -> None:
    assert TaskRef.parse(APP_UUID) == TaskRef(None, None, APP_UUID)
    assert TaskRef.parse(f"{APP_UUID.upper()}:4") == TaskRef(None, 4, APP_UUID)
    assert TaskRef.parse("purchase-app:2") == TaskRef("purchase-app", 2)
    for bad in (f"{APP_UUID}:", f"{APP_UUID}:x", f"{APP_UUID}0:1:2", f"{APP_UUID}/x"):
        assert TaskRef.parse(bad) is None
    by_id = TaskRef.parse(APP_UUID)
    assert by_id is not None and by_id.names(app_id=APP_UUID, slug="other")
    # The slug of another app may look like this app's id; it does not count.
    assert not by_id.names(app_id=FOREIGN_UUID, slug=APP_UUID)


def task_answer(**changes: Any) -> dict[str, Any]:
    """Flow's ``GET /api/v1/tasks/{task}``: ``parameters`` is the step's configuration."""
    answer: dict[str, Any] = {
        "task": 7,
        "run_id": 42,
        "workflow": "purchase",
        "folder": "demo",
        "state": "open",
        "title": "Einkauf freigeben",
        "outcomes": ["approved", "rejected"],
        "quorum": 1,
        "due_at": None,
        "escalated": False,
        "reminded_at": None,
        "deployment_digest": "sha256:" + "a" * 64,
        "workflow_title": "Einkauf",
        "parameters": {
            "assignees": {"persons": ["P-ben", "P-anna"]},
            "outcomes": ["approved", "rejected"],
            "quorum": 1,
            "due": "3bd",
            "escalation": [{"after": "1d", "add": {"persons": ["P-doris"]}}],
            "studio_app": {"app_ref": APP_UUID},
            "form": {"schema": {"type": "object"}, "initial": {"item": "Laptop", "price": 1200}},
        },
        "parameter_hash": "sha256:" + "b" * 64,
        "kind": "approval",
        "form": None,
        "app_ref": APP_UUID,
    }
    answer.update(changes)
    return answer


async def _frame(h: Harness) -> dict[str, Any]:
    response = await h.client.post(
        "/gw/v1/frames",
        json={"app_slug": SLUG, "version": RELEASE_ID, "task_id": "7"},
        headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL},
    )
    answer: dict[str, Any] = response.json()
    return answer


@pytest.mark.parametrize(
    ("app_ref", "reason"),
    [
        (APP_UUID, None),
        (f"{APP_UUID}:3", None),
        (SLUG, None),
        (f"{SLUG}:3", None),
        (f"{APP_UUID}:4", "flow_task_release_too_old"),
        (FOREIGN_UUID, "flow_task_app_mismatch"),
        ("another-app", "flow_task_app_mismatch"),
    ],
)
async def test_a_task_opens_only_in_the_app_it_names(
    flow: Harness, app_ref: str, reason: str | None
) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.get(f"{FLOW}/api/v1/tasks/7").mock(
            return_value=httpx.Response(200, json=task_answer(app_ref=app_ref))
        )
        opened = (await flow.client.get("/gw/v1/tasks/7")).json()
        frame = await _frame(flow)
    named = app_ref.partition(":")[0]
    assert opened["app_ref"] == named
    assert opened["app_slug"] == (None if "-" in named and len(named) == 36 else named)
    if reason is None:
        assert "frame" in frame
    else:
        assert frame["error"]["reason_codes"] == [reason]


# ------------------------------------------------------------ 2. decision of a run


def _step(output: Any, kind: str | None = "approval@1") -> dict[str, Any]:
    return {"id": "s", "output": output} | ({} if kind is None else {"type": kind})


@pytest.mark.parametrize(
    ("changes", "status", "decision"),
    [
        ({}, "rejected", "rejected"),
        # Many workflows end a rejected request with a failed end step.
        ({"state": "failed"}, "rejected", "rejected"),
        ({"steps": [_step({"decision": "approved"})]}, "approved", "approved"),
        ({"steps": [_step({"decision": "deferred"})]}, "completed", "deferred"),
        # An older Flow without step types wrote the outcome.
        ({"steps": [_step({"outcome": "approve"}, None)]}, "approved", "approve"),
        # No payload for this viewer: the list of decisions names the outcome.
        ({"steps": [_step("sha256:0")]}, "rejected", "rejected"),
        # A later step with a field of the same name decides nothing.
        (
            {"steps": [_step({"decision": "approved"}), _step({"decision": "no"}, "transform@1")]},
            "approved",
            "approved",
        ),
        # The next approval is pending: the first one says nothing yet.
        ({"state": "waiting"}, "waiting", None),
        ({"state": "cancelled", "steps": [], "decisions": []}, "ended", None),
        ({"steps": [_step({"decision": "x" * 65})], "decisions": []}, "completed", None),
        ({"steps": [_step({"decision": "Ben sagt nein"})], "decisions": []}, "completed", None),
    ],
)
def test_the_state_of_a_run_follows_the_last_decision(
    changes: dict[str, Any], status: str, decision: str | None
) -> None:
    run = parse_run(run_answer(**changes))
    assert run is not None
    assert (run.status, run.decision) == (status, decision)
    shown = json.dumps(run.to_dict())
    assert "Ben" not in shown and FLOW_TEXT not in shown and "P-ben" not in shown


@pytest.mark.parametrize(
    ("changes", "notes"),
    [
        # Only a payload Flow showed in full gives the notes (ADR-0113).
        (
            {"payload_view": "full", "notes": {"result": "Abgeschlossen."}},
            {"result": "Abgeschlossen."},
        ),
        ({"payload_view": "redacted", "notes": {"result": "sha256:0"}}, None),
        ({"payload_view": "withheld", "notes": None}, None),
        ({"notes": {"result": "Abgeschlossen."}}, None),  # an older Flow says nothing
        # Plain text, bounded, names as Flow allows them.
        (
            {
                "payload_view": "full",
                "notes": {"a": "x" * 1200, "B": "no", "c": 3, "d": "\u202ehi\x00\n", "e": " "},
            },
            {"a": "x" * 1000, "d": "hi"},
        ),
        (
            {"payload_view": "full", "notes": {f"n{i}": "t" for i in range(12)}},
            {f"n{i}": "t" for i in range(10)},
        ),
    ],
)
def test_the_notes_of_a_run_come_only_in_full(
    changes: dict[str, Any], notes: dict[str, str] | None
) -> None:
    run = parse_run(run_answer(**changes))
    assert run is not None
    assert run.to_dict().get("notes") == notes


@pytest.mark.parametrize(
    ("changes", "step"),
    [
        # Flow 0.5 names the step a waiting run waits at (Flow ADR 0236).
        (
            {
                "state": "waiting",
                "waiting_step": {"id": "route[0]/fill", "title": "Prüfen", "kind": "form"},
            },
            {"title": "Prüfen", "kind": "form"},
        ),
        # One line, no control characters, at most 120 characters; a later kind is "other".
        (
            {
                "state": "waiting",
                "waiting_step": {"title": "a\n\u202eb\x00 " + "c" * 200, "kind": "x"},
            },
            {"title": ("a b " + "c" * 200)[:120], "kind": "other"},
        ),
        # An older Flow, a run that does not wait and an answer that does not fit: no step.
        ({"state": "waiting"}, None),
        ({"state": "waiting", "waiting_step": None}, None),
        ({"state": "waiting", "waiting_step": {"title": " ", "kind": "signal"}}, None),
        # A title written as a template arrives unrendered: no step, the app's own words.
        (
            {
                "state": "waiting",
                "waiting_step": {"title": "Erledigt: ${trigger.data.customer}", "kind": "approval"},
            },
            None,
        ),
        ({"state": "waiting", "waiting_step": ["Prüfen"]}, None),
        ({"state": "succeeded", "waiting_step": {"title": "Prüfen", "kind": "approval"}}, None),
    ],
)
def test_a_waiting_run_names_its_step(changes: dict[str, Any], step: dict[str, str] | None) -> None:
    run = parse_run(run_answer(**changes))
    assert run is not None
    assert run.to_dict().get("waiting_step") == step
    assert "id" not in (run.to_dict().get("waiting_step") or {})


def test_notes_carry_the_class_of_the_target() -> None:
    from papaia_studio_core.classes import DataClass  # noqa: PLC0415
    from papaia_studio_gateway.controlplane import EgressTargetConfig  # noqa: PLC0415
    from papaia_studio_gateway.rpc import _run_label  # noqa: PLC0415

    def target(max_class: str | None) -> EgressTargetConfig:
        return EgressTargetConfig(
            channel="flow", target="leave", workflow="purchase", mode="start", max_class=max_class
        )

    # State and decision stay at the class of a Flow step; notes are content.
    assert _run_label(target("confidential")).data_class is DataClass.PERSONAL
    assert _run_label(target("confidential"), noted=True).data_class is DataClass.CONFIDENTIAL
    # Without a ceiling, the most any target of the installation may receive.
    preset = DataClass.CONFIDENTIAL
    assert _run_label(target(None), noted=True, preset=preset).data_class is preset


async def test_the_starter_reads_the_notes_of_their_run(flow: Harness) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.get(f"{FLOW}/api/v1/runs/42").mock(
            return_value=httpx.Response(
                200, json=run_answer(payload_view="full", notes={"result": "Abgeschlossen."})
            )
        )
        answer = await _call(flow, "flow.run", {"target": "leave", "run_id": "42"})
    assert answer["result"]["notes"] == {"result": "Abgeschlossen."}


async def test_the_starter_reads_the_step_their_run_waits_at(flow: Harness) -> None:
    step = {"id": "route[0]/check", "title": "Prüfung durch den Einkauf", "kind": "approval"}
    with respx.mock(assert_all_called=False) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.get(f"{FLOW}/api/v1/runs/42").mock(
            return_value=httpx.Response(200, json=run_answer(state="waiting", waiting_step=step))
        )
        answer = await _call(flow, "flow.run", {"target": "leave", "run_id": "42"})
    assert answer["result"] == {
        "run_id": "42",
        "state": "waiting",
        "status": "waiting",
        "waiting_step": {"title": "Prüfung durch den Einkauf", "kind": "approval"},
    }


async def test_a_run_is_compared_by_person_id_and_by_subject(flow: Harness) -> None:
    async def read(started_by: str) -> dict[str, Any]:
        # The exchanged token of this session is reused by the second read.
        with respx.mock(assert_all_called=False) as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
            router.get(f"{FLOW}/api/v1/runs/42").mock(
                return_value=httpx.Response(200, json=run_answer(started_by=started_by))
            )
            return await _call(flow, "flow.run", {"target": "leave", "run_id": "42"})

    assert (await read("u-alice"))["result"] == {
        "run_id": "42",
        "state": "succeeded",
        "status": "rejected",
        "decision": "rejected",
    }
    await flow.login(default_identity(person_id="P-4711"))
    assert (await read("P-4711"))["ok"] is True
    assert (await read("P-0815"))["error"]["reason_codes"] == ["flow_run_not_found"]


# ------------------------------------------------------------ 3. votes


def _task_mocks(router: respx.MockRouter, **changes: Any) -> respx.Route:
    router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
    router.get(f"{FLOW}/api/v1/tasks/7").mock(
        return_value=httpx.Response(200, json=task_answer(**changes))
    )
    return router.post(f"{FLOW}/api/v1/tasks/7/decision")


async def test_a_vote_that_others_must_follow_is_not_a_completed_step(flow: Harness) -> None:
    with respx.mock() as router:
        decide = _task_mocks(router, quorum=2)
        vote = {"task": 7, "outcome": "approved", "votes": 1, "quorum": 2, "decided": False}
        decide.mock(
            side_effect=[
                httpx.Response(200, json=vote | {"selbstfreigabe": False}),
                problem(409, "FLOW-APPROVAL-ALREADY-DECIDED"),
            ]
        )
        frame = (await _frame(flow))["frame"]
        first = await _call(flow, "task.complete", {"decision": "approved"}, frame=frame)
        again = await _call(flow, "task.complete", {"decision": "approved"}, call="r2", frame=frame)
    assert first == {
        "ok": True,
        "result": {
            "completed": False,
            "task_id": "7",
            "counted": True,
            "votes": 1,
            "quorum": 2,
        },
    }
    # The task is still open: the second vote is neither new nor "done".
    assert again["error"]["code"] == "conflict"
    assert again["error"]["reason_codes"] == ["flow_task_voted"]
    # A new attempt has a new key: Flow would answer the old one with a copy of
    # its first answer, and the relay drops the header that says so.
    keys = [c.request.headers["idempotency-key"] for c in decide.calls]
    assert keys[0] != keys[1] and all(k.startswith("studio-task-7-") for k in keys)


async def test_the_last_vote_completes_the_step(flow: Harness) -> None:
    with respx.mock() as router:
        decide = _task_mocks(router, quorum=2)
        decide.mock(
            return_value=httpx.Response(200, json={"votes": 2, "quorum": 2, "decided": True})
        )
        frame = (await _frame(flow))["frame"]
        body = await _call(flow, "task.complete", {"decision": "approved"}, frame=frame)
    assert body == {"ok": True, "result": {"completed": True, "task_id": "7"}}


# ------------------------------------------------------------ 4. input of a step


async def test_an_app_gets_the_business_values_of_a_step_only(flow: Harness) -> None:
    with respx.mock(assert_all_called=False) as router:
        _task_mocks(router)
        frame = (await _frame(flow))["frame"]
        body = await _call(flow, "task.context", {}, frame=frame)
    assert body["result"]["input"] == {"item": "Laptop", "price": 1200}
    assert "P-doris" not in json.dumps(body) and "3bd" not in json.dumps(body)


def test_step_input_keeps_keys_that_are_no_settings() -> None:
    assert step_input({"days": 3, "from": "2026-12-20"}) == {"days": 3, "from": "2026-12-20"}
    review = {"reason": "validation", "problems": ["x"], "value": {"a": 1}}
    assert step_input({**review, "assignees": {}, "outcomes": ["approve"]}) == review
    assert step_input(None) is None


# ------------------------------------------------------------ 5. codes to reasons


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [
        (409, "FLOW-DELEGATION-REQUIRED", ("downstream_denied", "flow_delegation_required")),
        (409, "FLOW-RUN-NO-START-TRIGGER", ("downstream_denied", "flow_not_startable")),
        (409, "FLOW-API-NOT-ACTIVE", ("downstream_denied", "flow_not_startable")),
        (429, "FLOW-QUOTA-RUNS-EXCEEDED", ("quota_exceeded", "flow_quota")),
        (429, "FLOW-QUOTA-CONCURRENT-EXCEEDED", ("quota_exceeded", "flow_quota")),
        (422, "FLOW-RUN-INPUT-INVALID", ("invalid_params", "flow_input_invalid")),
        (401, "FLOW-API-UNAUTHENTICATED", ("downstream_denied", "flow_sign_in_again")),
        (401, "FLOW-RELAY-UNAUTHENTICATED", ("downstream_denied", "flow_sign_in_again")),
        # Unknown codes keep the mapping of their status.
        (403, "FLOW-ACCESS-SOMETHING-NEW", ("downstream_denied", "downstream_denied")),
        (409, "FLOW-SOMETHING-NEW", ("unavailable", "unavailable")),
        (422, "FLOW-SOMETHING-NEW", ("invalid_params", "flow_input_invalid")),
    ],
)
async def test_a_refused_start_has_studios_own_reason(
    flow: Harness,
    caplog: pytest.LogCaptureFixture,
    status: int,
    code: str,
    expected: tuple[str, str],
) -> None:
    caplog.set_level(logging.DEBUG)
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(f"{FLOW}/api/v1/runs").mock(return_value=problem(status, code))
        body = await _call(flow, "egress.send", _start())
    error = body["error"]
    assert (error["code"], error["reason_codes"][0]) == expected
    assert error.get("retry_after") == (
        120 if status == 429 else 30 if expected[0] == "unavailable" else None
    )
    records = json.dumps([str(r) for r in flow.decisions()]) + json.dumps(flow.sink.access())
    for place in (json.dumps(body), caplog.text, records):
        assert "Canary" not in place


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [
        (403, "FLOW-APPROVAL-SELF", ("user_forbidden", "flow_task_self_approval")),
        (409, "FLOW-APPROVAL-STALE", ("conflict", "flow_task_changed")),
        (422, "FLOW-FORM-INVALID", ("invalid_params", "flow_input_invalid")),
        (403, "FLOW-APPROVAL-NOT-ASSIGNED", ("user_forbidden", "flow_task_not_assigned")),
        (409, "FLOW-APPROVAL-NOT-OPEN", ("conflict", "flow_task_done")),
        (409, "FLOW-APPROVAL-ALREADY-DECIDED", ("conflict", "flow_task_done")),
        (400, "FLOW-API-INVALID-REQUEST", ("invalid_params", "flow_task_invalid")),
    ],
)
async def test_a_refused_decision_has_studios_own_reason(
    flow: Harness,
    caplog: pytest.LogCaptureFixture,
    status: int,
    code: str,
    expected: tuple[str, str],
) -> None:
    caplog.set_level(logging.DEBUG)
    with respx.mock() as router:
        _task_mocks(router).mock(return_value=problem(status, code))
        frame = (await _frame(flow))["frame"]
        body = await _call(flow, "task.complete", {"decision": "approved"}, frame=frame)
    assert (body["error"]["code"], body["error"]["reason_codes"][0]) == expected
    assert "Canary" not in json.dumps(body) + caplog.text


def test_every_reason_has_a_text_in_german_and_english() -> None:
    reasons = {*FLOW_REASONS.values(), "flow_sign_in_again", "flow_task_voted"}
    texts = [GATEWAY_MESSAGES[f"gateway.{reason}"] for reason in reasons]
    assert all(text["de"] and text["en"] and text["de"] != text["en"] for text in texts)
    assert len({text["de"] for text in texts}) == len(reasons)


async def test_field_errors_name_only_what_the_app_sent(flow: Harness) -> None:
    errors = [
        {"field": "days", "rule": "range", "min": 1, "max": 30},
        {"field": "days", "rule": "date", "text": FLOW_TEXT, "min": True},
        {"field": "cost_centre_of_canary", "rule": "required"},
        {"field": "days", "rule": FLOW_TEXT},
        "days",
    ]
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(f"{FLOW}/api/v1/runs").mock(
            return_value=problem(422, "FLOW-RUN-INPUT-INVALID", errors=errors)
        )
        body = await _call(flow, "egress.send", _start(payload={"days": 99}))
    assert body["error"]["fields"] == [
        {"field": "days", "rule": "range", "min": 1, "max": 30},
        {"field": "days", "rule": "date"},
        # The person learns that something is missing, the app no foreign name.
        {"field": "", "rule": "required"},
    ]


def test_field_errors_are_bounded() -> None:
    names = [f"f{n}" for n in range(80)]
    errors = [{"field": n, "rule": "required"} for n in names]
    refusal = read_refusal(problem(422, "FLOW-FORM-INVALID", errors=errors), names=names)
    assert len(refusal.fields) == 50
    assert (
        read_refusal(problem(409, "FLOW-APPROVAL-STALE", errors=errors), names=names).fields == ()
    )


# ------------------------------------------------------------ 6. correlation


async def test_flow_gets_the_correlation_id_of_the_audit_row(flow: Harness) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        start = router.post(f"{FLOW}/api/v1/runs").mock(
            return_value=httpx.Response(201, json={"run_id": 42, "state": "running"})
        )
        state = router.get(f"{FLOW}/api/v1/runs/42").mock(
            return_value=httpx.Response(200, json=run_answer())
        )
        await _call(flow, "egress.send", _start())
        await _call(flow, "flow.run", {"target": "leave", "run_id": "42"})
    (row,) = flow.gateway.rpc.audit.events  # type: ignore[attr-defined]
    assert row["correlation_id"] == CORRELATION
    for route in (start, state):
        assert route.calls.last.request.headers[CORRELATION_HEADER] == CORRELATION


async def test_a_task_and_its_decision_carry_the_correlation_id(flow: Harness) -> None:
    with respx.mock() as router:
        decide = _task_mocks(router)
        decide.mock(return_value=httpx.Response(200, json={"decided": True}))
        frame = (await _frame(flow))["frame"]
        await _call(flow, "task.complete", {"decision": "approved"}, frame=frame)
    assert decide.calls.last.request.headers[CORRELATION_HEADER] == CORRELATION


# ------------------------------------------------------------ 7. the platform's Flow


async def test_a_target_without_address_uses_the_platforms_flow(flow: Harness) -> None:
    with respx.mock() as router:
        issuer = IssuerDouble()
        router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
        start = router.post(f"{FLOW}/api/v1/runs").mock(
            return_value=httpx.Response(201, json={"run_id": 42, "state": "running"})
        )
        body = await _call(flow, "egress.send", _start())
    assert body["result"] == {"delivered": True, "run_id": "42", "state": "running"}
    assert json.loads(start.calls.last.request.content) == {
        "workflow": "purchase",
        "input": {"item": "Laptop"},
    }
    assert issuer.forms[0]["audience"] == ["flow"]


async def test_a_target_with_its_own_address_is_unchanged(flow: Harness) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        start = router.post(f"{OWN_FLOW}/api/v1/runs").mock(
            return_value=httpx.Response(201, json={"run_id": 42, "state": "running"})
        )
        assert (await _call(flow, "egress.send", _start("own")))["ok"] is True
    assert start.called
    # An address without a connector never gets a token.
    half = await _call(flow, "egress.send", _start("half"))
    assert half["error"]["code"] == "unavailable"


@pytest.mark.parametrize("sending", [False, True])
async def test_without_flow_the_refusal_is_clear(
    control_plane: FlowControlPlane, sending: bool
) -> None:
    h = await _open(build_harness(control_plane, egress_enabled=sending))
    with respx.mock(assert_all_called=False) as router:
        calls = router.route()
        for method, params in (
            ("egress.send", _start()),
            ("flow.run", {"target": "leave", "run_id": "42"}),
        ):
            body = await _call(h, method, params)
            assert body["error"]["reason_codes"] == ["flow_not_connected"], method
            assert body["error"]["message_key"] == "gateway.flow_not_connected"
    assert not calls.called
    await _close(h)


async def test_a_webhook_stays_governed_by_the_switch(flow: Harness) -> None:
    body = await _call(
        flow, "egress.send", {"channel": "workflow", "target": "hook", "payload": {}}
    )
    assert body["error"]["code"] == "method_not_allowed"


async def test_a_reloaded_app_starts_a_new_run(flow: Harness) -> None:
    """An app numbers its calls from one in every document: the frame tells them apart."""
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        start = router.post(f"{FLOW}/api/v1/runs").mock(
            return_value=httpx.Response(201, json={"run_id": 42, "state": "running"})
        )
        for _ in range(2):
            frame = (await flow.open_frame()).json()["frame"]
            await _call(flow, "egress.send", _start(), frame=frame)
            await _call(flow, "egress.send", _start(), frame=frame)
    keys = [c.request.headers["idempotency-key"] for c in start.calls]
    assert keys[0] == keys[1] and keys[2] == keys[3] and keys[0] != keys[2]


# ------------------------------------------------------------ 9. own runs


async def _started(h: Harness, router: respx.MockRouter, run_id: int, target: str) -> None:
    base = OWN_FLOW if target == "own" else FLOW
    router.post(f"{base}/api/v1/runs").mock(
        return_value=httpx.Response(201, json={"run_id": run_id, "state": "running"})
    )
    assert (await _call(h, "egress.send", _start(target), call=f"r{run_id}"))["ok"] is True


async def test_the_person_sees_their_own_runs_of_this_target(
    flow: Harness, control_plane: FlowControlPlane
) -> None:
    states: dict[str, Callable[[], httpx.Response]] = {
        "41": lambda: httpx.Response(200, json=run_answer(run_id=41)),
        "42": lambda: httpx.Response(200, json=run_answer(state="waiting")),
        "43": lambda: httpx.Response(404),
        "44": lambda: httpx.Response(200, json=run_answer(run_id=44, started_by="u-ben")),
        "45": lambda: httpx.Response(200, json=run_answer(run_id=45, workflow="payroll")),
    }
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        for run_id in (41, 42, 43, 44, 45):
            await _started(flow, router, run_id, "leave")
        await _started(flow, router, 46, "own")
        router.get(url__regex=rf"{FLOW}/api/v1/runs/(?P<run>\d+)").mock(
            side_effect=lambda request, run: states[run]()
        )
        body = await _call(flow, "flow.runs", {"target": "leave"})
        await flow.login(default_identity(sub="u-ben", display_name="Ben"))
        other = await _call(flow, "flow.runs", {"target": "leave"})
    assert [(i["run_id"], i["status"], i["decision"]) for i in body["result"]["items"]] == [
        ("45", "unknown", None),
        ("44", "unknown", None),
        ("43", "unknown", None),
        ("42", "waiting", None),
        ("41", "rejected", "rejected"),
    ]
    assert set(body["result"]["items"][0]) == {"run_id", "started_at", "status", "decision"}
    assert other["result"] == {"items": []}
    assert {r["sub"] for r in control_plane.runs} == {"u-alice"}


async def test_an_unreachable_flow_leaves_the_list_with_unknown_states(flow: Harness) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        for run_id in range(1, 13):
            await _started(flow, router, run_id, "leave")
        read = router.get(url__startswith=f"{FLOW}/api/v1/runs/").mock(
            side_effect=httpx.ConnectError("refused")
        )
        body = await _call(flow, "flow.runs", {"target": "leave"})
    assert [i["status"] for i in body["result"]["items"]] == ["unknown"] * 12
    # Flow is not asked for every run once it does not answer.
    assert read.call_count <= 4


async def _runs(h: Harness, target: str, *, one: bool, frame: str) -> dict[str, Any]:
    method, params = (
        ("flow.run", {"target": target, "run_id": "42"})
        if one
        else ("flow.runs", {"target": target})
    )
    return await _call(h, method, params, frame=frame)


@pytest.mark.parametrize("one", [True, False], ids=["run", "runs"])
async def test_what_became_of_a_request_does_not_leave_through_a_lower_target(
    flow: Harness, *, one: bool
) -> None:
    """The label follows the target's ceiling, so its own form still sends."""
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        await _started(flow, router, 42, "leave")
        await _started(flow, router, 42, "desk")
        router.get(url__startswith=f"{FLOW}/api/v1/runs/").mock(
            return_value=httpx.Response(200, json=run_answer())
        )
        personal = (await flow.open_frame()).json()["frame"]
        # Nothing read yet: the lower target is open.
        assert (await _call(flow, "egress.send", _start("desk"), frame=personal, call="a"))["ok"]
        assert (await _runs(flow, "leave", one=one, frame=personal))["ok"]
        refused = await _call(flow, "egress.send", _start("desk"), frame=personal, call="b")
        again = await _call(flow, "egress.send", _start("leave"), frame=personal, call="c")
        internal = (await flow.open_frame()).json()["frame"]
        assert (await _runs(flow, "desk", one=one, frame=internal))["ok"]
        same = await _call(flow, "egress.send", _start("desk"), frame=internal, call="d")
    assert refused["error"]["reason_codes"][0] == "ifc_egress_label"
    assert again["ok"] and same["ok"]


async def test_an_empty_list_of_requests_raises_nothing(flow: Harness) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        frame = (await flow.open_frame()).json()["frame"]
        assert (await _runs(flow, "leave", one=False, frame=frame))["result"] == {"items": []}
        await _started(flow, router, 42, "desk")
        assert (await _call(flow, "egress.send", _start("desk"), frame=frame))["ok"]


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (httpx.Response(403, json={"error": "access_denied"}), "flow_not_connected"),
        (httpx.Response(503), "unavailable"),
    ],
    ids=["no-pairing", "issuer-down"],
)
async def test_without_a_token_for_flow_the_refusal_is_a_reason(
    flow: Harness, answer: httpx.Response, reason: str
) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(return_value=answer)
        sent = await _call(flow, "egress.send", _start())
        opened = await flow.client.get("/gw/v1/tasks/7")
        processes = (await flow.client.get("/gw/v1/flow/processes")).json()
    assert sent["error"]["reason_codes"][0] == reason
    assert (opened.status_code, opened.json()["error"]["reason_codes"][0]) == (503, reason)
    state = "absent" if reason == "flow_not_connected" else "unavailable"
    assert processes == {"state": state, "items": [], "console": None}


async def test_a_storage_failure_never_fails_the_start(
    flow: Harness, control_plane: FlowControlPlane
) -> None:
    control_plane.runs_status = 500
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        await _started(flow, router, 42, "leave")
    listed = await _call(flow, "flow.runs", {"target": "leave"})
    assert listed["error"]["code"] == "unavailable"


async def test_own_runs_need_the_same_right_as_the_state_of_one(flow: Harness) -> None:
    for target in ("other", "wake"):
        for method, params in (
            ("flow.runs", {"target": target}),
            ("flow.run", {"target": target, "run_id": "42"}),
        ):
            assert (await _call(flow, method, params))["ok"] is False, (method, target)
    extra = await _call(flow, "flow.runs", {"target": "leave", "person": "u-ben"})
    assert extra["error"]["code"] == "invalid_params"


async def test_an_app_without_the_target_has_no_list(control_plane: FlowControlPlane) -> None:
    """A display app has no sending permission at all (ADR-0089)."""
    doc = control_plane.releases[("default", SLUG, RELEASE_ID)]
    doc["manifest"] = manifest_dict()
    doc["approved_scopes"] = all_scopes(doc["manifest"])
    h = build_harness(control_plane, flow=platform_flow())
    h.gateway.rpc._egress._flow_enabled = lambda: True  # noqa: SLF001
    await _open(h)
    body = await _call(h, "flow.runs", {"target": "leave"})
    assert body["error"]["code"] == "undeclared"
    await _close(h)


async def test_a_shared_terminal_has_no_list(flow: Harness) -> None:
    session = await flow.login()
    device = KioskInfo(str(uuid.uuid4()), "T", 60, 30, False, frozenset())
    await flow.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    body = await _call(flow, "flow.runs", {"target": "leave"})
    assert body["error"]["reason_codes"] == ["kiosk_not_allowed"]
