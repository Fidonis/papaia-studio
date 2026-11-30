"""Writes are audited in ``papaia.audit/1``, one correlation id up to the target (STU-05, PLT-19).

The gateway is the calling side of every write into a connection: it writes one
``operation`` row with ``role: caller`` through the kit's audit writer, and it
hands the request's correlation id to the target server as the
``X-Papaia-Correlation-Id`` header and as ``_meta.correlation_id``. The target
double below is what a kit-based server does with them: it accepts the id with
the kit's rule and writes its own ``role: server`` row. Both rows carry the same
correlation id and the same ``sub``.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any

import jwt
import pytest
import respx
from gateway_testkit import (
    APP_ID,
    MCP_URL,
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    TENANT,
    FakeControlPlane,
    Harness,
    McpFixture,
    all_scopes,
    author_doc,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
    running_mcp,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from papaia_kit.audit import AUDIT_FORMAT, validate_event
from papaia_kit.correlation import (
    CORRELATION_HEADER,
    correlation_id_from_mcp_meta,
    is_valid_correlation_id,
)
from test_release02_rpc import _secrets

from papaia_studio_gateway.claims import Identity
from papaia_studio_gateway.platform_audit import MemoryAuditRecorder
from papaia_studio_gateway.web import CSRF_HEADER

TOKEN_ENDPOINT = "https://idp.example.com/token"
AUDIENCE = "mcp-paperless"
WRITERS = frozenset({"u-anna"})
CORRELATION = "0193a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"


class Target:
    """The target server double: its own audit rows and what reached it."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.headers: list[str | None] = []


def _server_row(ctx: Context, operation: str, result: str) -> dict[str, Any]:
    """The ``role: server`` row a kit-based MCP server writes for one call."""
    request = ctx.request_context.request
    assert request is not None
    claims = jwt.decode(
        request.headers["authorization"].removeprefix("Bearer "),
        options={"verify_signature": False},
    )
    row: dict[str, Any] = {
        "format": AUDIT_FORMAT,
        "source_seq": 1,
        "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "correlation_id": correlation_id_from_mcp_meta(ctx.request_context.meta),
        "writer": "mcp-paperless",
        "role": "server",
        "sub": claims["sub"],
        "identity_kind": "person",
        "azp": claims["azp"],
        "catalog_id": "paperless.documents",
        "operation": operation,
        "effect": "write",
        "result": result,
        "event": "operation",
    }
    validate_event(row)
    return row


def _double(target: Target) -> MCPServer:
    server = MCPServer("paperless")

    def act(ctx: Context, operation: str) -> None:
        request = ctx.request_context.request
        assert request is not None
        target.headers.append(request.headers.get(CORRELATION_HEADER))
        sub = jwt.decode(
            request.headers["authorization"].removeprefix("Bearer "),
            options={"verify_signature": False},
        )["sub"]
        allowed = sub in WRITERS
        target.rows.append(_server_row(ctx, operation, "allowed" if allowed else "denied"))
        if not allowed:
            raise ToolError("forbidden_or_not_found")

    @server.tool(description="Set a tag on a document", structured_output=True)
    def set_tag(document_id: str, tag: str, ctx: Context) -> dict[str, Any]:
        act(ctx, "set_tag")
        return {"document_id": document_id}

    @server.tool(description="List documents", structured_output=True)
    def list_documents(ctx: Context) -> dict[str, Any]:
        return {"rows": [{"id": "D7"}]}

    return server


def _person(sub: str) -> Identity:
    return default_identity(
        sub=sub, display_name=sub, groups=frozenset({"finance"}), roles=frozenset({"employee"})
    )


ANNA, BEN = _person("u-anna"), _person("u-ben")


@pytest.fixture
def target() -> Target:
    return Target()


@pytest.fixture
async def paperless(target: Target) -> AsyncIterator[McpFixture]:
    async with running_mcp(_double(target)) as fixture:
        yield fixture


@pytest.fixture
def issuer() -> Iterator[None]:
    with respx.mock(assert_all_called=False) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
        yield


async def _app(paperless: McpFixture) -> Harness:
    control_plane = FakeControlPlane()
    control_plane.add_release(
        release_doc(author=author_doc(sub="u-anna", groups=["finance"]), owners=["u-anna"])
    )
    harness = build_harness(control_plane, mcp=paperless, token_endpoints=(TOKEN_ENDPOINT,))
    harness.control_plane.bundle["connectors"].append(
        {
            "id": "paperless",
            "url": MCP_URL,
            "auth_mode": "token_exchange",
            "audience": AUDIENCE,
            "origin": "platform:paperless/paperless.documents@0.2.0",
            "token_exchange": {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
                "audience": AUDIENCE,
            },
            "tools": [
                {"name": "set_tag", "data_class": "internal", "max_access": "write"},
                {"name": "list_documents", "data_class": "internal", "max_access": "read"},
            ],
            "write_actions": {
                "set_tag": {"effect": "write", "title": {"de": "Kennzeichen setzen"}}
            },
        }
    )
    manifest = manifest_dict()
    for name, access in (("set_tag", "write"), ("list_documents", "read")):
        manifest["spec"]["permissions"].append(
            {"kind": "tool", "connector": "paperless", "tools": [name], "access": access}
        )
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["manifest"] = manifest
    release["approved_scopes"] = all_scopes(manifest)
    assert harness.mcp is not None
    for name in ("set_tag", "list_documents"):
        release["tool_pins"][f"paperless/{name}"] = harness.mcp.pins[name]
    harness.control_plane.policy_version += 1
    harness.control_plane.version += 1
    _secrets(harness)
    await harness.gateway.state.poll_once()
    return harness


async def _close(harness: Harness) -> None:
    await harness.client.aclose()
    for closer in harness.gateway.closers:
        await closer()


async def _call(
    harness: Harness,
    tool: str,
    args: dict[str, Any],
    *,
    confirm: str | None = None,
    correlation: str | None = None,
) -> tuple[dict[str, Any], str | None]:
    body: dict[str, Any] = {
        "v": 1,
        "id": "w1",
        "app_id": APP_ID,
        "app_slug": SLUG,
        "version": RELEASE_ID,
        "method": "data.call",
        "params": {"connector": "paperless", "tool": tool, "args": args},
    }
    if confirm is not None:
        body["confirm"] = confirm
    headers = {CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL}
    if correlation is not None:
        headers[CORRELATION_HEADER] = correlation
    response = await harness.client.post("/gw/v1/rpc", json=body, headers=headers)
    answer: dict[str, Any] = response.json()
    return answer, response.headers.get(CORRELATION_HEADER)


async def _write(
    harness: Harness, args: dict[str, Any], correlation: str | None
) -> tuple[dict[str, Any], str | None]:
    """The shell's two steps: ask (dialog), then confirm with the same correlation id."""
    asked, _ = await _call(harness, "set_tag", args, correlation=correlation)
    token = asked["error"]["confirmation"]["token"]
    return await _call(harness, "set_tag", args, confirm=token, correlation=correlation)


def _studio_rows(harness: Harness) -> list[dict[str, Any]]:
    audit = harness.gateway.rpc.audit
    assert isinstance(audit, MemoryAuditRecorder)
    return audit.events


@pytest.mark.usefixtures("issuer")
async def test_one_correlation_id_in_studio_and_target_rows(
    paperless: McpFixture, target: Target
) -> None:
    """PLT-19-A1: one write, one row each in Studio and in the server, same id and sub."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        answer, echoed = await _write(harness, {"document_id": "D7", "tag": "ok"}, CORRELATION)
        studio = _studio_rows(harness)
    finally:
        await _close(harness)
    assert answer["ok"] is True
    assert echoed == CORRELATION
    assert target.headers == [CORRELATION]
    assert len(studio) == 1 and len(target.rows) == 1  # the dialog round writes nothing
    (caller,), (server,) = studio, target.rows
    validate_event(caller)
    assert caller["correlation_id"] == server["correlation_id"] == CORRELATION
    assert caller["sub"] == server["sub"] == "u-anna"
    assert caller["azp"] == server["azp"] == GATEWAY_CLIENT
    assert caller["role"] == "caller" and server["role"] == "server"
    assert caller["event"] == "operation" and caller["result"] == "allowed"
    assert caller["writer"] == "papaia-studio/gateway"
    assert caller["identity_kind"] == "person"
    assert (caller["catalog_id"], caller["operation"], caller["effect"]) == (
        "paperless.documents",
        "set_tag",
        "write",
    )
    assert caller["context"] == {"app": APP_ID}
    assert caller["data_class"] == "internal"


@pytest.mark.usefixtures("issuer")
async def test_a_refused_write_is_denied_in_both_rows(
    paperless: McpFixture, target: Target
) -> None:
    """STU-05-A3: Ben's refused write is a row with result denied and the reason code."""
    harness = await _app(paperless)
    try:
        await harness.login(BEN)
        answer, _ = await _write(harness, {"document_id": "D7", "tag": "ok"}, CORRELATION)
        studio = _studio_rows(harness)
    finally:
        await _close(harness)
    assert answer["error"]["code"] == "downstream_denied"
    (caller,), (server,) = studio, target.rows
    assert caller["result"] == server["result"] == "denied"
    assert caller["error_code"] == "STUDIO-RIGHT-001"
    assert caller["correlation_id"] == server["correlation_id"] == CORRELATION
    assert caller["sub"] == "u-ben"


@pytest.mark.usefixtures("issuer")
async def test_a_refused_confirmation_is_denied_without_reaching_the_target(
    paperless: McpFixture, target: Target
) -> None:
    """A write with a wrong confirmation is a rejection: a row, but nothing at the target."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        answer, _ = await _call(
            harness, "set_tag", {"document_id": "D7", "tag": "ok"}, confirm="x" * 40
        )
        studio = _studio_rows(harness)
    finally:
        await _close(harness)
    assert answer["error"]["code"] == "confirmation_required"
    (caller,) = studio
    assert caller["result"] == "denied"
    assert caller["error_code"] == "confirmation_required"
    assert target.rows == []


@pytest.mark.usefixtures("issuer")
@pytest.mark.parametrize(
    "incoming",
    [
        None,
        "x" * 5000 + "\n\x07",  # ISB-PLT-19-A9
        "AKIA" + "ABCDEFGHIJKLMNOP",  # shaped like a key
    ],
)
async def test_a_missing_or_invalid_id_is_replaced_and_carried_to_the_target(
    paperless: McpFixture, target: Target, incoming: str | None
) -> None:
    """The gateway keeps no invalid value: a new id goes to the target and into both rows."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        answer, echoed = await _write(harness, {"document_id": "D7", "tag": "ok"}, incoming)
        studio = _studio_rows(harness)
    finally:
        await _close(harness)
    assert answer["ok"] is True
    (caller,), (server,) = studio, target.rows
    assert is_valid_correlation_id(caller["correlation_id"])
    assert caller["correlation_id"] != incoming
    assert caller["correlation_id"] == server["correlation_id"] == target.headers[0] == echoed


@pytest.mark.usefixtures("issuer")
async def test_rows_carry_no_token_or_content(paperless: McpFixture, target: Target) -> None:
    """PLT-19-A4: no token shape, argument value or display name in a Studio row."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        await _write(harness, {"document_id": "D7", "tag": "vertraulich-geprüft"}, CORRELATION)
        await harness.login(BEN)
        await _write(harness, {"document_id": "D7", "tag": "vertraulich-geprüft"}, CORRELATION)
        studio = _studio_rows(harness)
    finally:
        await _close(harness)
    text = json.dumps(studio)
    assert len(studio) == 2
    assert "vertraulich" not in text and "D7" not in text
    assert not re.search(r"eyJ[A-Za-z0-9_-]+\.|[Bb]earer ", text)


@pytest.mark.usefixtures("issuer")
async def test_an_allowed_read_writes_no_row_but_carries_the_id(
    paperless: McpFixture, target: Target
) -> None:
    """Only writes, sends, deletes and rejections are audited; reads still carry the id."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        answer, echoed = await _call(harness, "list_documents", {}, correlation=CORRELATION)
        studio = _studio_rows(harness)
        seen = list(paperless.seen_headers)
    finally:
        await _close(harness)
    assert answer["ok"] is True
    assert echoed == CORRELATION
    assert studio == []
    assert seen and all(h.get(CORRELATION_HEADER.lower()) == CORRELATION for h in seen)


@pytest.mark.usefixtures("issuer")
async def test_a_cancelled_write_is_an_error_row_not_allowed(
    paperless: McpFixture, target: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write cut off mid-flight (client gone) has an unknown outcome: ``error``, not allowed."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        asked, _ = await _call(harness, "set_tag", {"document_id": "D7", "tag": "ok"})
        token = asked["error"]["confirmation"]["token"]

        async def cancelled(**_: Any) -> Any:
            raise asyncio.CancelledError

        monkeypatch.setattr(harness.gateway.rpc._mcp, "call", cancelled)  # noqa: SLF001
        with pytest.raises(asyncio.CancelledError):
            await _call(harness, "set_tag", {"document_id": "D7", "tag": "ok"}, confirm=token)
        studio = _studio_rows(harness)
    finally:
        await _close(harness)
    (row,) = studio
    validate_event(row)
    assert row["result"] == "error"
    assert row["error_code"] == "internal"
    assert target.rows == []
