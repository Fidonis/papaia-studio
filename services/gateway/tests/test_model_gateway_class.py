"""The class of every model request, read strictly and judged twice (STU-04-A3, PLT-06-A3).

First line, Studio: the class of a backend is read strictly. ``bogus``, ``""``,
``Confidential`` or no value give no route (``CLASS_POLICY``), never the
highest class, stand-alone too.

Second line, the platform's model gateway: every request carries the class of
the call in ``x-papaia-data-class`` (the frame label, computed here, never
taken from the app), and the gateway's refusals are mapped by their code:
``class_exceeded`` -> ``CLASS_POLICY`` with the fixed text, ``invalid_data_class``
-> invalid input, ``route_class_unknown`` -> backend unavailable. The answers
of the gateway are the files in ``fixtures/model-gateway-refusals``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    APP_ID,
    RELEASE_ID,
    SLUG,
    TENANT,
    FakeControlPlane,
    Harness,
    McpFixture,
    build_harness,
)
from papaia_kit.catalog import ServicesReader

from papaia_studio_core.classes import DataClass
from papaia_studio_core.messages import message_keys
from papaia_studio_gateway.builder import (
    BUILDER_CONTEXT_CLASS,
    Backend,
    BuilderError,
    BuilderService,
    BuilderSettings,
)
from papaia_studio_gateway.llm import DATA_CLASS_HEADER, gateway_refusal_code
from papaia_studio_gateway.messages import message
from papaia_studio_gateway.model_routes import ModelRoutes
from papaia_studio_gateway.platform_audit import MemoryAuditRecorder

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "packages/core/tests/fixtures/platform-catalog/core-gateway.services.json"
REFUSALS = Path(__file__).parent / "fixtures" / "model-gateway-refusals"
LLM = "https://llm-local.example.com/v1/chat/completions"
CANARY = "CANARY-5e1d-class-header"
_ORDER = [c.value for c in DataClass.ordered()]


def _recorded(code: str) -> httpx.Response:
    doc = json.loads((REFUSALS / f"{code}.json").read_text("utf-8"))
    return httpx.Response(doc["status"], headers=doc["headers"], json=doc["body"])


def _completion() -> dict[str, Any]:
    return {
        "choices": [{"message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


def _catalog(chat_class: str) -> bytes:
    document: dict[str, Any] = json.loads(GOLDEN.read_text("utf-8"))
    for model in document["models"]:
        if model["alias"] == "papaia-chat":
            model["max_class"] = chat_class
    return json.dumps(document).encode("utf-8")


class RecordedGateway:
    """The model gateway's class guard for one route, answering with the recorded refusals."""

    def __init__(self, route_class: str) -> None:
        self.route_class = route_class
        self.headers: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        values = request.headers.get_list(DATA_CLASS_HEADER)
        self.headers.append(values[0] if len(values) == 1 else None)
        if len(values) != 1 or values[0] not in _ORDER:
            return _recorded("invalid_data_class")
        if _ORDER.index(values[0]) > _ORDER.index(self.route_class):
            return _recorded("class_exceeded")
        return httpx.Response(200, json=_completion())


def _bundle_route(control_plane: FakeControlPlane, max_class: str | None) -> None:
    """Studio's alias ``default``: one local backend on the platform route ``papaia-chat``."""
    backend: dict[str, Any] = {
        "id": "papaia-gateway",
        "base_url": "https://llm-local.example.com/v1",
        "model": "papaia-chat",
        "location": "local",
    }
    if max_class is not None:
        backend["max_class"] = max_class
    control_plane.bundle["llm_models"][0]["backends"] = [backend]


def _error(response: httpx.Response) -> dict[str, Any]:
    body = response.json()
    assert body["ok"] is False, body
    return dict(body["error"])


async def _read_source(harness: Harness, data_class: str) -> None:
    for item in harness.control_plane.bundle["connectors"]:
        if item["id"] == "hr":
            for tool in item["tools"]:
                if tool["name"] == "list_staff":
                    tool["data_class"] = data_class
    harness.reload_bundle()
    served = await harness.rpc("data.call", {"connector": "hr", "tool": "list_staff", "args": {}})
    assert served.json()["ok"] is True, served.text
    assert (await harness.label()).data_class is DataClass(data_class)


async def _chat(harness: Harness, **extra: Any) -> httpx.Response:
    return await harness.rpc(
        "llm.chat",
        {
            "model": "default",
            "messages": [{"role": "user", "content": f"summarise {CANARY}"}],
            **extra,
        },
    )


def _audit(harness: Harness) -> list[dict[str, Any]]:
    recorder = harness.gateway.rpc.audit
    assert isinstance(recorder, MemoryAuditRecorder)
    return [e for e in recorder.events if e.get("catalog_id") == "studio.llm"]


def _prepare(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture, max_class: str | None
) -> None:
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"] = {"hr/list_staff": mcp_fixture.pins["list_staff"]}
    _bundle_route(control_plane, max_class)


@pytest.fixture
async def alone(control_plane: FakeControlPlane, mcp_fixture: McpFixture) -> AsyncIterator[Harness]:
    """Stand-alone Studio (no platform catalog); its backend says ``confidential``."""
    _prepare(control_plane, mcp_fixture, "confidential")
    h = build_harness(control_plane, mcp=mcp_fixture)
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()


@pytest.fixture
async def stacked(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture, tmp_path: Path
) -> AsyncIterator[Harness]:
    """The papaia stack: catalog ``papaia-chat`` internal, Studio's backend internal."""
    _prepare(control_plane, mcp_fixture, "internal")
    path = tmp_path / "services.json"
    path.write_bytes(_catalog("internal"))
    h = build_harness(
        control_plane, mcp=mcp_fixture, model_routes=ModelRoutes(ServicesReader(path))
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()


# ---------------------------------------------------------------------------
# First line: a backend class is read strictly (regression for the lenient parser)
# ---------------------------------------------------------------------------

#: ``None``: the field is left out.
UNKNOWN: dict[str, str | None] = {
    "bogus": "bogus",
    "empty": "",
    "wrong-case": "Confidential",
    "missing": None,
}


@pytest.mark.parametrize("case", sorted(UNKNOWN))
@respx.mock
async def test_an_unknown_backend_class_gives_no_route_stand_alone(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture, case: str
) -> None:
    """Before: ``bogus`` and ``""`` became professional_secret and took every class."""
    _prepare(control_plane, mcp_fixture, UNKNOWN[case])
    h = build_harness(control_plane, mcp=mcp_fixture)
    await h.gateway.state.poll_once()
    try:
        model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
        await h.login()
        await _read_source(h, "confidential")
        error = _error(await _chat(h))
        assert error["code"] == "data_class"
        assert "class_policy" in error["reason_codes"]
        assert model.call_count == 0
    finally:
        await h.client.aclose()


@pytest.mark.parametrize("case", sorted(UNKNOWN))
@respx.mock
async def test_an_unknown_backend_class_closes_the_route_in_the_stack(
    stacked: Harness, case: str
) -> None:
    """Even public data gets no model request; one audit row names the unknown class."""
    _bundle_route(stacked.control_plane, UNKNOWN[case])
    stacked.reload_bundle()
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await stacked.login()
    error = _error(await _chat(stacked))
    assert "class_policy" in error["reason_codes"]
    assert model.call_count == 0
    (row,) = _audit(stacked)
    assert row["data_class"] == "public"
    assert row["error_code"] == "class_policy.internal.unknown"


# ---------------------------------------------------------------------------
# Second line: the class header
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("label", ["public", "internal", "personal", "confidential"])
@respx.mock
async def test_every_model_request_carries_the_class_of_the_call(
    alone: Harness, label: str
) -> None:
    gateway = RecordedGateway("confidential")
    respx.post(LLM).mock(side_effect=gateway)
    await alone.login()
    if label != "public":
        await _read_source(alone, label)
    answer = await _chat(alone)
    assert answer.json()["ok"] is True, answer.text
    assert gateway.headers == [label]


@respx.mock
async def test_the_app_cannot_name_the_class(alone: Harness) -> None:
    """A class in the parameters is refused; the header is the frame label, nothing else."""
    gateway = RecordedGateway("confidential")
    respx.post(LLM).mock(side_effect=gateway)
    await alone.login()
    refused = _error(await _chat(alone, data_class="public"))
    assert refused["code"] == "invalid_params"
    await _read_source(alone, "personal")
    assert (await _chat(alone)).json()["ok"] is True
    assert gateway.headers == ["personal"]


@respx.mock
async def test_a_public_call_on_an_internal_route_is_answered_by_the_gateway(
    stacked: Harness,
) -> None:
    gateway = RecordedGateway("internal")
    respx.post(LLM).mock(side_effect=gateway)
    await stacked.login()
    answer = await _chat(stacked)
    assert answer.json()["ok"] is True, answer.text
    assert gateway.headers == ["public"]
    assert _audit(stacked) == []


# ---------------------------------------------------------------------------
# Refusals of the gateway, mapped by their code
# ---------------------------------------------------------------------------


@respx.mock
async def test_class_exceeded_is_a_class_policy_refusal_with_the_fixed_text(
    alone: Harness,
) -> None:
    """Studio's own catalog lets confidential data pass; the gateway's route is internal."""
    gateway = RecordedGateway("internal")
    respx.post(LLM).mock(side_effect=gateway)
    await alone.login()
    await _read_source(alone, "confidential")
    error = _error(await _chat(alone))
    assert error["code"] == "data_class"
    assert error["message_key"] == "policy.class_policy"
    assert error["reason_codes"] == ["class_policy", "class_exceeded"]
    assert gateway.headers == ["confidential"]
    (row,) = _audit(alone)
    assert row["result"] == "denied"
    assert row["effect"] == "send"
    assert row["object_ref"] == {"type": "model_alias", "id": "default"}
    assert row["data_class"] == "confidential"
    assert row["error_code"] == "class_exceeded"
    assert row["context"] == {"app": APP_ID}
    assert CANARY not in json.dumps(row)


@pytest.mark.parametrize(
    ("code", "expected", "retry"),
    [("invalid_data_class", "invalid_params", None), ("route_class_unknown", "unavailable", 5)],
)
@respx.mock
async def test_the_other_refusal_codes_get_their_named_error(
    alone: Harness, code: str, expected: str, retry: int | None
) -> None:
    respx.post(LLM).mock(return_value=_recorded(code))
    await alone.login()
    error = _error(await _chat(alone))
    assert error["code"] == expected
    assert error["message_key"] == f"gateway.{expected}"
    assert error["reason_codes"] == [code]
    assert error.get("retry_after") == retry
    (row,) = _audit(alone)
    assert row["result"] == "denied"
    assert row["error_code"] == code
    assert row["data_class"] == "public"


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
@respx.mock
async def test_a_status_without_a_code_keeps_todays_mapping(alone: Harness, status: int) -> None:
    respx.post(LLM).mock(return_value=httpx.Response(status, json={"error": {"code": str(status)}}))
    await alone.login()
    error = _error(await _chat(alone))
    assert error["code"] == "unavailable"
    assert error["reason_codes"] == ["unavailable"]
    assert error["retry_after"] == 5
    assert _audit(alone) == []


@respx.mock
async def test_an_unknown_code_keeps_todays_mapping(alone: Harness) -> None:
    respx.post(LLM).mock(
        return_value=httpx.Response(
            503,
            headers={"x-papaia-error-code": "platform_halt"},
            json={"error": {"code": "503", "message": "halted"}},
        )
    )
    await alone.login()
    error = _error(await _chat(alone))
    assert error["code"] == "unavailable"
    assert _audit(alone) == []


def test_the_fixed_text_of_class_policy_is_the_core_text() -> None:
    assert "policy.class_policy" in message_keys()
    assert message("policy.class_policy", "de") != message("unknown.key", "de")


# ---------------------------------------------------------------------------
# Reading the code of an answer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("code", ["class_exceeded", "invalid_data_class", "route_class_unknown"])
def test_the_recorded_answers_carry_their_code(code: str) -> None:
    assert gateway_refusal_code(_recorded(code)) == code


def test_the_code_is_read_from_header_then_body_then_error_code() -> None:
    provider = {"error": {"code": "class_exceeded"}}
    nested = {"error": {"code": "403", "provider_specific_fields": provider}}
    assert gateway_refusal_code(httpx.Response(403, json=nested)) == "class_exceeded"
    literal = {"error": {"code": "invalid_data_class"}}
    assert gateway_refusal_code(httpx.Response(400, json=literal)) == "invalid_data_class"
    header_wins = httpx.Response(
        503, headers={"x-papaia-error-code": "route_class_unknown"}, json=nested
    )
    assert gateway_refusal_code(header_wins) == "route_class_unknown"
    assert gateway_refusal_code(httpx.Response(403, content=b"not json")) is None
    assert gateway_refusal_code(httpx.Response(403, json=[1])) is None
    assert gateway_refusal_code(httpx.Response(403, json={"error": "class_exceeded"})) is None
    assert gateway_refusal_code(httpx.Response(403, json={"error": {"code": 403}})) is None
    wrong_case = httpx.Response(403, headers={"x-papaia-error-code": "Class_Exceeded"})
    assert gateway_refusal_code(wrong_case) is None


# ---------------------------------------------------------------------------
# The builder's model requests
# ---------------------------------------------------------------------------

BUILDER_URL = "https://llm-local.example.com/v1/chat/completions"


@respx.mock
async def test_the_builder_sends_its_context_class() -> None:
    gateway = RecordedGateway("internal")
    route = respx.post(BUILDER_URL).mock(side_effect=gateway)
    async with httpx.AsyncClient() as http:
        service = BuilderService(http, BuilderSettings(url=BUILDER_URL))
        backend = Backend(BUILDER_URL, "papaia-chat")
        completion = await service.complete([{"role": "user", "content": "hi"}], backend=backend)
    assert completion.text == "ok"
    assert route.call_count == 1
    assert gateway.headers == [BUILDER_CONTEXT_CLASS.value]


@pytest.mark.parametrize("code", ["class_exceeded", "invalid_data_class", "route_class_unknown"])
@respx.mock
async def test_a_refused_builder_request_is_not_retried_in_another_format(code: str) -> None:
    """400 is also how a backend refuses a ``response_format``; a refusal code is not that."""
    route = respx.post(BUILDER_URL).mock(return_value=_recorded(code))
    schema = ("proposal", {"type": "object"}, True)
    async with httpx.AsyncClient() as http:
        service = BuilderService(http, BuilderSettings(url=BUILDER_URL))
        backend = Backend(BUILDER_URL, "papaia-chat")
        with pytest.raises(BuilderError, match=code):
            await service.complete(
                [{"role": "user", "content": "hi"}], backend=backend, schema=schema
            )
    assert route.call_count == 1
