"""End-to-end token enforcement over Streamable HTTP (threat model 4.6, IAM-07)."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_demo_connector.tools import TOOL_SPECS

# Minimal valid arguments per tool, so that only authorization can fail.
ARGS: dict[str, dict[str, Any]] = {
    "search_customers": {},
    "get_customer": {"customer_id": "C-0001"},
    "list_invoices": {},
    "search_documents": {},
    "get_document": {"document_id": "DOC-0001"},
    "list_purchase_requests": {},
    "create_purchase_request": {"title": "Pens", "amount": "9.99", "cost_center": "CC-100"},
    "employee_absence_stats": {"year": 2026},
    "list_employee_absences": {"year": 2026},
}


def _text(result: Any) -> str:
    return " ".join(getattr(c, "text", "") for c in result.content)


def test_every_tool_has_test_arguments() -> None:
    assert set(ARGS) == set(TOOL_SPECS)


async def test_request_without_token_is_401(open_http: Any) -> None:
    async with open_http() as http:
        response = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert response.status_code == 401
    assert "resource_metadata" in response.headers["www-authenticate"]


async def test_health_needs_no_token(open_http: Any) -> None:
    async with open_http() as http:
        response = await http.get("/healthz")
    assert response.status_code == 200


async def test_discovery_with_unbound_token(connect: Any, mint: Any) -> None:
    token = mint(drop=("ty_app", "ty_ver", "act"))
    async with connect(token) as session:
        tools = await session.list_tools()
    assert {t.name for t in tools.tools} == set(TOOL_SPECS)


@pytest.mark.parametrize("name", sorted(TOOL_SPECS))
async def test_each_tool_requires_its_scope(connect: Any, mint: Any, name: str) -> None:
    spec = TOOL_SPECS[name]
    async with connect(mint(scopes=[])) as session:
        denied = await session.call_tool(name, ARGS[name])
    assert denied.is_error
    assert "denied: scope not granted" in _text(denied)

    async with connect(mint(scopes=[spec.scope("demo")])) as session:
        allowed = await session.call_tool(name, ARGS[name])
    assert not allowed.is_error, _text(allowed)
    assert allowed.structured_content is not None


@pytest.mark.parametrize(
    "scope",
    [
        "tool:demo/get_customer:write",  # wrong access mode
        "tool:other/get_customer:read",  # other connector
        "tool:demo/get_customer",  # not canonical
        "tool:demo/search_customers:read",  # other tool
        "tool:demo/*:read",
    ],
)
async def test_near_miss_scopes_do_not_grant(connect: Any, mint: Any, scope: str) -> None:
    async with connect(mint(scopes=[scope])) as session:
        result = await session.call_tool("get_customer", {"customer_id": "C-0001"})
    assert result.is_error


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"drop": ("ty_app",)}, "not bound to an app release"),
        ({"drop": ("ty_ver",)}, "not bound to an app release"),
        ({"ty_app": ""}, "not bound to an app release"),
        ({"drop": ("act",)}, "actor does not match"),
        ({"act": {"sub": "app:other@7"}}, "actor does not match"),
        ({"act": "app:purchase-requests@7"}, "actor does not match"),
    ],
)
async def test_app_binding_is_required_for_calls(
    connect: Any, mint: Any, overrides: dict[str, Any], message: str
) -> None:
    token = mint(scopes=["tool:demo/get_customer:read"], **overrides)
    async with connect(token) as session:
        result = await session.call_tool("get_customer", {"customer_id": "C-0001"})
    assert result.is_error
    assert message in _text(result)


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "paperless"},
        {"aud": ["demo", "paperless"]},
        {"iss": "https://evil.example"},
        {"exp": 1},
    ],
)
async def test_invalid_tokens_are_rejected_at_transport(
    open_http: Any, mint: Any, overrides: dict[str, Any]
) -> None:
    token = mint(scopes=["tool:demo/get_customer:read"], **overrides)
    async with open_http() as http:
        response = await http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 401
