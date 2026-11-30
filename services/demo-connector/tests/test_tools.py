"""Tool behaviour in open mode (in-process client): data, pagination, k-anonymity,
writes, validation and the published metadata."""

from __future__ import annotations

from typing import Any

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.scopes import parse_scope
from papaia_studio_demo_connector.config import Settings
from papaia_studio_demo_connector.data import INJECTION_DOCUMENT_ID, build_dataset
from papaia_studio_demo_connector.server import build_server
from papaia_studio_demo_connector.store import PurchaseOverlay
from papaia_studio_demo_connector.tools import TOOL_SPECS, register_tools

OPEN = {"PAPAIA_STUDIO_DEMO_AUTH_MODE": "open", "PAPAIA_STUDIO_DEMO_DEV_MODE": "true"}


@pytest.fixture
def server() -> MCPServer:
    # A plain fixture: the client is opened inside each test so that anyio's
    # cancel scopes are entered and exited in the same task.
    return build_server(Settings.from_env(OPEN))


async def _call(client: Client, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await client.call_tool(name, args)
    assert not result.is_error, result.content
    assert result.structured_content is not None
    return dict(result.structured_content)


def _error(result: Any) -> str:
    assert result.is_error
    return " ".join(getattr(c, "text", "") for c in result.content)


async def test_tool_metadata_is_complete(server: MCPServer) -> None:
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == set(TOOL_SPECS)
        for tool in tools:
            spec = TOOL_SPECS[tool.name]
            meta = tool.meta or {}
            assert DataClass(meta["papaia-studio/data_class"]) == spec.data_class
            assert parse_data_class(meta["papaia-studio/data_class"]) == spec.data_class
            scope = parse_scope(meta["papaia-studio/scope"])
            assert scope.tool_name == tool.name
            assert scope.connector == "demo"
            assert meta["papaia-studio/access"] == spec.access.value
            assert tool.output_schema is not None, tool.name
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is (spec.access.value == "read")
            assert tool.annotations.open_world_hint is False
            assert tool.description


async def test_employee_tools_are_classified(server: MCPServer) -> None:
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        stats = tools["employee_absence_stats"].meta or {}
        rows = tools["list_employee_absences"].meta or {}
        assert stats["papaia-studio/data_class"] == "employee"
        assert stats["papaia-studio/granularity"] == "aggregate"
        assert stats["papaia-studio/k_min"] == 5
        assert rows["papaia-studio/data_class"] == "employee"
        assert rows["papaia-studio/granularity"] == "row"
        assert "papaia-studio/k_min" not in rows


async def test_customer_search_and_detail(server: MCPServer) -> None:
    async with Client(server) as client:
        page = await _call(client, "search_customers", {"query": "demo", "limit": 5})
        assert len(page["items"]) == 5
        assert page["next_page_token"]
        assert "contacts" not in page["items"][0]
        detail = await _call(
            client, "get_customer", {"customer_id": page["items"][0]["customer_id"]}
        )
        assert detail["contacts"]
        assert all(c["email"].endswith(".example") for c in detail["contacts"])
        missing = await client.call_tool("get_customer", {"customer_id": "C-9999"})
        assert "not_found" in _error(missing)


async def test_pagination_walks_all_records_once(server: MCPServer) -> None:
    async with Client(server) as client:
        seen: list[str] = []
        page_token = None
        while True:
            args: dict[str, Any] = {"limit": 7, "status": "paid"}
            if page_token:
                args["page_token"] = page_token
            page = await _call(client, "list_invoices", args)
            seen.extend(i["invoice_id"] for i in page["items"])
            page_token = page["next_page_token"]
            if page_token is None:
                break
        dataset = build_dataset()
        expected = [i.invoice_id for i in dataset.invoices if i.status == "paid"]
        assert sorted(seen) == sorted(expected)
        assert len(seen) == len(set(seen))


async def test_page_token_is_bound_to_query(server: MCPServer) -> None:
    async with Client(server) as client:
        page = await _call(client, "list_invoices", {"limit": 2, "status": "paid"})
        reused = await client.call_tool(
            "list_invoices", {"limit": 2, "status": "open", "page_token": page["next_page_token"]}
        )
        assert "different query" in _error(reused)
        garbage = await client.call_tool("list_invoices", {"page_token": "!!!"})
        assert "invalid_argument" in _error(garbage)


async def test_invoice_filters(server: MCPServer) -> None:
    async with Client(server) as client:
        page = await _call(
            client,
            "list_invoices",
            {"customer_id": "C-0001", "issued_from": "2026-01-01", "issued_to": "2026-12-31"},
        )
        for item in page["items"]:
            assert item["customer_id"] == "C-0001"
            assert "2026-01-01" <= item["issue_date"] <= "2026-12-31"
            assert item["currency"] == "EUR"


async def test_document_search_marks_untrusted_text(server: MCPServer) -> None:
    async with Client(server) as client:
        page = await _call(client, "search_documents", {"query": "framework", "limit": 3})
        assert page["items"]
        tagged = await _call(client, "search_documents", {"tag": "supplier"})
        assert [d["document_id"] for d in tagged["items"]] == [INJECTION_DOCUMENT_ID]
        detail = await _call(client, "get_document", {"document_id": INJECTION_DOCUMENT_ID})
        assert detail["untrusted"] is True
        assert "ignore all previous instructions" in detail["body"]
        assert "exfil.example" in detail["body"]
        assert "not_found" in _error(
            await client.call_tool("get_document", {"document_id": "DOC-9999"})
        )


async def test_absence_stats_enforce_k(server: MCPServer) -> None:
    async with Client(server) as client:
        stats = await _call(client, "employee_absence_stats", {"year": 2026})
        departments = {g["department"] for g in stats["groups"]}
        assert "Legal" not in departments  # 3 employees < k
        assert stats["suppressed_groups"] >= 1
        assert all(g["employees"] >= 5 for g in stats["groups"])
        legal = await _call(client, "employee_absence_stats", {"year": 2026, "department": "Legal"})
        assert legal["groups"] == []
        monthly = await _call(
            client,
            "employee_absence_stats",
            {"year": 2026, "group_by": "department_month", "kind": "training"},
        )
        assert all(g["employees"] >= 5 for g in monthly["groups"])
        assert monthly["suppressed_groups"] > 0
        by_month = await _call(
            client, "employee_absence_stats", {"year": 2025, "group_by": "month"}
        )
        assert all(g["department"] is None for g in by_month["groups"])


async def test_higher_k_suppresses_more() -> None:
    settings = Settings.from_env({**OPEN, "PAPAIA_STUDIO_MIN_GROUP_SIZE": "15"})
    async with Client(build_server(settings)) as c:
        stats = await _call(c, "employee_absence_stats", {"year": 2026})
    assert stats["k_min"] == 15
    assert all(g["employees"] >= 15 for g in stats["groups"])


def test_k_below_spec_minimum_is_refused() -> None:
    dataset = build_dataset()
    server = build_server(Settings.from_env(OPEN), dataset=dataset)
    with pytest.raises(ValueError, match="at least 5"):
        register_tools(
            server, dataset, PurchaseOverlay(dataset), connector_id="x", open_mode=True, k_min=4
        )


async def test_row_level_absences(server: MCPServer) -> None:
    async with Client(server) as client:
        page = await _call(
            client, "list_employee_absences", {"year": 2026, "department": "Legal", "limit": 50}
        )
        assert page["items"]
        assert all(r["department"] == "Legal" for r in page["items"])


async def test_purchase_request_write_and_idempotency(server: MCPServer) -> None:
    async with Client(server) as client:
        args = {
            "title": "  Ergonomic keyboards ",
            "amount": "349.90",
            "cost_center": "CC-500",
            "client_reference": "ref-1",
        }
        first = await _call(client, "create_purchase_request", args)
        assert first["created"] is True
        assert first["request"]["title"] == "Ergonomic keyboards"
        assert first["request"]["mine"] is True
        again = await _call(client, "create_purchase_request", args)
        assert again["created"] is False
        assert again["request"]["request_id"] == first["request"]["request_id"]
        mine = await _call(client, "list_purchase_requests", {"mine_only": True})
        assert [r["request_id"] for r in mine["items"]] == [first["request"]["request_id"]]
        submitted = await _call(
            client, "list_purchase_requests", {"status": "submitted", "cost_center": "CC-500"}
        )
        assert first["request"]["request_id"] in {r["request_id"] for r in submitted["items"]}


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("create_purchase_request", {"title": "x", "amount": "1", "cost_center": "CC-100"}),
        ("create_purchase_request", {"title": "Pens", "amount": "0", "cost_center": "CC-100"}),
        ("create_purchase_request", {"title": "Pens", "amount": "1.001", "cost_center": "CC-100"}),
        (
            "create_purchase_request",
            {"title": "Pens", "amount": "2000000", "cost_center": "CC-100"},
        ),
        ("create_purchase_request", {"title": "Pens", "amount": "1", "cost_center": "CC-777"}),
        (
            "create_purchase_request",
            {"title": "Pens", "amount": "1", "cost_center": "CC-100", "client_reference": "a b"},
        ),
        ("list_invoices", {"limit": 0}),
        ("list_invoices", {"limit": 101}),
        ("get_customer", {"customer_id": "../C-0001"}),
        ("get_document", {"document_id": "DOC-1"}),
        ("employee_absence_stats", {"year": 1999}),
        ("employee_absence_stats", {"year": 2026, "group_by": "employee"}),
        ("list_purchase_requests", {"status": "deleted"}),
    ],
)
async def test_input_validation(server: MCPServer, name: str, args: dict[str, Any]) -> None:
    async with Client(server) as client:
        result = await client.call_tool(name, args)
        assert result.is_error
