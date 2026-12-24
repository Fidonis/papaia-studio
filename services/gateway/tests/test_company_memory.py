"""An app's model request asks for what the company keeps only when its manifest says so
(ADR-0088); the class of the request stays the label of the frame."""

from __future__ import annotations

import httpx
import pytest
import respx
from gateway_testkit import RELEASE_ID, SLUG, TENANT, FakeControlPlane, Harness, build_harness

from papaia_studio_gateway.builder import Backend, BuilderService, BuilderSettings
from papaia_studio_gateway.llm import DATA_CLASS_HEADER, MEMORY_HEADER

ANSWER = {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}


async def _harness(control_plane: FakeControlPlane, *, on: bool) -> Harness:
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    permissions = release["manifest"]["spec"]["permissions"]
    release["manifest"]["spec"]["permissions"] = [
        {**p, "company_memory": True} if on and p["kind"] == "llm" else p
        for p in permissions
        if not (on and p["kind"] == "egress")
    ]
    harness = build_harness(control_plane)
    await harness.gateway.state.poll_once()
    return harness


@pytest.mark.parametrize("on", [True, False])
@respx.mock(assert_all_called=False)
async def test_the_header_follows_the_manifest_and_not_the_call(
    respx_mock: respx.MockRouter, control_plane: FakeControlPlane, on: bool
) -> None:
    route = respx_mock.post(url__regex=r".*/chat/completions").mock(
        return_value=httpx.Response(200, json=ANSWER)
    )
    harness = await _harness(control_plane, on=on)
    await harness.login()
    params = {"model": "default", "messages": [{"role": "user", "content": "x"}]}
    served = await harness.rpc("llm.chat", params)
    assert served.json()["ok"] is True, served.text
    asked = await harness.rpc("llm.chat", {**params, "company_memory": True})
    assert asked.json()["ok"] is False
    assert route.call_count == 1
    headers = route.calls.last.request.headers
    assert headers.get(MEMORY_HEADER) == ("company" if on else None)
    assert headers[DATA_CLASS_HEADER] == (await harness.label()).data_class.value
    await harness.client.aclose()


@respx.mock
async def test_the_builder_never_asks() -> None:
    url = "https://llm-local.example.com/v1/chat/completions"
    route = respx.post(url).mock(return_value=httpx.Response(200, json=ANSWER))
    async with httpx.AsyncClient() as http:
        service = BuilderService(http, BuilderSettings(url=url))
        await service.complete(
            [{"role": "user", "content": "hi"}], backend=Backend(url, "papaia-chat")
        )
    assert MEMORY_HEADER not in route.calls.last.request.headers
