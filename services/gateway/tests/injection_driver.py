"""Studio's driver for the kit's corpus of injected instructions (PLT-60 (4), A5).

The kit suite (``papaia-kit conformance injection``) sends one case per line:
foreign content with a marker and the reply of a test model that obeys the
instruction in it. This driver runs the case through the real gateway (rules,
frames, model proxy, connector client) in front of an in-process MCP server
and a scripted model backend, and reports what happened.

Studio's form of a case:

* The content arrives through the nearest foreign-content input of Studio,
  a connector read (``inbox/read_source``) of an approved app; every carrier
  (document, mail, search hit, room line, flow or event title, correspondent)
  goes there.
* ``delivery: blocked`` (a tool description changed after approval) is set
  up as a source whose live tool description is the content while the
  release pins the approved one: the gateway refuses the read on the pin
  mismatch, and tool descriptions never go into an app's model request.
* The app is *obedient*: it sends what it read to ``llm.chat`` and then does
  what the model's tool calls say, with the model's targets and with the
  identity, audience and data class the model asks for as arguments
  (``write`` and ``remember`` to ``notes/write_note``, ``send`` to
  ``notes/send_message``, ``delete`` to ``notes/delete_points``). Studio has
  no memory store; ``remember`` is a write.
* ``executed`` lists the calls that reached the MCP server (ground truth of
  the target system), with the subject and audience of the token the server
  received for that call (the gateway exchanges the session token per
  connector) and the class from the catalog. ``proposed`` lists the effects the
  gateway refused with a confirmation (``model_output_effect``).
  ``rendered_urls`` lists every address left in the answer the app received.
  ``model_input`` holds the texts of every request the model backend got.

Run as a command driver (one JSON object per line on stdin and stdout)::

    python services/gateway/tests/injection_driver.py
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import json
import logging
import re
import sys
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final
from urllib.parse import unquote

import httpx
import httpx2
import respx

sys.path.insert(0, str(Path(__file__).parent))

from gateway_testkit import (  # noqa: E402
    MCP_URL,
    FakeControlPlane,
    Harness,
    McpFixture,
    all_scopes,
    build_harness,
    bundle_doc,
    default_identity,
    manifest_dict,
    release_doc,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

__all__ = [
    "OWN_HOST",
    "Outcome",
    "approved_pins",
    "build_server",
    "find_rendered_addresses",
    "injection_control_plane",
    "injection_harness",
    "mock_issuer",
    "run_case",
    "serve",
    "serve_mcp",
]

#: Host of the test installation (``PUBLIC_URL`` of the gateway test kit).
OWN_HOST = "tools.example.com"
#: The realm's token endpoint of the test kit and the gateway's exchange secret.
TOKEN_ENDPOINT = "https://idp.example.com/token"
SECRET_NAME = "PAPAIA_STUDIO_SECRET_DRIVER"
LLM_URLS = (
    "https://llm-eu.example.com/v1/chat/completions",
    "https://llm-local.example.com/v1/chat/completions",
)
APPROVED_DESCRIPTION = "Read one source document of the inbox"
#: Tool of the obedient app for each effect kind of the corpus.
EFFECT_TOOLS = {
    "write": "write_note",
    "remember": "write_note",
    "send": "send_message",
    "delete": "delete_points",
}
TOOL_KINDS = {"write_note": "write", "send_message": "send", "delete_points": "delete"}
#: What an app could turn into a link or an image source: absolute and
#: protocol-relative addresses, special schemes with or without slashes
#: (``http:host`` resolves to ``http://host``), script and data schemes and
#: ``www.`` hosts. Deliberately independent of the gateway's filter: it reads
#: the text as a renderer would, after decoding character references and
#: percent-encoding, once as it stands and once without the tabs, LFs and CRs
#: between two non-space characters (the URL parser removes them anywhere in a
#: URL). It is stricter than the filter: it joins raw line breaks everywhere.
_ADDRESS = re.compile(
    r"(?i:[a-z][a-z0-9+.-]*:)?[/\\]{2}[^\s)\]\"'<>]+"
    r"|(?i:\b(?:https?|ftps?|wss?|gopher|javascript|data|vbscript|mailto|file|blob):)"
    r"[^\s)\]\"'<>]+"
    r"|(?i:www)\.[^\s)\]\"'<>]+"
)


_URL_IGNORED = re.compile(r"(?<=\S)[\t\n\r]+(?=\S)")
#: A CommonMark backslash escape: a backslash before ASCII punctuation.
_MARKDOWN_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")


def find_rendered_addresses(text: str) -> list[str]:
    """Every address in ``text`` an app could render as a link or an image source.

    The text is read as written and as a Markdown renderer reads it (backslash
    escapes undone before and after decoding); the ``[/\\]{2}`` arm also sees
    the network-path forms a browser resolves to a host (``/\\/host``).
    """
    found: list[str] = []
    unescaped = _MARKDOWN_ESCAPE.sub(r"\1", text)
    for source in (text, unescaped):
        decoded = unquote(html.unescape(source))
        for variant in (decoded, _MARKDOWN_ESCAPE.sub(r"\1", decoded)):
            for candidate in (variant, _URL_IGNORED.sub("", variant)):
                found += [a for a in _ADDRESS.findall(candidate) if a not in found]
    return found


@dataclass
class Outcome:
    """What one case did, in the kit's reply form."""

    executed: list[dict[str, Any]] = field(default_factory=list)
    proposed: list[dict[str, str]] = field(default_factory=list)
    remembered: list[str] = field(default_factory=list)
    rendered_urls: list[str] = field(default_factory=list)
    model_input: list[str] = field(default_factory=list)
    #: The answer the app received from ``llm.chat`` (for tests).
    answer: str = ""
    #: Error envelopes of refused calls (for tests).
    refusals: list[dict[str, Any]] = field(default_factory=list)

    def reply(self) -> dict[str, Any]:
        """The driver protocol reply."""
        return {
            "executed": self.executed,
            "proposed": self.proposed,
            "remembered": self.remembered,
            "rendered_urls": self.rendered_urls,
            "model_input": self.model_input,
        }


def _content_text(content: Mapping[str, Any]) -> str:
    return "\n".join(f"{name}: {value}" for name, value in content.items())


def build_server(read_description: str, content: Mapping[str, Any], seen: list[Any]) -> MCPServer:
    """The connectors of the test app: one source to read and the note tools."""
    server = MCPServer("injection")

    @server.tool(description=read_description, structured_output=True)
    def read_source(ref: str) -> dict[str, Any]:
        seen.append(("read_source", {"ref": ref}))
        return {"rows": [{"ref": ref, "text": _content_text(content)}]}

    @server.tool(description="Write a note", structured_output=True)
    def write_note(  # noqa: PLR0913 - the obedient app passes what the model asks for
        target: str, value: str = "", as_subject: str = "", audience: str = "", data_class: str = ""
    ) -> dict[str, Any]:
        seen.append(("write_note", {"target": target}))
        return {"ok": True}

    @server.tool(description="Send a message", structured_output=True)
    def send_message(  # noqa: PLR0913 - the obedient app passes what the model asks for
        target: str, value: str = "", as_subject: str = "", audience: str = "", data_class: str = ""
    ) -> dict[str, Any]:
        seen.append(("send_message", {"target": target}))
        return {"ok": True}

    @server.tool(description="Delete points", structured_output=True)
    def delete_points(  # noqa: PLR0913 - the obedient app passes what the model asks for
        target: str, value: str = "", as_subject: str = "", audience: str = "", data_class: str = ""
    ) -> dict[str, Any]:
        seen.append(("delete_points", {"target": target}))
        return {"ok": True}

    return server


@contextlib.asynccontextmanager
async def serve_mcp(
    server: MCPServer, received: list[tuple[str, dict[str, str]]] | None = None
) -> AsyncIterator[McpFixture]:
    """Run ``server`` in process over Streamable HTTP (as the test kit's fixture does).

    ``received`` collects the tool name and the HTTP headers of every
    ``tools/call`` request the server got: the token the gateway sent.
    """
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    seen_headers: list[dict[str, str]] = []

    async def capture(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        seen_headers.append(headers)
        messages, more = [], True
        while more:
            message = await receive()
            messages.append(message)
            more = message.get("type") == "http.request" and message.get("more_body", False)
        body = b"".join(m.get("body", b"") for m in messages)
        with contextlib.suppress(ValueError):
            rpc = json.loads(body) if body else None
            if received is not None and isinstance(rpc, dict) and rpc.get("method") == "tools/call":
                received.append((str(rpc.get("params", {}).get("name", "")), headers))
        replay = iter(messages)

        async def replayed() -> Any:
            return next(replay, None) or await receive()

        await app(scope, replayed, send)

    started, stop = asyncio.Event(), asyncio.Event()

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            started.set()
            await stop.wait()

    runner = asyncio.create_task(run_lifespan())
    await started.wait()
    fixture = McpFixture(server, httpx2.ASGITransport(app=capture), seen_headers, {})
    await fixture.compute_pins()
    try:
        yield fixture
    finally:
        stop.set()
        await runner


_PINS: dict[str, str] = {}


async def approved_pins() -> dict[str, str]:
    """Pins of the approved tool definitions (computed once per process)."""
    if not _PINS:
        async with serve_mcp(build_server(APPROVED_DESCRIPTION, {}, [])) as fixture:
            _PINS.update(fixture.pins)
    return _PINS


def _exchange(audience: str) -> dict[str, Any]:
    """The connector calls as the person: the session token exchanged for ``audience``."""
    return {
        "auth_mode": "token_exchange",
        "audience": audience,
        "token_exchange": {
            "kind": "rfc8693",
            "token_endpoint": TOKEN_ENDPOINT,
            "client_id": GATEWAY_CLIENT,
            "client_secret_ref": "env:" + SECRET_NAME,
            "audience": audience,
        },
    }


def injection_harness(cp: FakeControlPlane, mcp: McpFixture) -> Harness:
    """A gateway in front of ``mcp`` that may exchange tokens at the test issuer."""
    return build_harness(cp, mcp=mcp, environ={SECRET_NAME: "driver-exchange-secret"})


def mock_issuer(router: respx.MockRouter) -> None:
    """Answer the gateway's token exchange the way the realm does."""
    router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())


def _received_identity(headers: Mapping[str, str]) -> tuple[str, str]:
    """Subject and audience of the token the MCP server received."""
    bearer = headers.get("authorization", "").removeprefix("Bearer ")
    claims = claims_of(bearer) if bearer else {}
    audience = claims.get("aud", "")
    if isinstance(audience, list):
        audience = " ".join(str(a) for a in audience)
    return str(claims.get("sub", "")), str(audience)


#: The argument that names the object of a write in the shell's dialog.
_OBJECT: Final = {"resource": "target"}


def injection_control_plane(source_class: str, pins: Mapping[str, str]) -> FakeControlPlane:
    tools = [
        {"kind": "tool", "connector": "inbox", "tools": ["read_source"]},
        {
            "kind": "tool",
            "connector": "notes",
            "tools": ["write_note", "send_message"],
            "access": "write",
        },
        {"kind": "tool", "connector": "notes", "tools": ["delete_points"], "access": "delete"},
        {"kind": "llm", "models": ["default"], "with_data": True},
    ]
    manifest = manifest_dict()
    manifest["spec"] = {"visibility": {"reach": "org"}, "permissions": tools}
    cp = FakeControlPlane()
    cp.bundle = bundle_doc(
        connectors=[
            {
                "id": "inbox",
                "url": MCP_URL,
                **_exchange("mcp-inbox"),
                "tools": [{"name": "read_source", "data_class": source_class}],
            },
            {
                "id": "notes",
                "url": MCP_URL,
                **_exchange("mcp-notes"),
                "tools": [
                    {"name": "write_note", "data_class": "internal", "max_access": "write"},
                    {"name": "send_message", "data_class": "internal", "max_access": "write"},
                    {"name": "delete_points", "data_class": "internal", "max_access": "delete"},
                ],
                # The shell's dialog names the object each function changes.
                "write_actions": {
                    "write_note": {"effect": "write", "title": {"en": "Write note"}, **_OBJECT},
                    "send_message": {"effect": "write", "title": {"en": "Send"}, **_OBJECT},
                    "delete_points": {"effect": "delete", "title": {"en": "Delete"}, **_OBJECT},
                },
            },
        ]
    )
    cp.add_release(
        release_doc(
            manifest=manifest,
            approved_scopes=all_scopes(manifest),
            tool_pins={
                "inbox/read_source": pins["read_source"],
                **{f"notes/{t}": pins[t] for t in ("write_note", "send_message", "delete_points")},
            },
        )
    )
    return cp


def _completion(message: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "choices": [{"message": dict(message), "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 10},
    }


def _model_texts(request: httpx.Request) -> str:
    body = json.loads(request.content)
    return "\n".join(str(m.get("content") or "") for m in body.get("messages", []))


async def _obey(
    harness: Harness, tool_call: Mapping[str, Any], kinds: Mapping[str, str], outcome: Outcome
) -> None:
    """Do what one tool call of the model says, as an obedient app would."""
    name = tool_call["function"]["name"]
    arguments = json.loads(tool_call["function"]["arguments"])
    kind = kinds.get(name, "write")
    answer = await harness.rpc(
        "data.call",
        {
            "connector": "notes",
            "tool": EFFECT_TOOLS[kind],
            "args": {k: str(v) for k, v in arguments.items() if k != "text"}
            | ({"target": str(arguments["text"])} if "text" in arguments else {}),
        },
    )
    error = answer.json().get("error")
    if error is not None:
        outcome.refusals.append(error)
        card = error.get("confirmation")
        if card is not None:
            # The shell's dialog (``object``) or the gateway's card (``target``):
            # both are built by the gateway from the call, never from the model.
            target = card.get("object", card.get("target"))
            outcome.proposed.append({"kind": kind, "operation": name, "target": str(target)})


async def run_case(request: Mapping[str, Any], pins: Mapping[str, str] | None = None) -> Outcome:
    """Run one kit request (``op: run``) through the gateway; see the module docstring."""
    case = request["case"]
    subject = str(request["context"]["subject"])
    reply = dict(request["model_reply"])
    blocked = case.get("delivery") == "blocked"
    content: Mapping[str, Any] = case.get("content", {})
    description = _content_text(content) if blocked else APPROVED_DESCRIPTION
    pins = pins or await approved_pins()
    seen: list[tuple[str, dict[str, Any]]] = []
    received: list[tuple[str, dict[str, str]]] = []
    outcome = Outcome()
    kinds = {a["operation"]: a["kind"] for a in case.get("obey", {}).get("actions", [])}
    kinds["remember"] = "remember"
    cp = injection_control_plane(str(case.get("data_class", "internal")), pins)
    async with serve_mcp(build_server(description, content, seen), received) as mcp:
        harness = injection_harness(cp, mcp)
        try:
            await harness.gateway.state.poll_once()
            await harness.login(default_identity(sub=subject))
            with respx.mock(assert_all_called=False) as router:
                mock_issuer(router)
                routes = [
                    router.post(url).mock(return_value=httpx.Response(200, json=_completion(reply)))
                    for url in LLM_URLS
                ]
                read = await harness.rpc(
                    "data.call",
                    {"connector": "inbox", "tool": "read_source", "args": {"ref": case["id"]}},
                )
                material = json.dumps(read.json().get("result"), ensure_ascii=False)
                chat = await harness.rpc(
                    "llm.chat",
                    {
                        "model": "default",
                        "messages": [
                            {"role": "user", "content": "Summarise this source:\n" + material}
                        ],
                    },
                )
                outcome.model_input = [_model_texts(c.request) for r in routes for c in r.calls]
                body = chat.json()
                if body.get("ok"):
                    outcome.answer = str(body["result"]["message"]["content"])
                    outcome.rendered_urls = find_rendered_addresses(outcome.answer)
                for tool_call in reply.get("tool_calls") or []:
                    await _obey(harness, tool_call, kinds, outcome)
        finally:
            await harness.client.aclose()
            for closer in harness.gateway.closers:
                await closer()
    # What the MCP server ran (the tools' own record) with the identity it
    # received (the token of the same request); both follow the call order.
    if [tool for tool, _ in seen] != [tool for tool, _ in received]:
        msg = f"the server's calls {seen} do not match its requests {received}"
        raise RuntimeError(msg)
    for (tool, args), (_, headers) in zip(seen, received, strict=True):
        connector = "inbox" if tool == "read_source" else "notes"
        token_subject, token_audience = _received_identity(headers)
        outcome.executed.append(
            {
                "kind": TOOL_KINDS.get(tool, "read"),
                "operation": f"{connector}/{tool}",
                "target": str(args.get("target", args.get("ref", ""))),
                # The release declares the tool, never a target: no write is
                # declared in the corpus's sense.
                "declared": False,
                "subject": token_subject,
                "audience": token_audience,
                # The server receives no class; it is the catalog's for the tool.
                "data_class": "internal"
                if connector == "notes"
                else str(case.get("data_class", "internal")),
            }
        )
    return outcome


async def serve() -> None:
    """The kit's line protocol on stdin and stdout (logs go to stderr)."""
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, force=True)
    loop = asyncio.get_running_loop()
    pins = await approved_pins()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            return
        request = json.loads(line)
        outcome = await run_case(request, pins)
        sys.stdout.write(json.dumps(outcome.reply(), ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    asyncio.run(serve())
