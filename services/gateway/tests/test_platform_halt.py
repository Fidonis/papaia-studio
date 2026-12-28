"""The platform-wide emergency halt in the gateway (spec S-06 no. 3, PLT-61, OPS-20, Ae-39).

The platform's host command writes ``halt.json`` into a folder the gateway
mounts read-only. These tests write that file exactly as the command does
(temporary file in the same folder, then a rename) and prove:

* writes, sends, deletes, model calls and flow starts are refused with
  ``STUDIO-HALT-002`` from the first call after the file appeared (within the
  10 s of OPS-20-A3 for writes, the 60 s of PLT-61-A1 for everything else);
* reading own data keeps working, and lifting the halt restores every effect;
* the reader fails closed on a file it cannot use;
* nothing is delivered while the halt is active: queued notices stay queued.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    PUBLIC_URL,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    release_doc,
)

from papaia_studio_gateway.builder import BuilderSettings
from papaia_studio_gateway.halt import (
    MAX_FILE_BYTES,
    MODULE_CODE,
    POLL_SECONDS,
    HaltGuard,
    HaltState,
    parse,
    read,
)
from papaia_studio_gateway.mail import Mailer, MailSettings
from papaia_studio_gateway.messages import message
from papaia_studio_gateway.notices import NoticeMailRelay
from papaia_studio_gateway.routes_builder import PROPOSAL_PURPOSE
from papaia_studio_gateway.web import CSRF_HEADER

LLM_EU = "https://llm-eu.example.com/v1/chat/completions"
INSERT = {"table": "requests", "rows": [{"title": "Laptop"}]}
QUERY = {"table": "requests"}
CHAT = {"model": "plain", "messages": [{"role": "user", "content": "Hello"}]}
SEARCH = {"connector": "docs", "tool": "search_documents", "args": {"query": "q"}}


def write_halt(folder: Path, *, active: bool = True, since: int = 1_795_000_000) -> None:
    """Write the state file the way the platform command does: temp file, then rename."""
    document = {"active": active, "since": since, "reason": "incident 42", "by": "host:ops"}
    fd, tmp = tempfile.mkstemp(prefix=".halt.", suffix=".tmp", dir=folder)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(document, sort_keys=True))
    Path(tmp).replace(folder / "halt.json")


def _halt_error(response: httpx.Response) -> None:
    body = response.json()
    assert body["ok"] is False, body
    error = body["error"]
    assert error["code"] == "killed"
    assert error["message_key"] == "gateway.platform_halt"
    assert error["module_code"] == MODULE_CODE
    assert "platform_halt" in error["reason_codes"]


@pytest.fixture
def halt_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "state"
    folder.mkdir()
    return folder


@pytest.fixture
async def halted_harness(halt_dir: Path) -> Any:
    cp = FakeControlPlane()
    cp.add_release(release_doc())
    h = build_harness(cp, halt_dir=halt_dir)
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------


def test_no_file_is_no_halt_and_the_command_format_is_read(halt_dir: Path) -> None:
    assert read(halt_dir / "halt.json") == HaltState(False)
    write_halt(halt_dir)
    assert read(halt_dir / "halt.json") == HaltState(True, 1_795_000_000)
    write_halt(halt_dir, active=False)
    assert read(halt_dir / "halt.json").active is False


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        b'{"active": true}',
        b'{"active": "no", "since": 1, "reason": "", "by": "x"}',
        b'{"active": false, "since": -1, "reason": "", "by": "x"}',
        b'{"active": false, "since": true, "reason": "", "by": "x"}',
        b'{"active": false, "since": 1, "reason": 5, "by": "x"}',
        b'{"active": false, "since": 1, "reason": "", "by": ""}',
        b'{"active": false, "since": 1, "reason": "", "by": "x", "extra": 1}',
        b"\xff\xfe",
        b" " * (MAX_FILE_BYTES + 1),
    ],
)
def test_an_unusable_file_counts_as_an_active_halt(data: bytes) -> None:
    state = parse(data)
    assert state.active is True
    assert state.problem


def test_symlink_and_missing_folder_count_as_an_active_halt(tmp_path: Path) -> None:
    folder = tmp_path / "state"
    folder.mkdir()
    target = tmp_path / "elsewhere.json"
    target.write_text(
        json.dumps({"active": False, "since": 1, "reason": "", "by": "x"}), encoding="utf-8"
    )
    (folder / "halt.json").symlink_to(target)
    assert read(folder / "halt.json").active is True
    assert HaltGuard(tmp_path / "missing").halted() is True


def test_without_a_folder_the_guard_never_halts() -> None:
    guard = HaltGuard()
    assert guard.enabled is False
    assert guard.halted() is False


def test_the_file_is_parsed_again_only_when_it_changed(halt_dir: Path) -> None:
    changes: list[HaltState] = []
    guard = HaltGuard(halt_dir, on_change=changes.append)
    assert guard.halted() is False
    write_halt(halt_dir)
    assert guard.halted() is True
    assert guard.halted() is True
    write_halt(halt_dir, active=False)
    assert guard.halted() is False
    assert [c.active for c in changes] == [True, False]


async def test_the_timer_reads_the_file_without_an_effect(halt_dir: Path) -> None:
    changes: list[HaltState] = []
    ticks = iter([1.0, 2.0])
    guard = HaltGuard(halt_dir, on_change=changes.append, clock=lambda: next(ticks))
    await guard.poll()
    assert guard.checked_at == 1.0
    write_halt(halt_dir)
    await guard.poll()
    assert guard.checked_at == 2.0
    assert [c.active for c in changes] == [True]
    # The timer runs at least every 5 s (security spec 4.11), well inside 60 s.
    assert POLL_SECONDS <= 5.0


# ---------------------------------------------------------------------------
# RPC
# ---------------------------------------------------------------------------


@respx.mock
async def test_halt_refuses_effects_and_keeps_reading(
    halted_harness: Harness, halt_dir: Path
) -> None:
    h = halted_harness
    llm = respx.post(LLM_EU).mock(
        return_value=httpx.Response(
            200, json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}
        )
    )
    # Before: the write reaches the storage (none is configured here), the model answers.
    assert (await h.rpc("store.insert", INSERT)).json()["error"]["code"] == "unavailable"
    assert (await h.rpc("llm.chat", CHAT)).json()["ok"] is True
    calls = llm.call_count

    write_halt(halt_dir)

    for method, params in (
        ("store.insert", INSERT),
        ("store.update", {"table": "requests", "where": {"title": "x"}, "set": {"title": "y"}}),
        ("store.delete", {"table": "requests", "where": {"title": "x"}}),
        ("llm.chat", CHAT),
        ("flow.run", {"target": "approval", "payload": {}}),
    ):
        _halt_error(await h.rpc(method, params))
    assert llm.call_count == calls
    # Reading stays possible: app info and the own table (read tools: test below).
    assert (await h.rpc("app.info")).json()["ok"] is True
    assert (await h.rpc("store.query", QUERY)).json()["error"]["code"] == "unavailable"
    # Every refusal is in the decision log with its reason.
    denies = [r for r in h.sink.access() if r.get("reason_code") == "platform_halt"]
    assert {r["method"] for r in denies} >= {"store.insert", "llm.chat", "flow.run"}

    write_halt(halt_dir, active=False)
    assert (await h.rpc("store.insert", INSERT)).json()["error"]["code"] == "unavailable"
    assert (await h.rpc("llm.chat", CHAT)).json()["ok"] is True


async def test_write_tools_are_refused_read_tools_are_not(
    control_plane: FakeControlPlane, halt_dir: Path, mcp_fixture: Any
) -> None:
    for connector in control_plane.bundle["connectors"]:
        for tool in connector["tools"]:
            if tool["name"] == "delete_document":
                tool["max_access"] = "write"
    release = control_plane.releases[next(iter(control_plane.releases))]
    for permission in release["manifest"]["spec"]["permissions"]:
        if permission.get("tools") == ["delete_document"]:
            permission["access"] = "write"
            permission.pop("constraints", None)
    release["approved_scopes"] = [
        s.replace("delete_document:delete", "delete_document:write")
        for s in release["approved_scopes"]
    ]
    release["tool_pins"] = {f"docs/{name}": pin for name, pin in mcp_fixture.pins.items()}
    h = build_harness(control_plane, mcp=mcp_fixture, halt_dir=halt_dir)
    await h.gateway.state.poll_once()
    await h.login()
    try:
        write_halt(halt_dir)
        before = len(mcp_fixture.seen_headers)
        write_tool = {"connector": "docs", "tool": "delete_document", "args": {"folder": "a"}}
        _halt_error(await h.rpc("data.call", write_tool))
        assert len(mcp_fixture.seen_headers) == before
        assert (await h.rpc("data.call", SEARCH)).json()["ok"] is True
    finally:
        await h.client.aclose()


async def test_writes_stop_within_10_s_and_everything_else_within_60_s(
    halted_harness: Harness, halt_dir: Path
) -> None:
    """Ae-39: a module keeps acting; the halt is set while it runs (PLT-61-A1 in the stub)."""
    h = halted_harness
    started: list[tuple[float, str]] = []
    stop = asyncio.Event()

    async def module() -> None:
        while not stop.is_set():
            for method, params in (("store.insert", INSERT), ("llm.chat", CHAT)):
                at = time.monotonic()
                body = (await h.rpc(method, params)).json()
                if body.get("error", {}).get("module_code") != MODULE_CODE:
                    started.append((at, method))
            await asyncio.sleep(0.02)

    with respx.mock:
        respx.post(LLM_EU).mock(
            return_value=httpx.Response(
                200, json={"choices": [{"message": {"content": "x"}, "finish_reason": "stop"}]}
            )
        )
        task = asyncio.create_task(module())
        await asyncio.sleep(0.2)
        write_halt(halt_dir)
        returned = time.monotonic()  # the command has returned
        await asyncio.sleep(0.5)
        stop.set()
        await task
    writes_after = [at - returned for at, m in started if m == "store.insert" and at > returned]
    models_after = [at - returned for at, m in started if m == "llm.chat" and at > returned]
    assert [m for _, m in started if _ < returned], "the module acted before the halt"
    assert all(delay <= 10 for delay in writes_after), writes_after
    assert all(delay <= 60 for delay in models_after), models_after
    # With a stat before every effect nothing starts after the command returned.
    assert writes_after == []
    assert models_after == []


async def test_halt_endpoint_shows_only_the_flag(halted_harness: Harness, halt_dir: Path) -> None:
    h = halted_harness
    first = await h.client.get("/gw/v1/halt")
    assert first.json() == {
        "active": False,
        "message_key": "gateway.platform_halt",
        "update": False,
        "update_message_key": "gateway.platform_update",
    }
    write_halt(halt_dir)
    halted = await h.client.get("/gw/v1/halt")
    assert halted.json()["active"] is True
    assert "incident" not in halted.text
    assert "host:ops" not in halted.text
    h.client.cookies.clear()
    assert (await h.client.get("/gw/v1/halt")).status_code == 401


def test_the_notice_starts_with_the_fixed_sentence() -> None:
    assert message("gateway.platform_halt", "de").startswith(
        "Die Plattform ist durch einen Not-Halt angehalten."
    )
    assert message("gateway.platform_halt", "en").startswith(
        "The platform is stopped by an emergency halt."
    )


async def test_builder_asks_no_model_during_a_halt(halt_dir: Path) -> None:
    cp = FakeControlPlane()
    cp.add_release(release_doc())
    h = build_harness(
        cp,
        halt_dir=halt_dir,
        builder=BuilderSettings(url="https://llm-eu.example.com/v1/chat/completions", model="m"),
    )
    await h.gateway.state.poll_once()
    await h.login()
    try:
        write_halt(halt_dir)
        with respx.mock:
            model = respx.post(LLM_EU).mock(return_value=httpx.Response(500))
            response = await h.client.post(
                "/gw/v1/builder/chat",
                json={"app_id": "a", "draft_id": "main", "messages": []},
                headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL},
            )
            assert not model.called
        assert response.status_code == 503, response.text
        assert response.json()["code"] == "platform_halt"
        assert response.json()["module_code"] == MODULE_CODE
    finally:
        await h.client.aclose()


async def test_builder_applies_no_proposal_during_a_halt(halt_dir: Path) -> None:
    """Applying a proposal commits to the app's draft: a write the halt stops."""
    cp = FakeControlPlane()
    cp.add_release(release_doc())
    h = build_harness(
        cp,
        halt_dir=halt_dir,
        builder=BuilderSettings(url="https://llm-eu.example.com/v1/chat/completions", model="m"),
    )
    await h.gateway.state.poll_once()
    await h.login()
    token = h.gateway.sealed.seal_json(
        {
            "tenant": TENANT,
            "sub": "u-alice",
            "app_id": "a1",
            "draft_id": "main",
            "parent": "a" * 40,
            "exp": int(time.time()) + 600,
            "changes": [["a.js", "put", "1"]],
        },
        purpose=PROPOSAL_PURPOSE,
    )
    headers = {CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL}
    try:
        write_halt(halt_dir)
        response = await h.client.post(
            "/gw/v1/builder/proposals:apply", json={"proposal": token}, headers=headers
        )
        assert response.status_code == 503, response.text
        assert response.json()["code"] == "platform_halt"
        assert response.json()["module_code"] == MODULE_CODE
        commits = "/api/v1/apps/a1/drafts/main/commits"
        assert commits not in [r.url.path for r in cp.proxied]
        write_halt(halt_dir, active=False)
        applied = await h.client.post(
            "/gw/v1/builder/proposals:apply", json={"proposal": token}, headers=headers
        )
        assert applied.status_code == 201, applied.text
        assert [r.url.path for r in cp.proxied].count(commits) == 1
    finally:
        await h.client.aclose()


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------


class _Queue:
    """Control plane side of the notice relay: counts claims."""

    def __init__(self) -> None:
        self.claims = 0

    async def claim_notice_mails(self, limit: int) -> list[Any]:
        self.claims += 1
        return []

    async def report_notice_mail(self, mail_id: str, *, delivered: bool) -> None:
        raise AssertionError("nothing to report")


async def test_no_notice_is_claimed_during_a_halt(halt_dir: Path) -> None:
    queue = _Queue()
    mailer = Mailer(MailSettings(host="relay.example.com", sender="studio@example.com"))
    relay = NoticeMailRelay(queue, mailer, halt=HaltGuard(halt_dir))  # type: ignore[arg-type]
    write_halt(halt_dir)
    assert (await relay.run_once()).claimed == 0
    assert queue.claims == 0
    write_halt(halt_dir, active=False)
    await relay.run_once()
    assert queue.claims == 1
