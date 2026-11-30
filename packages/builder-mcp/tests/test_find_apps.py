"""``find_apps`` and the ``similar_apps`` hint of ``create_draft`` (KM-2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import respx
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError

from papaia_studio_builder_mcp.auth import CEILING_CLAIM, BuilderIdentity
from papaia_studio_builder_mcp.server import build_server
from papaia_studio_builder_mcp.service import (
    FIND_APPS_MAX,
    FIND_FORMAT,
    BuilderError,
    BuilderService,
)

SIMILAR = [
    {
        "id": "6f1b8a2e-55c4-4c8f-9a37-000000000001",
        "slug": "purchase-requests",
        "name": "Purchase requests",
        "description": "Collect purchase requests",
        "purpose": "Internal purchase approvals",
        "team": "purchasing",
        "tier": "T",
        "score": 0.81234,
        "matched_terms": ["purchase"],
    },
    {
        "id": "6f1b8a2e-55c4-4c8f-9a37-000000000002",
        "slug": "orders",
        "name": "Orders",
        "description": "",
        "purpose": None,
        "team": "sales",
        "tier": None,
        "score": 0.2,
        "matched_terms": [],
    },
]
OWN_FIELDS = {"name", "purpose", "team", "tier", "link", "score"}
# The item core every module answers with under papaia.find/1.
FIND_CORE_FIELDS = {"name", "purpose", "team", "link", "score"}


@pytest.fixture
def similar(control_plane: Any) -> Any:
    control_plane.similar = SIMILAR
    control_plane.similar_legacy = 2
    return control_plane


async def test_find_apps_shape_and_no_internal_fields(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter, similar: Any
) -> None:
    result = await service.find_apps(identity, purpose="approve purchases")
    assert result["legacy_tools"] == 2
    assert result["note"]
    first, second = result["items"]
    assert set(first) == OWN_FIELDS
    assert first["link"] == "https://tools.example.com/a/purchase-requests"
    assert first["score"] == 0.812
    assert second["purpose"] is None
    assert "id" not in json.dumps(result)


async def test_find_apps_uses_caller_token_and_limit(
    service: BuilderService,
    identity: BuilderIdentity,
    router: respx.MockRouter,
    similar: Any,
    tokens: Any,
) -> None:
    result = await service.find_apps(identity, purpose="  approve   purchases ", limit=1)
    assert len(result["items"]) == 1
    assert tokens.calls == 1
    (call,) = [c for c in router.calls if c.request.url.path.endswith("/apps/similar")]
    assert call.request.headers["authorization"] == "Bearer api-token-for-user-1"
    assert call.request.url.params["purpose"] == "approve purchases"


async def test_find_apps_names_the_shared_find_contract(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter, similar: Any
) -> None:
    result = await service.find_apps(identity, purpose="approve purchases", limit=FIND_APPS_MAX)
    assert result["format"] == FIND_FORMAT == "papaia.find/1"
    assert set(result) == {"format", "items", "legacy_tools", "note"}
    assert FIND_APPS_MAX == 25
    for item in result["items"]:
        assert set(item) >= FIND_CORE_FIELDS
        assert 0.0 <= item["score"] <= 1.0


async def test_find_apps_accepts_the_shared_bounds(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter, similar: Any
) -> None:
    for purpose, limit in (("abc", 1), ("x" * 500, 25)):
        result = await service.find_apps(identity, purpose=purpose, limit=limit)
        assert result["format"] == "papaia.find/1"


@pytest.mark.parametrize(
    ("purpose", "limit"), [("ab", 10), ("x" * 501, 10), ("valid purpose", 0), ("valid", 26)]
)
async def test_find_apps_bounds(
    service: BuilderService, identity: BuilderIdentity, purpose: str, limit: int
) -> None:
    with pytest.raises(BuilderError):
        await service.find_apps(identity, purpose=purpose, limit=limit)


async def test_create_draft_adds_similar_hint(
    service: BuilderService,
    identity: BuilderIdentity,
    router: respx.MockRouter,
    similar: Any,
    template_dir: Path,
) -> None:
    result = await service.create_draft(identity, template="starter", slug="new-app")
    assert [item["name"] for item in result["similar_apps"]] == ["Purchase requests"]


async def test_create_draft_without_matches_or_when_route_fails(
    service: BuilderService,
    identity: BuilderIdentity,
    router: respx.MockRouter,
    control_plane: Any,
    template_dir: Path,
) -> None:
    result = await service.create_draft(identity, template="starter", slug="new-app")
    assert "similar_apps" not in result
    import httpx  # noqa: PLC0415

    control_plane.overrides["GET /api/v1/apps/similar"] = lambda _: httpx.Response(
        500, json={"status": 500, "code": "internal"}
    )
    again = await service.create_draft(identity, template="starter", slug="other-app")
    assert again["app"] == "other-app"
    assert "similar_apps" not in again


async def test_find_apps_tool_is_read_only(
    service: BuilderService, router: respx.MockRouter, similar: Any
) -> None:
    server = build_server(service, token_verifier=None, auth=None)
    tools = {tool.name: tool for tool in await server.list_tools()}
    annotations = tools["find_apps"].annotations
    assert annotations is not None and annotations.read_only_hint is True
    with pytest.raises(ToolError, match="not signed in"):
        await server.call_tool("find_apps", {"purpose": "approve purchases"})
    token = AccessToken(
        token="incoming",
        client_id="chat-client",
        scopes=[],
        subject="user-1",
        claims={CEILING_CLAIM: "internal"},
    )
    reset = auth_context_var.set(AuthenticatedUser(token))
    try:
        result = await server.call_tool("find_apps", {"purpose": "approve purchases", "limit": 5})
    finally:
        auth_context_var.reset(reset)
    payload = json.loads(result.content[0].text)  # type: ignore[union-attr]
    assert len(payload["items"]) == 2
    assert all(call.request.method == "GET" for call in router.calls)
