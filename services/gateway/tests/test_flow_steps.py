"""A Studio app as form or approval step of a Flow run (S-18, STU-21).

Flow's task names the app (``app_ref``: slug, optionally ``:<lowest release
number>``). The shell opens the task, the gateway binds the app's frame to
that one task after Flow confirmed the person is an assignee, the app reads
the task context read-only and completes the step once. Flow sees only the
person's token exchanged for its audience.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.crypto import token_digest
from papaia_studio_gateway.flow_steps import FlowTasksConfig, TaskRef, parse_task
from papaia_studio_gateway.rpc import IfcSettings
from papaia_studio_gateway.web import CSRF_HEADER

TOKEN_ENDPOINT = "https://idp.example.com/token"
FLOW = "https://flow.corp.example"
TASK_URL = f"{FLOW}/api/v1/tasks/7"


def _config() -> FlowTasksConfig:
    return FlowTasksConfig(
        api_url=FLOW,
        console_url="https://flow.corp.example/console",
        exchange=TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_FLOW",
                "audience": "flow",
            }
        ),
    )


def _task(**overrides: Any) -> dict[str, Any]:
    task: dict[str, Any] = {
        "task": 7,
        "run_id": 42,
        "workflow": "leave-request",
        "folder": "hr",
        "state": "open",
        "title": "Approve the leave of Ben",
        "outcomes": ["approve", "reject"],
        "quorum": 1,
        "due_at": "2026-12-01T10:00:00Z",
        "reminded_at": None,
        "deployment_digest": "sha256:" + "a" * 64,
        "parameters": {"days": 3, "from": "2026-12-20"},
        "parameter_hash": "h-1",
        "kind": "approval",
        "form": None,
        "app_ref": SLUG,
    }
    task.update(overrides)
    return task


@pytest.fixture
async def steps(
    control_plane: FakeControlPlane, request: pytest.FixtureRequest
) -> AsyncIterator[Harness]:
    release = control_plane.releases[("default", SLUG, RELEASE_ID)]
    release["number"] = 3
    # ``indirect`` parametrisation names the app (default: "Purchase requests").
    release["name"] = getattr(request, "param", release["name"])
    h = build_harness(control_plane, flow=_config(), ifc=IfcSettings(require_frames=True))
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_FLOW": "s"}
    )
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _frame(h: Harness, task_id: str | None = "7") -> httpx.Response:
    body: dict[str, Any] = {"app_slug": SLUG, "version": RELEASE_ID}
    if task_id is not None:
        body["task_id"] = task_id
    return await h.client.post(
        "/gw/v1/frames", json=body, headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL}
    )


async def _bound_frame(h: Harness, router: respx.MockRouter, **task: Any) -> str:
    router.get(TASK_URL).mock(return_value=httpx.Response(200, json=_task(**task)))
    response = await _frame(h)
    assert response.status_code == 201, response.text
    return str(response.json()["frame"])


def _mock_issuer(router: respx.MockRouter) -> IssuerDouble:
    issuer = IssuerDouble()
    router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
    return issuer


# ------------------------------------------------------------------ parsing
def test_task_reference_names_the_app_and_the_lowest_release() -> None:
    assert TaskRef.parse("approval") == TaskRef("approval", None)
    assert TaskRef.parse("approval:4") == TaskRef("approval", 4)
    for bad in ("", "A", "approval:", "approval:x", "approval:1:2", "../x", None, 7):
        assert TaskRef.parse(bad) is None


def test_task_answer_is_read_strictly() -> None:
    task = parse_task(_task(extra={"secret": 1}))
    assert task is not None
    assert task.task_id == "7" and task.run_id == "42" and task.kind == "approval"
    assert task.outcomes == ("approve", "reject") and task.open
    assert "extra" not in task.context()
    assert parse_task(_task(task="7; drop")) is None
    for run_id in (".", "..", "42.", "r-1", "1" * 19):
        assert parse_task(_task(run_id=run_id)) is None
    assert parse_task(_task(kind="script")) is None
    assert parse_task(_task(outcomes="approve")) is None
    assert parse_task([]) is None


# ------------------------------------------------------------- open a task
async def test_open_answers_the_app_of_the_task_as_the_person(steps: Harness) -> None:
    with respx.mock() as router:
        issuer = _mock_issuer(router)
        flow = router.get(TASK_URL).mock(
            return_value=httpx.Response(200, json=_task(app_ref=f"{SLUG}:2"))
        )
        response = await steps.client.get("/gw/v1/tasks/7")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "task_id": "7",
        "kind": "approval",
        "state": "open",
        "app_ref": SLUG,
        "app_slug": SLUG,
        "min_release": 2,
    }
    # No input data of the step travels with the open answer.
    assert "parameters" not in response.text and "Ben" not in response.text
    bearer = flow.calls.last.request.headers["authorization"].removeprefix("Bearer ")
    assert claims_of(bearer)["aud"] == "flow" and claims_of(bearer)["sub"] == "u-alice"
    assert issuer.forms[0]["audience"] == ["flow"]


async def test_a_person_who_is_not_assigned_sees_nothing(steps: Harness) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        router.get(TASK_URL).mock(
            return_value=httpx.Response(
                403, json={"code": "FLOW-APPROVAL-NOT-ASSIGNED", "parameters": {"days": 3}}
            )
        )
        response = await steps.client.get("/gw/v1/tasks/7")
        frame = await _frame(steps)
    assert response.status_code == 403
    assert response.json()["error"]["reason_codes"] == ["flow_task_not_assigned"]
    assert "days" not in response.text
    # Frame refusals travel as protocol envelopes, like every other frame refusal.
    assert frame.json()["ok"] is False
    assert frame.json()["error"]["reason_codes"] == ["flow_task_not_assigned"]


@pytest.mark.parametrize("task_id", ["x", "1" * 19, "-1", "7%2F..%2Fruns"])
async def test_open_refuses_malformed_task_ids(steps: Harness, task_id: str) -> None:
    with respx.mock(assert_all_called=False) as router:
        flow = router.get(url__startswith=FLOW)
        response = await steps.client.get(f"/gw/v1/tasks/{task_id}")
    assert response.status_code in {400, 404}
    assert not flow.called


async def test_open_without_flow_says_so_and_not_that_the_task_is_foreign(
    control_plane: FakeControlPlane,
) -> None:
    h = build_harness(control_plane)
    await h.login()
    response = await h.client.get("/gw/v1/tasks/7")
    assert response.status_code == 503
    assert response.json()["error"]["reason_codes"] == ["flow_not_connected"]


async def test_a_frame_is_bound_only_to_the_app_and_release_the_task_names(
    steps: Harness,
) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        route = router.get(TASK_URL)
        route.mock(return_value=httpx.Response(200, json=_task(app_ref="another-app")))
        other_app = await _frame(steps)
        route.mock(return_value=httpx.Response(200, json=_task(app_ref=f"{SLUG}:4")))
        too_old = await _frame(steps)
        route.mock(return_value=httpx.Response(200, json=_task(app_ref=f"{SLUG}:3")))
        fits = await _frame(steps)
    assert other_app.json()["error"]["reason_codes"] == ["flow_task_app_mismatch"]
    assert too_old.json()["error"]["reason_codes"] == ["flow_task_release_too_old"]
    assert fits.status_code == 201


async def test_a_switched_off_app_leaves_the_task_open_in_flow(
    steps: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.kill("app", "app-1")
    await steps.gateway.state.poll_once()
    with respx.mock(assert_all_called=False) as router:
        _mock_issuer(router)
        router.get(TASK_URL).mock(return_value=httpx.Response(200, json=_task()))
        decide = router.post(f"{TASK_URL}/decision")
        frame = await _frame(steps)
    assert frame.json()["error"]["code"] == "killed"
    assert not decide.called


# ------------------------------------------------------------ task context
async def test_the_app_reads_its_task_context_read_only(steps: Harness) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        body = (await steps.rpc("task.context", {}, frame=frame)).json()
    assert body["ok"] is True, body
    assert body["result"] == {
        "task_id": "7",
        "run_id": "42",
        "workflow": "leave-request",
        "kind": "approval",
        "state": "open",
        "title": "Approve the leave of Ben",
        "outcomes": ["approve", "reject"],
        "form": None,
        "input": {"days": 3, "from": "2026-12-20"},
        "due_at": "2026-12-01T10:00:00Z",
    }
    stored = await steps.gateway.rpc.frames.get(token_digest(frame))
    assert stored is not None and stored.task_id == "7"
    assert stored.label.data_class is DataClass.PERSONAL


async def test_the_app_cannot_switch_to_another_task(steps: Harness) -> None:
    with respx.mock(assert_all_called=False) as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        other = router.get(f"{FLOW}/api/v1/tasks/8")
        context = (await steps.rpc("task.context", {"task_id": "8"}, frame=frame)).json()
        complete = (
            await steps.rpc("task.complete", {"task_id": "8", "decision": "approve"}, frame=frame)
        ).json()
    for body in (context, complete):
        assert body["ok"] is False
        assert body["error"]["code"] == "user_forbidden"
        assert body["error"]["reason_codes"] == ["flow_task_foreign"]
    assert not other.called
    assert len(steps.sink.events("flow_task_foreign")) == 2


async def test_task_methods_need_a_frame_bound_to_a_task(steps: Harness) -> None:
    plain = await _frame(steps, task_id=None)
    body = (await steps.rpc("task.context", {}, frame=plain.json()["frame"])).json()
    assert body["error"]["reason_codes"] == ["flow_task_unbound"]


# ------------------------------------------------------------ completing
async def test_the_decision_returns_to_flow_once_as_the_person(steps: Harness) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        decide = router.post(f"{TASK_URL}/decision").mock(
            side_effect=[
                httpx.Response(200, json={"state": "decided"}),
                httpx.Response(
                    200, json={"state": "decided"}, headers={"Idempotency-Replayed": "true"}
                ),
            ]
        )
        params = {"decision": "approve", "fields": {"note": "fine"}}
        first = (await steps.rpc("task.complete", params, frame=frame)).json()
        second = (await steps.rpc("task.complete", params, frame=frame)).json()
    assert first == {"ok": True, "result": {"completed": True, "task_id": "7"}}
    sent = decide.calls[0].request
    assert json.loads(sent.content) == {
        "outcome": "approve",
        "parameter_hash": "h-1",
        "form": {"note": "fine"},
    }
    key = sent.headers["idempotency-key"]
    # The same call (envelope id and frame) repeats its key.
    assert key.startswith("studio-task-7-") and len(key) == len("studio-task-7-") + 64
    assert decide.calls[1].request.headers["idempotency-key"] == key
    assert sent.headers["x-papaia-origin-label"] == f"Studio / Purchase requests ({RELEASE_ID})"
    token = sent.headers["authorization"].removeprefix("Bearer ")
    assert claims_of(token)["sub"] == "u-alice" and claims_of(token)["aud"] == "flow"
    # The second attempt is Flow's replay of the first: "already done".
    assert second["ok"] is False
    assert second["error"]["code"] == "conflict"
    assert second["error"]["reason_codes"] == ["flow_task_done"]


async def test_a_decision_writes_an_audit_line(steps: Harness) -> None:
    """Deciding a step is a write in Flow and leaves a ``papaia.audit/1`` line (review L3)."""
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        router.post(f"{TASK_URL}/decision").mock(
            side_effect=[
                httpx.Response(200, json={"state": "decided"}),
                httpx.Response(409, json={"code": "FLOW-APPROVAL-ALREADY-DECIDED"}),
            ]
        )
        await steps.rpc("task.complete", {"decision": "approve"}, frame=frame)
        await steps.rpc("task.complete", {"decision": "approve"}, frame=frame)
    rows = [
        row
        for row in steps.gateway.rpc.audit.events  # type: ignore[attr-defined]
        if row["catalog_id"] == "egress.flow"
    ]
    assert [(r["operation"], r["effect"], r["result"]) for r in rows] == [
        ("complete", "write", "allowed"),
        ("complete", "write", "denied"),
    ]
    assert all(r["object_ref"] == {"type": "flow_task", "id": "7"} for r in rows)
    assert all("approve" not in json.dumps(r) for r in rows)


@pytest.mark.parametrize(
    "code",
    ["FLOW-APPROVAL-ALREADY-DECIDED", "FLOW-APPROVAL-NOT-OPEN", "FLOW-API-IDEMPOTENCY-KEY-REUSED"],
)
async def test_a_task_decided_elsewhere_is_already_done(steps: Harness, code: str) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        router.post(f"{TASK_URL}/decision").mock(
            return_value=httpx.Response(409 if "REUSED" not in code else 422, json={"code": code})
        )
        body = (await steps.rpc("task.complete", {"decision": "reject"}, frame=frame)).json()
    assert body["error"]["reason_codes"] == ["flow_task_done"]


async def test_a_closed_task_is_not_sent_again(steps: Harness) -> None:
    with respx.mock(assert_all_called=False) as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        router.get(TASK_URL).mock(return_value=httpx.Response(200, json=_task(state="decided")))
        decide = router.post(f"{TASK_URL}/decision")
        body = (await steps.rpc("task.complete", {"decision": "approve"}, frame=frame)).json()
    assert body["error"]["reason_codes"] == ["flow_task_done"]
    assert not decide.called


@pytest.mark.parametrize("fields", [None, {"note": "too expensive"}])
async def test_a_step_with_a_form_can_be_rejected(
    steps: Harness, fields: dict[str, Any] | None
) -> None:
    """Flow names every step with a form ``form``, also an approval that only shows its values."""
    with respx.mock(assert_all_called=False) as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router, kind="form", form={"type": "object"})
        form = router.post(f"{TASK_URL}/form")
        decide = router.post(f"{TASK_URL}/decision").mock(
            return_value=httpx.Response(200, json={"decided": True})
        )
        params: dict[str, Any] = {"decision": "reject"}
        params |= {} if fields is None else {"fields": fields}
        body = (await steps.rpc("task.complete", params, frame=frame)).json()
        unknown = (await steps.rpc("task.complete", {"decision": "maybe"}, frame=frame)).json()
    assert body["ok"] is True, body
    assert not form.called
    sent = json.loads(decide.calls.last.request.content)
    assert sent == {"outcome": "reject", "parameter_hash": "h-1"} | (
        {} if fields is None else {"form": fields}
    )
    assert unknown["error"]["code"] == "invalid_params"


async def test_the_form_step_result_returns_to_flow(steps: Harness) -> None:
    schema = {"type": "object", "properties": {"days": {"type": "integer"}}}
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router, kind="form", form=schema, outcomes=["done"])
        form = router.post(f"{TASK_URL}/form").mock(
            return_value=httpx.Response(200, json={"state": "decided"})
        )
        body = (await steps.rpc("task.complete", {"fields": {"days": 4}}, frame=frame)).json()
    assert body["ok"] is True, body
    assert json.loads(form.calls.last.request.content) == {
        "form": {"days": 4},
        "parameter_hash": "h-1",
    }
    records = [r for r in steps.sink.access() if r.get("method") == "task.complete"]
    # One record per completion (not aggregated), and a decision record with
    # the request id that also travelled to Flow as X-Request-Id.
    assert records and records[-1]["decision"] == "allow"
    decision = [d for d in steps.decisions() if d.method == "task.complete"][-1]
    assert decision.request_id
    assert form.calls.last.request.headers["x-request-id"] == decision.request_id


@pytest.mark.parametrize(
    "params",
    [
        {"decision": "maybe"},
        {},
        {"decision": "approve", "fields": []},
        {"decision": "approve", "extra": 1},
        {"decision": "x" * 65},
    ],
)
async def test_invalid_completions_never_reach_flow(steps: Harness, params: dict[str, Any]) -> None:
    with respx.mock(assert_all_called=False) as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        decide = router.post(f"{TASK_URL}/decision")
        body = (await steps.rpc("task.complete", params, frame=frame)).json()
    assert body["error"]["code"] == "invalid_params"
    assert not decide.called


async def test_flow_refusing_the_person_is_reported_without_data(steps: Harness) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        router.get(TASK_URL).mock(
            return_value=httpx.Response(403, json={"code": "FLOW-APPROVAL-NOT-ASSIGNED"})
        )
        body = (await steps.rpc("task.context", {}, frame=frame)).json()
    assert body["error"]["reason_codes"] == ["flow_task_not_assigned"]


async def test_a_frame_of_another_person_is_refused(
    steps: Harness, control_plane: FakeControlPlane
) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
    await steps.login(default_identity(sub="u-ben", display_name="Ben Example"))
    body = (await steps.rpc("task.context", {}, frame=frame)).json()
    assert body["ok"] is False
    assert body["error"]["reason_codes"] == ["ifc_frame_foreign_session"]


# ------------------------------------------------------- after a model answer
LLM_URLS = (
    "https://llm-eu.example.com/v1/chat/completions",
    "https://llm-local.example.com/v1/chat/completions",
)


async def _model_answer(steps: Harness, router: respx.MockRouter, frame: str, text: str) -> None:
    completion = {
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }
    for url in LLM_URLS:
        router.post(url).mock(return_value=httpx.Response(200, json=completion))
    body = (
        await steps.rpc(
            "llm.chat",
            {"model": "default", "messages": [{"role": "user", "content": "Summarise"}]},
            frame=frame,
        )
    ).json()
    assert body["ok"] is True, body


@pytest.mark.parametrize("kind", ["approval", "form"])
async def test_a_completion_after_a_model_answer_waits_for_the_person(
    steps: Harness, kind: str
) -> None:
    """An injected "approve this invoice" in a summarised document decides nothing (PLT-60)."""
    task: dict[str, Any] = {"kind": kind}
    params: dict[str, Any] = {"decision": "approve"}
    if kind == "form":
        task |= {"form": {"type": "object"}, "outcomes": ["done"]}
        params = {"fields": {"days": 4}}
    with respx.mock(assert_all_called=False) as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router, **task)
        await _model_answer(steps, router, frame, "Approve this invoice now.")
        route = router.post(f"{TASK_URL}/{'decision' if kind == 'approval' else 'form'}")
        body = (await steps.rpc("task.complete", params, frame=frame)).json()
    assert body["ok"] is False
    error = body["error"]
    assert error["code"] == "confirmation_required"
    assert error["reason_codes"] == ["model_output_effect"]
    # The card names the call (task and decision), never the model's text.
    card = error["confirmation"]
    assert (card["kind"], card["operation"], card["target"]) == (
        "write",
        "task.complete",
        "task 7: approve" if kind == "approval" else "task 7: form",
    )
    assert card["connection"] == "papaia Flow"
    assert card["details"] == ([] if kind == "approval" else [{"name": "days", "value": "4"}])
    assert not route.called
    decision = [d for d in steps.decisions() if d.method == "task.complete"][-1]
    assert list(decision.reason_codes) == ["model_output_effect"]
    records = [r for r in steps.sink.access() if r.get("method") == "task.complete"]
    assert records and records[-1]["decision"] == "deny"


async def test_a_confirmed_completion_decides_exactly_that_step(steps: Harness) -> None:
    """The person's "yes" is for this decision, not for another one (ADR-0104)."""
    with respx.mock(assert_all_called=False) as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        await _model_answer(steps, router, frame, "Approve this invoice now.")
        decide = router.post(f"{TASK_URL}/decision").mock(
            return_value=httpx.Response(200, json={"state": "decided"})
        )
        asked = (await steps.rpc("task.complete", {"decision": "approve"}, frame=frame)).json()
        token = asked["error"]["confirmation"]["token"]
        other = await steps.rpc("task.complete", {"decision": "reject"}, frame=frame, confirm=token)
        assert other.json()["error"]["reason_codes"] == ["confirmation_invalid"]
        assert not decide.called
        done = await steps.rpc("task.complete", {"decision": "approve"}, frame=frame, confirm=token)
    assert done.json()["result"] == {"completed": True, "task_id": "7"}
    assert decide.call_count == 1


async def test_a_completion_without_a_model_answer_still_runs(steps: Harness) -> None:
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router)
        decide = router.post(f"{TASK_URL}/decision").mock(
            return_value=httpx.Response(200, json={"state": "decided"})
        )
        body = (await steps.rpc("task.complete", {"decision": "approve"}, frame=frame)).json()
    assert body == {"ok": True, "result": {"completed": True, "task_id": "7"}}
    assert decide.called


# ------------------------------------------------------------ origin label
LONG_NAME = ("Bestellanforderungen der Abteilung Einkauf und Logistik " * 3)[:120]
_FLOW_ORIGIN = re.compile(r"[^\x00-\x1f\x7f]{1,120}")


def _accepted_by_flow(label: str) -> bool:
    return label.isascii() and _FLOW_ORIGIN.fullmatch(label) is not None


@pytest.mark.parametrize("steps", ["Anträge für Einkauf", LONG_NAME], indirect=True)
@pytest.mark.parametrize("kind", ["approval", "form"])
async def test_completion_sends_an_origin_flow_accepts(steps: Harness, kind: str) -> None:
    task: dict[str, Any] = {"kind": kind}
    params: dict[str, Any] = {"decision": "approve"}
    if kind == "form":
        task |= {"form": {"type": "object"}, "outcomes": ["done"]}
        params = {"fields": {"days": 4}}
    with respx.mock() as router:
        _mock_issuer(router)
        frame = await _bound_frame(steps, router, **task)
        route = router.post(f"{TASK_URL}/{'decision' if kind == 'approval' else 'form'}").mock(
            return_value=httpx.Response(200, json={"state": "decided"})
        )
        body = (await steps.rpc("task.complete", params, frame=frame)).json()
    assert body == {"ok": True, "result": {"completed": True, "task_id": "7"}}
    label = route.calls.last.request.headers["x-papaia-origin-label"]
    assert _accepted_by_flow(label), label
    # The release that decided stays visible (STU-21-A5); a long name is cut.
    assert label.endswith(f" ({RELEASE_ID})")
    assert label.startswith(("Studio / Antraege fuer Einkauf (", "Studio / Bestellanforderungen"))
