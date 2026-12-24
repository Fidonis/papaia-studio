"""``describe_access`` and ``check_access``: the standard operations of the kit (V-05).

The add-on declares the builder as the `exposes` entry ``studio.builder`` (kind
``mcp``, persons), which must offer both: which apps the person may work on with
which rights, and whether a right holds on up to 100 apps. Both answer with
addresses and booleans only, never a title or any content.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
import respx
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError

from papaia_studio_builder_mcp.auth import BUILDER_CLIENTS_CLAIM, CEILING_CLAIM, BuilderIdentity
from papaia_studio_builder_mcp.server import build_server
from papaia_studio_builder_mcp.service import CHECK_ACCESS_MAX, BuilderError, BuilderService

AS_OF = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


@pytest.fixture
def foreign(control_plane: Any) -> Any:
    """An app the caller may see in the catalog but does not own."""
    other = next(iter(control_plane.apps.values())).out() | {
        "id": "6f1b8a2e-55c4-4c8f-9a37-0000000000ff",
        "slug": "orders",
        "name": "Orders",
    }
    control_plane.foreign_apps.append(other)
    return control_plane


async def test_describe_access_names_own_apps_with_read_and_write(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter, foreign: Any
) -> None:
    result = await service.describe_access(identity)
    assert set(result) == {"scopes", "as_of"}
    assert AS_OF.fullmatch(result["as_of"])
    assert result["scopes"] == [
        {
            "resource_type": "app",
            "ids_or_pattern": ["purchase-requests"],
            "rights": ["read", "write"],
        }
    ]
    # Own apps only, and no title, team or other content.
    assert "orders" not in json.dumps(result)
    assert "Purchase requests" not in json.dumps(result)
    assert all(call.request.method == "GET" for call in router.calls)


async def test_describe_access_without_own_apps_has_no_scope(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter, control_plane: Any
) -> None:
    control_plane.apps.clear()
    result = await service.describe_access(identity)
    assert result["scopes"] == []


async def test_check_access_answers_each_resource_in_order(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter, foreign: Any
) -> None:
    asked = [
        {"type": "app", "id": "orders"},
        {"type": "app", "id": "purchase-requests"},
        {"type": "app", "id": "no-such-app"},
    ]
    for right, allowed in (("read", [False, True, False]), ("write", [False, True, False])):
        result = await service.check_access(identity, resources=asked, right=right)
        assert result == {
            "results": [
                {"type": "app", "id": item["id"], "allowed": flag}
                for item, flag in zip(asked, allowed, strict=True)
            ]
        }


async def test_check_access_never_allows_delete_and_asks_nothing_for_it(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter, tokens: Any
) -> None:
    result = await service.check_access(
        identity, resources=[{"type": "app", "id": "purchase-requests"}], right="delete"
    )
    assert result["results"] == [{"type": "app", "id": "purchase-requests", "allowed": False}]
    assert tokens.calls == 0
    assert router.calls.call_count == 0


async def test_check_access_refuses_more_than_100_and_unknown_rights(
    service: BuilderService, identity: BuilderIdentity, router: respx.MockRouter
) -> None:
    many = [{"type": "app", "id": f"app-{n}"} for n in range(CHECK_ACCESS_MAX + 1)]
    with pytest.raises(BuilderError, match="at most 100"):
        await service.check_access(identity, resources=many, right="read")
    with pytest.raises(BuilderError, match="read, write or delete"):
        await service.check_access(identity, resources=many[:1], right="share")
    assert router.calls.call_count == 0


def _authenticated() -> Any:
    token = AccessToken(
        token="incoming",
        client_id="chat-client",
        scopes=[],
        subject="user-1",
        claims={CEILING_CLAIM: "internal", BUILDER_CLIENTS_CLAIM: "on"},
    )
    return auth_context_var.set(AuthenticatedUser(token))


async def test_mcp_standard_operations_validate_their_arguments(
    service: BuilderService, router: respx.MockRouter
) -> None:
    server = build_server(service, token_verifier=None, auth=None)
    reset = _authenticated()
    try:
        described = await server.call_tool("describe_access", {})
        payload = json.loads(described.content[0].text)  # type: ignore[union-attr]
        assert payload["scopes"][0]["ids_or_pattern"] == ["purchase-requests"]
        checked = await server.call_tool(
            "check_access",
            {"resources": [{"type": "app", "id": "purchase-requests"}], "right": "write"},
        )
        payload = json.loads(checked.content[0].text)  # type: ignore[union-attr]
        assert payload["results"][0]["allowed"] is True
        too_many = [{"type": "app", "id": f"app-{n}"} for n in range(101)]
        for arguments in (
            {"resources": too_many, "right": "read"},
            {"resources": [{"type": "note", "id": "x"}], "right": "read"},
            {"resources": [{"type": "app", "id": "x", "title": "y"}], "right": "read"},
            {"resources": [{"type": "app", "id": "x"}], "right": "share"},
        ):
            with pytest.raises(ToolError):
                await server.call_tool("check_access", arguments)
    finally:
        auth_context_var.reset(reset)
