"""Egress channel ``flow`` (ADR-0071): start or signal a Flow workflow as the person."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    FakeControlPlane,
    Harness,
    all_scopes,
    build_harness,
    manifest_dict,
    release_doc,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.controlplane import EgressTargetConfig
from papaia_studio_gateway.egress import flow_request
from papaia_studio_gateway.flow_steps import ORIGIN_MAX, origin_label

FLOW_API = "http://flow-api.internal:8080"
TOKEN_ENDPOINT = "https://idp.example.com/token"


@pytest.fixture
async def flow_harness(
    control_plane: FakeControlPlane, request: pytest.FixtureRequest
) -> AsyncIterator[Harness]:
    # ``indirect`` parametrisation names the app (default: "Purchase requests").
    manifest = manifest_dict()
    manifest["spec"]["permissions"].append(
        {"kind": "egress", "channel": "flow", "targets": ["leave", "approve", "missing"]}
    )
    doc = release_doc(manifest=manifest)
    doc["name"] = getattr(request, "param", doc["name"])
    doc["approved_scopes"] = all_scopes(manifest)
    control_plane.add_release(doc)
    control_plane.bundle["connectors"].append(
        {
            "id": "flow",
            "url": f"{FLOW_API}/mcp",
            "auth_mode": "token_exchange",
            "token_exchange": {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
                "audience": "flow",
            },
            "tools": [],
        }
    )
    control_plane.bundle["egress_targets"] = [
        {
            "channel": "flow",
            "target": "leave",
            "url": FLOW_API,
            "connector": "flow",
            "workflow": "leave-request",
            "mode": "start",
            "max_class": "personal",
        },
        {
            "channel": "flow",
            "target": "approve",
            "url": FLOW_API,
            "connector": "flow",
            "workflow": "leave-request",
            "mode": "signal",
            "signal": "approved",
        },
        {
            "channel": "flow",
            "target": "missing",
            "url": FLOW_API,
            "connector": "nowhere",
            "workflow": "x",
            "mode": "start",
        },
    ]
    h = build_harness(control_plane, egress_enabled=True)
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _send(target: str, payload: Any) -> dict[str, Any]:
    return {"channel": "flow", "target": target, "payload": payload}


async def test_start_runs_as_the_person_and_returns_only_the_run(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    await h.raise_label(DataClass.PERSONAL)
    with respx.mock() as router:
        exchange = router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        start = router.post(f"{FLOW_API}/api/v1/runs").mock(
            return_value=httpx.Response(
                201, json={"run_id": 42, "state": "running", "steps": [{"secret": "x"}]}
            )
        )
        body = (await h.rpc("egress.send", _send("leave", {"days": 3}))).json()
    assert body == {"ok": True, "result": {"delivered": True, "run_id": "42", "state": "running"}}
    sent = start.calls.last.request
    assert json.loads(sent.content) == {"workflow": "leave-request", "input": {"days": 3}}
    token = sent.headers["authorization"].removeprefix("Bearer ")
    assert claims_of(token)["aud"] == "flow" and claims_of(token)["sub"] == "u-alice"
    assert b"audience=flow" in exchange.calls.last.request.content


async def test_signal_is_fixed_by_the_target(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        signal = router.post(f"{FLOW_API}/api/v1/workflows/leave-request/signals").mock(
            return_value=httpx.Response(200, json={"woken": 1})
        )
        body = (
            await h.rpc("egress.send", _send("approve", {"correlation": "req-7", "payload": {}}))
        ).json()
        assert body["result"] == {"delivered": True, "woken": 1}
        assert json.loads(signal.calls.last.request.content) == {
            "signal": "approved",
            "correlation": "req-7",
            "payload": {},
        }
        # The app cannot pick another signal or smuggle fields.
        bad = (
            await h.rpc(
                "egress.send", _send("approve", {"correlation": "req-7", "signal": "rejected"})
            )
        ).json()
        assert bad["error"]["code"] == "invalid_params"
        assert signal.call_count == 1


async def test_flow_egress_keeps_the_label_and_target_checks(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    await h.raise_label(DataClass.EMPLOYEE)
    with respx.mock(assert_all_called=False) as router:
        start = router.post(f"{FLOW_API}/api/v1/runs").mock(return_value=httpx.Response(201))
        above = (await h.rpc("egress.send", _send("leave", {"days": 3}))).json()
        assert above["error"]["code"] == "data_class"
        assert not start.called
    unlisted = (await h.rpc("egress.send", _send("other", {}))).json()
    assert unlisted["ok"] is False
    no_connector = (await h.rpc("egress.send", _send("missing", {}))).json()
    assert no_connector["ok"] is False


def test_flow_request_shapes() -> None:
    start = EgressTargetConfig(
        channel="flow", target="t", workflow="w x", mode="start", connector="flow"
    )
    assert flow_request(start, {"a": 1}) == ("/api/v1/runs", {"workflow": "w x", "input": {"a": 1}})
    with pytest.raises(ValueError, match="object"):
        flow_request(start, ["not", "an", "object"])
    signal = EgressTargetConfig(
        channel="flow", target="t", workflow="w x", mode="signal", signal="s", connector="flow"
    )
    path, _ = flow_request(signal, {"correlation": "c"})
    assert path == "/api/v1/workflows/w%20x/signals"
    with pytest.raises(ValueError, match="correlation"):
        flow_request(signal, {"payload": {}})


# -------------------------------------------------- start with the relay's rules
async def test_start_carries_an_idempotency_key_and_the_origin(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        start = router.post(f"{FLOW_API}/api/v1/runs").mock(
            return_value=httpx.Response(201, json={"run_id": 42, "state": "running"})
        )
        await h.rpc("egress.send", _send("leave", {"days": 3}))
        await h.rpc("egress.send", _send("leave", {"days": 3}))
    first, second = (c.request for c in start.calls)
    key = first.headers["idempotency-key"]
    # The same call (same envelope id, same app, same session) keeps its key, so
    # a repeated request starts no second run; Flow requires the header.
    assert key == second.headers["idempotency-key"]
    assert len(key) == 64 and key != "r1"
    assert first.headers["x-papaia-origin-label"] == "Studio / Purchase requests"


async def test_start_input_refused_by_flow_is_an_input_error(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(f"{FLOW_API}/api/v1/runs").mock(
            return_value=httpx.Response(
                422, json={"code": "FLOW-RUN-INPUT-INVALID", "errors": [{"field": "days"}]}
            )
        )
        body = (await h.rpc("egress.send", _send("leave", {"days": "x"}))).json()
    assert body["error"]["code"] == "invalid_params"
    assert body["error"]["reason_codes"] == ["flow_input_invalid"]
    # An error without a rule says nothing the app could show.
    assert "fields" not in body["error"]


async def test_start_refused_by_flow_is_a_downstream_refusal(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(f"{FLOW_API}/api/v1/runs").mock(return_value=httpx.Response(403))
        body = (await h.rpc("egress.send", _send("leave", {"days": 3}))).json()
    assert body["error"]["code"] == "downstream_denied"


# --------------------------------------------------------- state of own runs
def _run(**overrides: Any) -> dict[str, Any]:
    run: dict[str, Any] = {
        "run_id": 42,
        "workflow": "leave-request",
        "state": "waiting",
        "wait_reason": "approval",
        "started_by": "u-alice",
        "input": {"days": 3},
        "steps": [{"id": "approve", "output": None}],
    }
    run.update(overrides)
    return run


async def _run_state(h: Harness, run: dict[str, Any], **params: Any) -> dict[str, Any]:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        get = router.get(f"{FLOW_API}/api/v1/runs/42").mock(
            return_value=httpx.Response(200, json=run)
        )
        body: dict[str, Any] = (
            await h.rpc("flow.run", {"target": "leave", "run_id": "42", **params})
        ).json()
    token = get.calls.last.request.headers["authorization"].removeprefix("Bearer ")
    assert claims_of(token)["aud"] == "flow" and claims_of(token)["sub"] == "u-alice"
    return body


@pytest.mark.parametrize(
    ("run", "status"),
    [
        (_run(), "waiting"),
        (_run(state="running", wait_reason=None), "running"),
        (_run(state="queued", wait_reason=None), "running"),
        (
            _run(state="succeeded", steps=[{"id": "approve", "output": {"decision": "approve"}}]),
            "approved",
        ),
        (
            _run(state="succeeded", steps=[{"id": "approve", "output": {"outcome": "rejected"}}]),
            "rejected",
        ),
        (_run(state="succeeded", steps=[]), "completed"),
        (_run(state="failed"), "ended"),
    ],
)
async def test_the_app_reads_the_state_of_the_persons_own_run(
    flow_harness: Harness, run: dict[str, Any], status: str
) -> None:
    h = flow_harness
    await h.login()
    body = await _run_state(h, run)
    assert body["ok"] is True, body
    assert body["result"]["run_id"] == "42"
    assert body["result"]["status"] == status
    assert set(body["result"]) - {"decision"} == {"run_id", "state", "status"}
    assert ("decision" in body["result"]) == (status in {"approved", "rejected"})


@pytest.mark.parametrize(
    "run", [_run(started_by="u-ben"), _run(started_by=""), _run(workflow="payroll"), "x"]
)
async def test_runs_of_other_people_or_workflows_are_not_found(
    flow_harness: Harness, run: Any
) -> None:
    h = flow_harness
    await h.login()
    body = await _run_state(h, run)
    assert body["ok"] is False
    assert body["error"]["code"] == "not_found"
    assert "days" not in json.dumps(body)


async def test_run_state_needs_a_declared_start_target(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    with respx.mock(assert_all_called=False) as router:
        get = router.get(url__startswith=FLOW_API)
        signal_target = (await h.rpc("flow.run", {"target": "approve", "run_id": "42"})).json()
        undeclared = (await h.rpc("flow.run", {"target": "other", "run_id": "42"})).json()
    assert signal_target["ok"] is False and undeclared["ok"] is False
    assert not get.called


@pytest.mark.parametrize("run_id", ["../42", ".", "..", "42.", "r-1", "4:2", "1" * 19, ""])
async def test_malformed_run_ids_never_reach_flow(flow_harness: Harness, run_id: str) -> None:
    # Flow's run ids are integers; dot segments would be normalised by the
    # HTTP client into another Flow route called with the person's token.
    h = flow_harness
    await h.login()
    with respx.mock(assert_all_called=False) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        get = router.get(url__startswith=FLOW_API)
        bad_id = (await h.rpc("flow.run", {"target": "leave", "run_id": run_id})).json()
    assert bad_id["error"]["code"] == "invalid_params"
    assert not get.called


async def test_a_start_answer_with_a_malformed_run_id_returns_no_run_id(
    flow_harness: Harness,
) -> None:
    h = flow_harness
    await h.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(f"{FLOW_API}/api/v1/runs").mock(
            return_value=httpx.Response(201, json={"run_id": "..", "state": "running"})
        )
        body = (await h.rpc("egress.send", _send("leave", {"days": 3}))).json()
    assert body == {"ok": True, "result": {"delivered": True, "state": "running"}}


# ------------------------------------------------------------ origin label
# Flow's relay accepts one line of 1..120 characters without control
# characters; httpx sends header values as ASCII.
_FLOW_ORIGIN = re.compile(r"[^\x00-\x1f\x7f]{1,120}")
LONG_NAME = ("Bestellanforderungen der Abteilung Einkauf und Logistik " * 3)[:120]
UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"


def _accepted_by_flow(label: str) -> bool:
    return label.isascii() and _FLOW_ORIGIN.fullmatch(label) is not None and label == label.strip()


@pytest.mark.parametrize(
    ("name", "release_id", "expected"),
    [
        ("Purchase requests", None, "Studio / Purchase requests"),
        ("Anträge für Einkauf", None, "Studio / Antraege fuer Einkauf"),
        ("Größe & Maß", "r1", "Studio / Groesse & Mass (r1)"),
        ("Café Crème", None, "Studio / Cafe Creme"),
        ("Line\nbreak\tand\x7fcontrol", None, "Studio / Line break and control"),
        ("東京", None, "Studio / purchase-requests"),
        ("  ", "r1", "Studio / purchase-requests (r1)"),
    ],
)
def test_origin_label_is_one_plain_ascii_line(
    name: str, release_id: str | None, expected: str
) -> None:
    label = origin_label(name, slug="purchase-requests", release_id=release_id)
    assert label == expected
    assert _accepted_by_flow(label)


@pytest.mark.parametrize("release_id", [None, UUID, "r" * 128])
def test_origin_label_shortens_the_name_and_keeps_the_release_id(release_id: str | None) -> None:
    label = origin_label("Ä" + LONG_NAME[1:], slug="purchase-requests", release_id=release_id)
    assert ORIGIN_MAX == 120
    assert _accepted_by_flow(label)
    assert len(label) <= ORIGIN_MAX
    assert label.startswith("Studio / Ae")
    if release_id is None:
        assert label.endswith("...") and len(label) == ORIGIN_MAX
    elif release_id == UUID:
        # The release that decided stays readable (STU-21-A5): the name is cut.
        assert label.endswith(f"... ({UUID})")
    else:
        assert label.endswith(")") and release_id[:90] in label


@pytest.mark.parametrize("flow_harness", ["Anträge für Einkauf", LONG_NAME], indirect=True)
async def test_start_and_signal_send_an_origin_flow_accepts(flow_harness: Harness) -> None:
    h = flow_harness
    await h.login()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        start = router.post(f"{FLOW_API}/api/v1/runs").mock(
            return_value=httpx.Response(201, json={"run_id": 42, "state": "running"})
        )
        signal = router.post(f"{FLOW_API}/api/v1/workflows/leave-request/signals").mock(
            return_value=httpx.Response(200, json={"woken": 1})
        )
        started = (await h.rpc("egress.send", _send("leave", {"days": 3}))).json()
        signalled = (
            await h.rpc("egress.send", _send("approve", {"correlation": "c", "payload": {}}))
        ).json()
    assert started["ok"] is True, started
    assert signalled["ok"] is True, signalled
    for route in (start, signal):
        label = route.calls.last.request.headers["x-papaia-origin-label"]
        assert _accepted_by_flow(label), label
        assert label.startswith(("Studio / Antraege fuer Einkauf", "Studio / Bestellanforderungen"))
