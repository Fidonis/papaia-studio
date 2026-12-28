"""RPC tests for data views, LLM routing and budgets, and exports."""

from __future__ import annotations

import io
import json
from typing import Any

import httpx
import httpx2
import pytest
import respx
from gateway_testkit import (
    MCP_URL,
    TENANT,
    Harness,
    McpFixture,
    core_error,
    default_identity,
)
from openpyxl import load_workbook
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.mcp_client import (
    DownstreamDeniedError,
    McpConnectorClient,
    McpError,
    RowLimitError,
)

HR_API = "https://hr.example.com/api"
LLM_EU = "https://llm-eu.example.com/v1/chat/completions"
LLM_LOCAL = "https://llm-local.example.com/v1/chat/completions"


def _completion(content: str = "Hello") -> dict[str, Any]:
    return {
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


@respx.mock
async def test_view_binds_claim_parameter(harness: Harness) -> None:
    route = respx.get(f"{HR_API}/orders").mock(
        return_value=httpx.Response(200, json=[{"id": 1, "region": "north"}])
    )
    await harness.login()
    response = await harness.rpc("data.view", {"view": "open-orders", "params": {}})
    assert response.json()["result"] == {
        "columns": ["id", "region"],
        "rows": [{"id": 1, "region": "north"}],
        "truncated": False,
    }
    assert route.calls.last.request.url.params["region"] == "north"


@respx.mock
async def test_view_bound_parameter_cannot_be_overridden(harness: Harness) -> None:
    respx.get(f"{HR_API}/orders").mock(return_value=httpx.Response(200, json=[]))
    await harness.login()
    response = await harness.rpc(
        "data.view", {"view": "open-orders", "params": {"region": "south"}}
    )
    assert response.json()["error"]["code"] == "constraint"


@respx.mock
async def test_view_rejects_undeclared_parameters(harness: Harness) -> None:
    respx.get(f"{HR_API}/orders").mock(return_value=httpx.Response(200, json=[]))
    await harness.login()
    response = await harness.rpc("data.view", {"view": "open-orders", "params": {"sql": "1=1"}})
    assert response.json()["error"]["code"] == "invalid_params"


@respx.mock
async def test_k_min_suppresses_small_groups(harness: Harness) -> None:
    respx.get(f"{HR_API}/absence").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"team": "a", "n": 12, "days": 30},
                {"team": "b", "n": 4, "days": 9},
                {"team": "c", "n": 5, "days": 11},
            ],
        )
    )
    await harness.login()
    response = await harness.rpc("data.view", {"view": "absence-stats", "params": {}})
    result = response.json()["result"]
    assert [r["team"] for r in result["rows"]] == ["a", "c"]
    # Said for every such view: the mark does not tell that a group is missing here.
    assert result["meta"] == {"small_groups_hidden": True}
    assert (await harness.label()).data_class is DataClass.EMPLOYEE


@respx.mock
async def test_aggregating_view_without_group_size_fails_closed(harness: Harness) -> None:
    respx.get(f"{HR_API}/absence").mock(
        return_value=httpx.Response(200, json=[{"team": "a", "days": 30}])
    )
    await harness.login()
    response = await harness.rpc("data.view", {"view": "absence-stats", "params": {}})
    assert response.json()["error"]["code"] == "unavailable"


async def test_employee_data_only_through_aggregating_views(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("data.view", {"view": "staff-list", "params": {}})
    assert core_error(response) == {"code": "data_class", "message_key": "policy.class_policy"}


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------


async def _set_context(harness: Harness, data_class: DataClass) -> None:
    await harness.raise_label(data_class)


@respx.mock
async def test_llm_routes_internal_data_to_eu_backend(harness: Harness) -> None:
    eu = respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    local = respx.post(LLM_LOCAL).mock(return_value=httpx.Response(200, json=_completion()))
    await harness.login()
    await _set_context(harness, DataClass.INTERNAL)
    response = await harness.rpc(
        "llm.chat", {"model": "default", "messages": [{"role": "user", "content": "Hi"}]}
    )
    assert response.json()["result"] == {
        "message": {"role": "assistant", "content": "Hello"},
        "model": "default",
        "finish_reason": "stop",
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }
    assert eu.called and not local.called
    sent = json.loads(eu.calls.last.request.content)
    assert sent["messages"][0] == {"role": "system", "content": "You are a careful assistant."}
    assert sent["model"] == "big"


@respx.mock
async def test_llm_special_class_routes_local_only(harness: Harness) -> None:
    eu = respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    local = respx.post(LLM_LOCAL).mock(return_value=httpx.Response(200, json=_completion("lokal")))
    await harness.login()
    await _set_context(harness, DataClass.SPECIAL)
    response = await harness.rpc(
        "llm.chat", {"model": "default", "messages": [{"role": "user", "content": "Summarise"}]}
    )
    assert response.json()["result"]["message"]["content"] == "lokal"
    assert local.called and not eu.called
    detail = [r for r in harness.sink.access() if r.get("scope") == "llm:default:data"]
    assert "route_llm_local_only" in detail[-1]["obligations"]


@respx.mock
async def test_llm_special_class_denied_without_local_backend(harness: Harness) -> None:
    harness.control_plane.bundle["llm_models"][0]["backends"].pop()  # drop the local one
    eu = respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    await harness.login()
    await _set_context(harness, DataClass.SPECIAL)
    response = await harness.rpc(
        "llm.chat", {"model": "default", "messages": [{"role": "user", "content": "x"}]}
    )
    assert response.json()["error"]["code"] == "data_class"
    assert not eu.called


@respx.mock
async def test_llm_without_data_permission_refuses_after_data_was_served(
    harness: Harness,
) -> None:
    eu = respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    await harness.login()
    ok = await harness.rpc(
        "llm.chat", {"model": "plain", "messages": [{"role": "user", "content": "x"}]}
    )
    assert ok.json()["ok"] is True
    await _set_context(harness, DataClass.INTERNAL)
    denied = await harness.rpc(
        "llm.chat", {"model": "plain", "messages": [{"role": "user", "content": "x"}]}
    )
    assert denied.json()["error"]["code"] == "data_class"
    assert eu.call_count == 1


@respx.mock
async def test_llm_budget_exhaustion_is_quota_exceeded(harness: Harness) -> None:
    harness.control_plane.bundle["budgets"] = {"app_monthly_tokens": 15}
    respx.post(LLM_EU).mock(return_value=httpx.Response(200, json=_completion()))
    await harness.login()
    await _set_context(harness, DataClass.INTERNAL)
    params = {"model": "default", "messages": [{"role": "user", "content": "x"}]}
    assert (await harness.rpc("llm.chat", params)).json()["ok"] is True  # 10 tokens used
    assert (await harness.rpc("llm.chat", params)).json()["ok"] is True  # 20 tokens used
    response = await harness.rpc("llm.chat", params)
    assert core_error(response) == {
        "code": "quota_exceeded",
        "message_key": "gateway.quota_exceeded",
    }


@respx.mock
async def test_llm_backend_failure_is_unavailable(harness: Harness) -> None:
    respx.post(LLM_EU).mock(return_value=httpx.Response(500))
    await harness.login()
    await _set_context(harness, DataClass.INTERNAL)
    response = await harness.rpc(
        "llm.chat", {"model": "default", "messages": [{"role": "user", "content": "x"}]}
    )
    assert response.json()["error"]["code"] == "unavailable"


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------


async def test_export_rows_escapes_formulas_and_is_one_time(harness: Harness) -> None:
    await harness.login()
    await _set_context(harness, DataClass.INTERNAL)
    response = await harness.rpc(
        "export.create",
        {
            "format": "xlsx",
            "rows": [
                {"name": '=HYPERLINK("https://evil.example","x")', "amount": 12},
                {"name": "@SUM(A1)", "amount": -3},
            ],
            "filename": "Q3: report*?",
            "meta": {"title": "Q3", "fields": {"Owner": "+cmd"}},
        },
    )
    result = response.json()["result"]
    assert result["filename"].endswith(".xlsx")
    assert ":" not in result["filename"] and "*" not in result["filename"]
    assert result["format"] == "xlsx"
    download = await harness.client.get(result["download_url"])
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]
    workbook = load_workbook(io.BytesIO(download.content))
    sheet = workbook["Data"]
    assert sheet["A2"].value == '\'=HYPERLINK("https://evil.example","x")'
    assert sheet["A2"].data_type == "s"
    assert sheet["A3"].value == "'@SUM(A1)"
    assert sheet["B3"].value == -3
    about = {row[0].value: row[1].value for row in workbook["About this export"].iter_rows()}
    assert about["Owner"] == "'+cmd"
    assert about["Data class"] == "internal"
    again = await harness.client.get(result["download_url"])
    assert again.status_code == 404


async def test_export_download_is_bound_to_the_session(harness: Harness) -> None:
    await harness.login()
    await _set_context(harness, DataClass.INTERNAL)
    response = await harness.rpc("export.create", {"format": "csv", "rows": [{"a": "=1"}]})
    url = response.json()["result"]["download_url"]
    await harness.login(default_identity(sub="u-bob"))  # another session in the same client
    assert (await harness.client.get(url)).status_code == 404


async def test_export_of_aggregate_only_class_is_denied(harness: Harness) -> None:
    await harness.login()
    await _set_context(harness, DataClass.EMPLOYEE)
    response = await harness.rpc("export.create", {"format": "csv", "rows": [{"a": 1}]})
    assert response.json()["error"]["code"] == "data_class"


async def test_export_filename_with_path_is_rejected(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc(
        "export.create", {"format": "csv", "rows": [{"a": 1}], "filename": "../etc/x"}
    )
    assert response.json()["error"]["code"] == "invalid_params"


async def test_export_needs_exactly_one_source(harness: Harness) -> None:
    await harness.login()
    response = await harness.rpc("export.create", {"format": "csv"})
    assert response.json()["error"]["code"] == "invalid_params"


async def test_access_log_has_no_identities_or_arguments(harness: Harness) -> None:
    await harness.login()
    await harness.rpc(
        "data.call", {"connector": "docs", "tool": "search_documents", "args": {"query": "secret"}}
    )
    harness.gateway.access_log.flush(force=True)
    text = json.dumps(harness.sink.records)
    assert "u-alice" not in text
    assert "Alice" not in text
    assert "secret" not in text
    aggregate = [r for r in harness.sink.access() if r.get("aggregate") == "minute"]
    assert aggregate and aggregate[0]["scope"] == "tool:docs/search_documents:read"
    assert aggregate[0]["tenant"] == TENANT


async def test_max_rows_applies_to_json_text_and_fails_closed_otherwise(
    mcp_fixture: McpFixture,
) -> None:
    """An unstructured result must not bypass the manifest's max_rows constraint."""
    client = McpConnectorClient(mcp_fixture.factory)

    async def call(tool: str, args: dict[str, Any], max_rows: int | None) -> Any:
        return await client.call(
            url=MCP_URL,
            headers={},
            timeout_seconds=10,
            tool=tool,
            arguments=args,
            pinned_hash=mcp_fixture.pins[tool],
            max_rows=max_rows,
        )

    truncated = await call("search_text", {"query": "q"}, 3)
    rows = json.loads(truncated.payload["content"][0]["text"])
    assert [r["id"] for r in rows] == [0, 1, 2]
    assert truncated.payload["truncated"] is True
    assert "truncated" not in (await call("search_text", {"query": "q"}, 10)).payload
    unlimited = await call("search_text", {"query": "q"}, None)
    assert len(json.loads(unlimited.payload["content"][0]["text"])) == 10
    with pytest.raises(RowLimitError):
        await call("describe", {}, 3)
    assert (await call("describe", {}, None)).payload["content"][0]["text"].startswith("ten")


async def test_an_http_refusal_of_the_source_is_a_downstream_denial() -> None:
    """A source answering 401/403 refuses the person; the SDK hides the status, the client not."""

    async def answer(request: Request) -> JSONResponse:
        status = int(request.headers.get("x-status", "403"))
        return JSONResponse({"error": "no_mapped_roles"}, status_code=status)

    app = Starlette(routes=[Route("/mcp", answer, methods=["GET", "POST", "DELETE"])])

    def factory(headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), headers=headers, timeout=timeout
        )

    client = McpConnectorClient(factory)

    async def call(status: str) -> None:
        await client.call(
            url="http://source/mcp",
            headers={"x-status": status},
            timeout_seconds=5,
            tool="get_collection_info",
            arguments={},
            pinned_hash="sha256:" + "0" * 64,
            max_rows=None,
        )

    for status in ("401", "403"):
        with pytest.raises(DownstreamDeniedError):
            await call(status)
    # Any other failure stays a connector failure ("unavailable").
    with pytest.raises(McpError):
        await call("500")


# ---------------------------------------------------------------------------
# Origin of a connection (ADR-0094)
# ---------------------------------------------------------------------------


async def test_a_tool_call_names_the_origin_of_its_connection(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client trusts the platform's own CA only for connections of the platform."""
    seen: list[dict[str, Any]] = []
    call = harness.gateway.rpc._mcp.call  # noqa: SLF001 - the seam under test

    async def spy(**options: Any) -> Any:
        seen.append(options)
        return await call(**options)

    monkeypatch.setattr(harness.gateway.rpc._mcp, "call", spy)  # noqa: SLF001
    await harness.login()
    params = {"connector": "docs", "tool": "search_documents", "args": {"query": "x"}}
    assert (await harness.rpc("data.call", params)).json()["ok"] is True
    assert [options["origin"] for options in seen] == [None]
