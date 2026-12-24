"""The switches for builder clients at the tools: for all of a tenant and for one program."""

from __future__ import annotations

from typing import Any

import pytest
import respx
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError

from papaia_studio_builder_mcp.auth import BUILDER_CLIENTS_CLAIM, CEILING_CLAIM, LOCALE_CLAIM
from papaia_studio_builder_mcp.server import build_server
from papaia_studio_builder_mcp.service import BuilderService
from papaia_studio_core.messages import message

DRAFT = {"app": "purchase-requests", "draft_id": "main"}
READING: dict[str, dict[str, Any]] = {
    "find_apps": {"purpose": "approve purchases"},
    "list_my_apps": {"which": "recent"},
    "list_my_tasks": {},
}
BUILDING: dict[str, dict[str, Any]] = {
    "list_templates": {},
    "get_manifest_schema": {},
    "get_build_rules": {},
    "create_draft": {"template": "starter", "slug": "brand-new"},
    "read_file": {**DRAFT, "path": "app.js"},
    "apply_patch": {**DRAFT, "patch": "x", "message": "m"},
    "run_check": DRAFT,
    "request_publish": DRAFT,
    "describe_access": {},
    "check_access": {"resources": [], "right": "read"},
}


async def _call(service: BuilderService, tool: str, args: Any, client: str, **claims: Any) -> Any:
    server = build_server(service, token_verifier=None, auth=None)
    caller = AccessToken(
        token="incoming",
        client_id=client,
        scopes=[],
        subject="user-1",
        claims={CEILING_CLAIM: "internal", **claims},
    )
    reset = auth_context_var.set(AuthenticatedUser(caller))
    try:
        return await server.call_tool(tool, args)
    finally:
        auth_context_var.reset(reset)


async def test_every_tool_is_named_here(service: BuilderService) -> None:
    server = build_server(service, token_verifier=None, auth=None)
    assert {t.name for t in await server.list_tools()} == {*READING, *BUILDING}


@pytest.mark.parametrize("locale", ["de", "en"])
@pytest.mark.parametrize(
    ("claim", "key"),
    [
        ("off", "off"),
        ("client_off", "client_off"),
        ("unknown", "unknown"),
        (None, "unknown"),
        ("yes", "unknown"),
        (1, "unknown"),
    ],
)
async def test_a_chat_client_gets_the_reason_from_every_tool(
    service: BuilderService, router: respx.MockRouter, claim: Any, key: str, locale: str
) -> None:
    claims = {BUILDER_CLIENTS_CLAIM: claim, LOCALE_CLAIM: locale}
    for tool, args in {**READING, **BUILDING}.items():
        with pytest.raises(ToolError) as caught:
            await _call(service, tool, args, "papaia-studio-builder", **claims)
        assert message(f"builder_clients.{key}", locale) in str(caught.value), tool
    assert router.calls.call_count == 0


@pytest.mark.parametrize("claim", ["off", "unknown"])
async def test_the_workplace_loses_the_building_tools_only(
    service: BuilderService, claim: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def answer(*_: Any, **__: Any) -> dict[str, Any]:
        return {"items": [], "count": 0}

    for tool in READING:
        monkeypatch.setattr(service, tool, answer)
    claims = {BUILDER_CLIENTS_CLAIM: claim, LOCALE_CLAIM: "de"}
    for tool, args in READING.items():
        assert await _call(service, tool, args, "papaia-work", **claims), tool
    for tool, args in BUILDING.items():
        with pytest.raises(ToolError) as caught:
            await _call(service, tool, args, "papaia-work", **claims)
        assert message(f"builder_clients.{claim}", "de") in str(caught.value), tool
