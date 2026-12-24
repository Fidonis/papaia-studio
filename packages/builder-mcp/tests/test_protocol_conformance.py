"""Protocol conformance with the official MCP Python client (S8).

The builder server had only been exercised with hand-written JSON-RPC. These
tests drive it the way a chat client does: the official client over
Streamable HTTP against :func:`create_app`, with a fake gateway (OAuth
metadata, introspection, token exchange) and the contract-checked fake
control plane. ``tools/list`` is compared with ``fixtures/tools-list.json``,
so any change of a tool name, annotation or input schema is a deliberate,
reviewed change. Set ``PAPAIA_STUDIO_UPDATE_SNAPSHOTS=1`` to rewrite it.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import httpx2
import respx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from papaia_studio_builder_mcp.auth import BUILDER_CLIENTS_CLAIM, CEILING_CLAIM, CHANNEL_CLAIM
from papaia_studio_builder_mcp.server import create_app
from papaia_studio_builder_mcp.settings import BuilderSettings

PUBLIC = "https://tools.example.com"
SNAPSHOT = Path(__file__).parent / "fixtures" / "tools-list.json"
ENV = {
    "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC,
    "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET": "s3cret",
    "PAPAIA_STUDIO_BUILDER_HOST": "127.0.0.1",
}
METADATA = {
    "issuer": PUBLIC,
    "token_endpoint": f"{PUBLIC}/gw/oauth/token",
    "introspection_endpoint": f"{PUBLIC}/gw/oauth/introspect",
}
PATCH = """\
--- a/app.js
+++ b/app.js
@@ -1,3 +1,3 @@
 export function total(a, b) {
-  return a + b;
+  return b + a;
 }
"""


def _gateway(router: respx.MockRouter) -> None:
    router.get(f"{PUBLIC}/.well-known/oauth-authorization-server").respond(json=METADATA)

    def introspect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "active": b"token=good" in request.content,
                "sub": "user-1",
                "client_id": "chat-client",
                "aud": f"{PUBLIC}/builder/mcp",
                "exp": 4_102_444_800,
                CEILING_CLAIM: "internal",
                CHANNEL_CLAIM: "builder",
                BUILDER_CLIENTS_CLAIM: "on",
            },
        )

    router.post(METADATA["introspection_endpoint"]).mock(side_effect=introspect)
    router.post(METADATA["token_endpoint"]).respond(json={"access_token": "api", "expires_in": 60})


@asynccontextmanager
async def _client(app: Any, token: str | None) -> AsyncIterator[httpx2.AsyncClient]:
    headers = {"Host": "tools.example.com"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url=PUBLIC, headers=headers
    ) as client:
        yield client


@asynccontextmanager
async def _running(http: httpx.AsyncClient, control_plane: Any) -> AsyncIterator[tuple[Any, Any]]:
    """The app with a fake gateway; entered inside the test task (anyio scopes)."""
    control_plane.similar = [
        {
            "id": "6f1b8a2e-55c4-4c8f-9a37-000000000001",
            "slug": "purchase-requests",
            "name": "Purchase requests",
            "description": "",
            "purpose": "Internal purchase approvals",
            "team": "purchasing",
            "tier": "T",
            "score": 0.9,
            "matched_terms": ["purchase"],
        }
    ]
    app = create_app(BuilderSettings.from_env(ENV), http)
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        _gateway(router)
        control_plane.install(router)
        control_plane.router = router
        async with app.router.lifespan_context(app):
            yield app, router


def _tool_snapshot(tools: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "annotations": tool.annotations.model_dump(
                mode="json", by_alias=True, exclude_none=True
            )
            if tool.annotations is not None
            else None,
            "inputSchema": tool.input_schema,
        }
        for tool in sorted(tools.tools, key=lambda t: t.name)
    ]


async def test_unauthenticated_request_points_to_metadata(
    http: httpx.AsyncClient, control_plane: Any
) -> None:
    async with _running(http, control_plane) as (app, _), _client(app, None) as client:
        response = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert response.status_code == 401
        challenge = response.headers["www-authenticate"]
        assert challenge.startswith("Bearer ")
        assert (
            'resource_metadata="https://tools.example.com/.well-known/oauth-protected-resource'
            in challenge
        )
        meta = await client.get("/.well-known/oauth-protected-resource/builder/mcp")
        assert meta.json()["authorization_servers"] == [PUBLIC]


async def test_official_client_session_flow(
    http: httpx.AsyncClient, control_plane: Any, template_dir: Path
) -> None:
    async with (
        _running(http, control_plane) as (app, router),
        _client(app, "good") as http_client,
        streamable_http_client(f"{PUBLIC}/mcp", http_client=http_client) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        tools = await session.list_tools()
        snapshot = _tool_snapshot(tools)
        if os.environ.get("PAPAIA_STUDIO_UPDATE_SNAPSHOTS") == "1":
            SNAPSHOT.write_text(json.dumps(snapshot, indent=2) + "\n", "utf-8")
        assert snapshot == json.loads(SNAPSHOT.read_text("utf-8"))

        async def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            result = await session.call_tool(name, arguments)
            assert not result.is_error, result
            text = result.content[0].text  # type: ignore[union-attr]
            data: dict[str, Any] = json.loads(text)
            return data

        found = await call("find_apps", {"purpose": "approve purchases"})
        assert found["items"][0]["link"] == f"{PUBLIC}/run/{found['items'][0]['id']}"
        created = await call("create_draft", {"template": "starter", "slug": "new-requests"})
        assert created["similar_apps"][0]["name"] == "Purchase requests"
        patched = await call(
            "apply_patch",
            {"app": "purchase-requests", "draft_id": "main", "patch": PATCH, "message": "Swap"},
        )
        assert patched["commit_id"]
        checked = await call("run_check", {"app": "purchase-requests", "draft_id": "main"})
        assert "blocked" in checked
        publish = await call("request_publish", {"app": "purchase-requests", "draft_id": "main"})
        assert publish["published"] is False
        assert publish["console_url"].startswith(f"{PUBLIC}/build/")
        staff = await call(
            "read_file",
            {"app": "purchase-requests", "draft_id": "main", "path": "fixtures/gateway.json"},
        )
        # Data above the builder ceiling (internal) never reaches the chat client.
        assert set(json.loads(staff["content"])["data"]) == {"erp/list_orders"}
        assert "salaries" not in staff["content"]
    for request in (c.request for c in router.calls):
        path = request.url.path
        assert not any(word in path for word in ("/releases", ":promote", "/reviews")), path
