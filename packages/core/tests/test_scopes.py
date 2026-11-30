"""Canonical scope grammar."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_core.manifest import Access, EgressChannel, ExportFormat
from papaia_studio_core.scopes import (
    Scope,
    ScopeError,
    ScopeKind,
    format_scope,
    format_scopes,
    parse_scope,
    parse_scopes,
    scopes_from_manifest,
)


@pytest.mark.parametrize(
    "text",
    [
        "tool:paperless/search_documents:read",
        "tool:crm/update_customer:write",
        "tool:a.b/c-d:delete",
        "view:open-orders",
        "llm:default",
        "llm:default:data",
        "store:requests",
        "export:xlsx",
        "egress:workflow/n8n:purchase-approval",
        "egress:mail/team.lead",
    ],
)
def test_round_trip(text: str) -> None:
    scope = parse_scope(text)
    assert format_scope(scope) == text
    assert str(scope) == text


@pytest.mark.parametrize(
    "text",
    [
        "",
        "tool",
        "tool:paperless/search",  # no access
        "tool:paperless/search:admin",
        "tool:paperless:read",  # no tool
        "tool:/x:read",
        "tool:paper less/x:read",
        "view:a/b",
        "view:",
        "view:open:x",
        "llm:default:all",
        "llm:a:b:c",
        "store:Requests",  # store tables are SQL identifiers
        "store:t:x",
        "export:docx",
        "egress:fax/x",
        "egress:workflow",
        "egress:workflow/",
        "unknown:x",
        "x" * 400,
    ],
)
def test_rejects_non_canonical(text: str) -> None:
    with pytest.raises(ScopeError):
        parse_scope(text)


def test_accessors() -> None:
    tool = Scope.tool("crm", "update_customer", "write")
    assert tool.connector == "crm"
    assert tool.tool_name == "update_customer"
    assert tool.access is Access.WRITE
    assert tool.is_mutating
    assert not tool.with_data
    assert tool.channel is None and tool.target is None

    egress = Scope.egress(EgressChannel.WORKFLOW, "n8n:x")
    assert egress.channel is EgressChannel.WORKFLOW
    assert egress.target == "n8n:x"
    assert egress.connector is None and egress.access is None and egress.tool_name is None

    llm = Scope.llm("default", with_data=True)
    assert llm.with_data and not llm.is_mutating
    assert Scope.export(ExportFormat.CSV).kind is ScopeKind.EXPORT
    assert Scope.view("v").resource == "v"
    assert Scope.store("t").resource == "t"


def test_constructor_validates() -> None:
    with pytest.raises(ScopeError):
        Scope(ScopeKind.VIEW, "v", "data")
    with pytest.raises(ScopeError):
        Scope("view", "v")  # type: ignore[arg-type]


def test_token_claim_helpers() -> None:
    scopes = parse_scopes("view:b  llm:a\ttool:c/d:read")
    assert format_scopes(scopes) == "llm:a tool:c/d:read view:b"
    assert parse_scopes("") == frozenset()


def test_scopes_from_manifest(make_manifest: Any) -> None:
    manifest = make_manifest(
        [
            {
                "kind": "tool",
                "connector": "paperless",
                "tools": ["search_documents", "get_document"],
            },
            {"kind": "view", "view": "open-orders"},
            {"kind": "llm", "models": ["default"], "with_data": True},
            {"kind": "llm", "models": ["local"]},
            {"kind": "store", "tables": ["requests"]},
            {"kind": "export", "formats": ["csv", "pdf"]},
            {"kind": "egress", "channel": "workflow", "targets": ["n8n:approve"]},
        ],
        spec={
            "store": {
                "tables": [{"name": "requests", "columns": [{"name": "title", "type": "text"}]}]
            }
        },
    )
    assert {str(s) for s in scopes_from_manifest(manifest)} == {
        "tool:paperless/search_documents:read",
        "tool:paperless/get_document:read",
        "view:open-orders",
        "llm:default",
        "llm:default:data",
        "llm:local",
        "store:requests",
        "export:csv",
        "export:pdf",
        "egress:workflow/n8n:approve",
    }
