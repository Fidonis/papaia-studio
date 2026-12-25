"""Apps write into connections only after the shell's confirmation (STU-03, PLT-72).

Anna and Ben both use Anna's app "Belege". The document source applies its
own rights to the person in the bearer token: Anna may set tags, Ben may only
read. Every write first comes back as ``confirmation_required`` with what the
shell's dialog shows and a sealed token; only the repeat with that token in
the envelope reaches the source, as the person, once.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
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
from test_release02_rpc import _secrets

from papaia_studio_gateway.claims import Identity
from papaia_studio_gateway.web import CSRF_HEADER
from papaia_studio_gateway.write_confirm import UNDO_TTL

TOKEN_ENDPOINT = "https://idp.example.com/token"
AUDIENCE = "mcp-paperless"

#: Who may write at the source; everyone else is refused there (Ben reads only).
WRITERS = frozenset({"u-anna"})


class Source:
    """State of the document source double: tags with their author, and its refusals."""

    def __init__(self) -> None:
        self.tags: dict[tuple[str, str], str] = {}
        self.entries: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        #: The source's own refusal log (STU-03-A2: the refusal comes from here).
        self.refusals: list[tuple[str, str]] = []
        self.calls: list[str] = []


def _person_of(ctx: Context) -> str:
    request = ctx.request_context.request
    header = request.headers.get("authorization", "") if request is not None else ""
    sub = jwt.decode(header.removeprefix("Bearer "), options={"verify_signature": False}).get("sub")
    return str(sub)


def _double(source: Source) -> MCPServer:
    server = MCPServer("paperless")

    def writer(ctx: Context, tool: str) -> str:
        person = _person_of(ctx)
        source.calls.append(tool)
        if person not in WRITERS:
            source.refusals.append((tool, person))
            raise ToolError("forbidden_or_not_found")
        return person

    @server.tool(description="Set a tag on a document", structured_output=True)
    def set_tag(document_id: str, tag: str, ctx: Context) -> dict[str, Any]:
        source.tags[(document_id, tag)] = writer(ctx, "set_tag")
        return {"document_id": document_id, "tag": tag}

    @server.tool(description="Remove a tag from a document", structured_output=True)
    def remove_tag(document_id: str, tag: str, ctx: Context) -> dict[str, Any]:
        writer(ctx, "remove_tag")
        source.tags.pop((document_id, tag), None)
        return {"document_id": document_id, "tag": tag}

    @server.tool(description="Add an entry to a collection", structured_output=True)
    def store_entry(collection: str, text: str, ctx: Context) -> dict[str, Any]:
        source.entries.append((collection, writer(ctx, "store_entry")))
        return {"collection": collection}

    @server.tool(description="Delete a document", structured_output=True)
    def delete_document(document_id: str, ctx: Context) -> dict[str, Any]:
        writer(ctx, "delete_document")
        source.deleted.append(document_id)
        return {"document_id": document_id}

    @server.tool(description="Archive a document (deletes it)", structured_output=True)
    def archive_document(document_id: str, ctx: Context) -> dict[str, Any]:
        writer(ctx, "archive_document")
        source.deleted.append(document_id)
        return {"document_id": document_id}

    return server


#: tool -> (pinned access, access the app declares)
TOOLS: dict[str, tuple[str, str]] = {
    "set_tag": ("write", "write"),
    "remove_tag": ("write", "write"),
    "store_entry": ("write", "write"),
    "delete_document": ("delete", "delete"),
    # The catalog says "delete"; the administration released it only for writing.
    "archive_document": ("write", "write"),
}

WRITE_ACTIONS: dict[str, Any] = {
    "set_tag": {
        "effect": "write",
        "title": {"de": "Kennzeichen setzen", "en": "Set tag"},
        "resource": "document_id",
        "undo": "remove_tag",
    },
    "remove_tag": {
        "effect": "write",
        "title": {"de": "Kennzeichen entfernen"},
        "resource": "document_id",
    },
    "store_entry": {
        "effect": "write",
        "title": {"de": "Eintrag anlegen"},
        "resource": "collection",
        "affects": ["Team Finanzen"],
    },
    "delete_document": {
        "effect": "delete",
        "title": {"de": "Dokument löschen"},
        "resource": "document_id",
    },
    "archive_document": {
        "effect": "delete",
        "title": {"de": "Dokument archivieren"},
        "resource": "document_id",
    },
}


def _person(sub: str, name: str) -> Identity:
    return default_identity(
        sub=sub, display_name=name, groups=frozenset({"finance"}), roles=frozenset({"employee"})
    )


ANNA = _person("u-anna", "Anna Example")
BEN = _person("u-ben", "Ben Example")


@pytest.fixture
def source() -> Source:
    return Source()


@pytest.fixture
async def paperless(source: Source) -> AsyncIterator[McpFixture]:
    async with running_mcp(_double(source)) as fixture:
        yield fixture


async def _app(paperless: McpFixture) -> Harness:
    """Anna's app "Belege", shared in the organisation, writing into Paperless."""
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
                {"name": name, "data_class": "internal", "max_access": pinned}
                for name, (pinned, _) in TOOLS.items()
            ],
            "write_actions": WRITE_ACTIONS,
        }
    )
    manifest = manifest_dict()
    for name, (_, declared) in TOOLS.items():
        manifest["spec"]["permissions"].append(
            {"kind": "tool", "connector": "paperless", "tools": [name], "access": declared}
        )
    release = harness.control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["manifest"] = manifest
    release["approved_scopes"] = all_scopes(manifest)
    assert harness.mcp is not None
    for name in TOOLS:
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
    harness: Harness, tool: str, args: dict[str, Any], *, confirm: str | None = None
) -> dict[str, Any]:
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
    response = await harness.client.post(
        "/gw/v1/rpc", json=body, headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL}
    )
    answer: dict[str, Any] = response.json()
    return answer


async def _confirmed(
    harness: Harness, tool: str, args: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """What the shell does: ask, show the dialog, confirm. Returns (dialog, answer)."""
    asked = await _call(harness, tool, args)
    assert asked["ok"] is False, asked
    assert asked["error"]["code"] == "confirmation_required"
    dialog: dict[str, Any] = asked["error"]["confirmation"]
    return dialog, await _call(harness, tool, args, confirm=dialog["token"])


# ------------------------------------------------------------------- STU-03-A1/A2


async def test_write_as_anna_sets_anna_as_author_at_the_target(
    paperless: McpFixture, source: Source
) -> None:
    """STU-03-A1: the change is at the source and the source names Anna, not the app."""
    harness = await _app(paperless)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(ANNA)
            _, tagged = await _confirmed(
                harness, "set_tag", {"document_id": "D7", "tag": "geprüft"}
            )
            _, stored = await _confirmed(
                harness, "store_entry", {"collection": "finanzen", "text": "Beleg D7"}
            )
    finally:
        await _close(harness)
    assert tagged["ok"] is True and stored["ok"] is True
    assert source.tags == {("D7", "geprüft"): "u-anna"}
    assert source.entries == [("finanzen", "u-anna")]
    # The shell's receipt: "Ausgeführt am <Zeit>. Kennung: <id>" (pattern 4).
    receipt = tagged["receipt"]
    assert receipt["id"] and receipt["executed_at"]
    assert "receipt" in stored and "undo" not in stored["receipt"]


async def test_ben_read_only_is_refused_by_the_target(
    paperless: McpFixture, source: Source
) -> None:
    """STU-03-A2: the source refuses Ben (its own log), nothing changes, STUDIO-RIGHT-001."""
    harness = await _app(paperless)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(BEN)
            _, tagged = await _confirmed(
                harness, "set_tag", {"document_id": "D7", "tag": "geprüft"}
            )
            _, stored = await _confirmed(
                harness, "store_entry", {"collection": "finanzen", "text": "Beleg D7"}
            )
    finally:
        await _close(harness)
    for answer in (tagged, stored):
        assert answer["ok"] is False
        assert answer["error"]["code"] == "downstream_denied"
        assert answer["error"]["module_code"] == "STUDIO-RIGHT-001"
        assert answer["error"]["message_key"] == "gateway.write_no_right"
        assert "receipt" not in answer
    # The refusal is the target server's (not only Studio's), and the source is unchanged.
    assert source.refusals == [("set_tag", "u-ben"), ("store_entry", "u-ben")]
    assert source.tags == {} and source.entries == []


# ---------------------------------------------------------------------- STU-03-A3


async def test_nothing_is_sent_without_the_shells_confirmation(
    paperless: McpFixture, source: Source
) -> None:
    """STU-03-A3: the first call only describes the dialog; the source sees nothing."""
    harness = await _app(paperless)
    try:
        with respx.mock(assert_all_called=False) as router:
            route = router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(ANNA)
            asked = await _call(harness, "set_tag", {"document_id": "D7", "tag": "geprüft"})
    finally:
        await _close(harness)
    assert asked["ok"] is False
    assert asked["error"]["code"] == "confirmation_required"
    dialog = asked["error"]["confirmation"]
    assert dialog["connection"] == "paperless"
    assert dialog["function"] == "Kennzeichen setzen"
    assert dialog["object"] == "D7"
    assert dialog["class"] == "reversible"
    assert dialog["expires_in"] == 60
    assert source.calls == [] and not paperless.seen_headers
    assert route.call_count == 0  # not even a token was obtained


@pytest.mark.parametrize(
    ("tool", "args", "expected"),
    [
        ("delete_document", {"document_id": "D9"}, ("Dokument löschen", "D9", "final", [])),
        (
            "store_entry",
            {"collection": "finanzen", "text": "x"},
            ("Eintrag anlegen", "finanzen", "affects_others", ["Team Finanzen"]),
        ),
    ],
)
async def test_the_dialog_names_function_object_and_class(
    paperless: McpFixture, tool: str, args: dict[str, Any], expected: tuple[Any, ...]
) -> None:
    """PLT-59-A1: final names the object, affecting others names who is reached."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        asked = await _call(harness, tool, args)
    finally:
        await _close(harness)
    dialog = asked["error"]["confirmation"]
    assert (dialog["function"], dialog["object"], dialog["class"], dialog["affects"]) == expected


async def test_the_dialog_shows_everything_that_is_sent(paperless: McpFixture) -> None:
    """Not only the object: an amount or an account may stand in any argument."""
    harness = await _app(paperless)
    long = {f"x{i:02}": i for i in range(19)}
    args = {"document_id": "D" * 250, "tag": "t" * 350, "lines": [{"a": 1}], **long}
    try:
        await harness.login(ANNA)
        dialog = (await _call(harness, "set_tag", args))["error"]["confirmation"]
    finally:
        await _close(harness)
    assert dialog["object"] == "D" * 199 + "…"
    shown = {d["name"]: d for d in dialog["details"]}
    assert shown["document_id"] == {"name": "document_id", "value": "D" * 250}
    assert shown["tag"] == {"name": "tag", "value": "t" * 299 + "…", "more": 51}
    assert shown["lines"]["value"] == '[{"a":1}]'
    # What does not fit is counted.
    assert (len(dialog["details"]), dialog["details_more"]) == (20, 2)
    assert "operation" not in dialog


async def test_a_token_is_bound_to_the_request_and_used_once(
    paperless: McpFixture, source: Source
) -> None:
    """Another object, a second use or another session never ride on a confirmation."""
    harness = await _app(paperless)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(ANNA)
            asked = await _call(harness, "set_tag", {"document_id": "D7", "tag": "geprüft"})
            token = asked["error"]["confirmation"]["token"]
            other = await _call(
                harness, "set_tag", {"document_id": "D8", "tag": "geprüft"}, confirm=token
            )
            first = await _call(
                harness, "set_tag", {"document_id": "D7", "tag": "geprüft"}, confirm=token
            )
            again = await _call(
                harness, "set_tag", {"document_id": "D7", "tag": "geprüft"}, confirm=token
            )
            await harness.login(ANNA)  # a new session
            asked = await _call(harness, "set_tag", {"document_id": "D7", "tag": "neu"})
            fresh = asked["error"]["confirmation"]["token"]
            await harness.login(ANNA)
            foreign = await _call(
                harness, "set_tag", {"document_id": "D7", "tag": "neu"}, confirm=fresh
            )
    finally:
        await _close(harness)
    assert other["error"]["code"] == "confirmation_required"
    assert "confirmation_invalid" in other["error"]["reason_codes"]
    assert "confirmation" not in other["error"]
    assert first["ok"] is True
    assert again["error"]["code"] == "confirmation_required"
    assert foreign["error"]["code"] == "confirmation_required"
    assert source.calls == ["set_tag"]
    assert harness.sink.events("write_confirmation_refused")


# ------------------------------------------------------------------------ STU-03-A5


async def test_a_delete_released_only_for_writing_is_not_called(
    paperless: McpFixture, source: Source
) -> None:
    """STU-03-A5: a deleting function the administration did not release stays locked."""
    harness = await _app(paperless)
    try:
        await harness.login(ANNA)
        answer = await _call(harness, "archive_document", {"document_id": "D7"})
    finally:
        await _close(harness)
    assert answer["ok"] is False
    assert answer["error"]["code"] == "user_forbidden"
    assert "write_not_enabled" in answer["error"]["reason_codes"]
    assert source.calls == []


# --------------------------------------------------------------------------- undo


async def test_a_reversible_write_offers_undo_that_restores_the_state(
    paperless: McpFixture, source: Source
) -> None:
    """PLT-59-A1 "umkehrbar": the receipt carries an undo for the kit's window."""
    harness = await _app(paperless)
    try:
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble(lifetime=240))
            await harness.login(ANNA)
            args = {"document_id": "D7", "tag": "geprüft"}
            _, tagged = await _confirmed(harness, "set_tag", args)
            undo = tagged["receipt"]["undo"]
            assert source.tags == {("D7", "geprüft"): "u-anna"}
            undone = await _call(harness, undo["tool"], args, confirm=undo["token"])
            replay = await _call(harness, undo["tool"], args, confirm=undo["token"])
    finally:
        await _close(harness)
    assert undo["tool"] == "remove_tag"
    assert undo["expires_in"] == UNDO_TTL >= 10
    assert undone["ok"] is True
    assert "undo" not in undone["receipt"]  # undoing the undo is not offered
    assert source.tags == {}
    assert replay["error"]["code"] == "confirmation_required"
