"""The write lock of a platform update in the gateway (ADR-0100).

The core writes ``write-lock.json`` into the folder of the platform halt while
it saves the data of a staged update. These tests write that file exactly as
the core does and prove:

* saving in an app, creating an app, approving and uploading are refused with
  the text about the update, while opening apps, reading, signing in and out
  and asking a model go on;
* an unusable file counts as locked, a missing one does not, and the first
  request after the file is gone works;
* every writing route of the gateway is either refused or on the closed list;
* an emergency stop can be set during an update, and the halt wins.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI
from gateway_testkit import (
    PUBLIC_URL,
    FakeControlPlane,
    Harness,
    build_harness,
    release_doc,
)
from starlette.routing import Mount, Route
from test_console_frame import _frame as console_frame
from test_platform_halt import CHAT, INSERT, LLM_EU, write_halt

from papaia_studio_gateway.errors import ErrorCode, update_error
from papaia_studio_gateway.halt import (
    REASON,
    UPDATE_MODULE_CODE,
    UPDATE_REASON,
    Effect,
    HaltGuard,
)
from papaia_studio_gateway.messages import message
from papaia_studio_gateway.web import CSRF_HEADER
from papaia_studio_gateway.write_lock import EXEMPT

LOCK_FILE = "write-lock.json"
DE = (
    "Die Plattform wird gerade aktualisiert. Lesen geht weiter; Speichern ist in Kürze "
    "wieder möglich."
)
EN = "The platform is being updated. You can go on reading; saving will be possible again shortly."

#: What stays possible during an update, written down a second time on purpose:
#: a path added to the middleware's list has to be decided here as well.
ALLOWED = {
    "/_kit/appearance",
    "/_kit/language",
    "/_kit/sidebar",
    "/api/v1/killswitches",
    "/auth/logout",
    "/gw/v1/admin/simulate",
    "/gw/v1/assistant/mcp",
    "/gw/v1/auth/backchannel-logout",
    "/gw/v1/auth/logout",
    "/gw/v1/builder/chat",
    "/gw/v1/builder/knowledge-hints",
    "/gw/v1/builder/screens",
    "/gw/v1/frames",
    "/gw/v1/oauth/device",
    "/gw/v1/oauth/device_authorization",
    "/gw/v1/oauth/introspect",
    "/gw/v1/oauth/revoke",
    "/gw/v1/oauth/token",
    "/gw/v1/rpc",
    "/gw/v1/security-events",
    "/gw/v1/speech",
}


def write_lock(folder: Path, *, active: bool = True) -> None:
    """Write the lock the way the core does: temp file, then rename."""
    document = {
        "schema": "papaia.write-lock/1",
        "active": active,
        "since": "2026-12-24T08:00:00Z",
        "upgrade_id": "20261224-080000",
        "from": "1.15.0",
        "to": "1.16.0",
        "message": "update",
    }
    fd, tmp = tempfile.mkstemp(prefix=".write-lock.", suffix=".tmp", dir=folder)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(document, sort_keys=True))
    Path(tmp).replace(folder / LOCK_FILE)


def unlock(folder: Path) -> None:
    (folder / LOCK_FILE).unlink()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "state"
    path.mkdir()
    return path


@pytest.fixture
async def running(folder: Path) -> AsyncIterator[Harness]:
    cp = FakeControlPlane()
    cp.add_release(release_doc())
    h = build_harness(cp, halt_dir=folder, console=console_frame())
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()


def _writing(h: Harness, **extra: str) -> dict[str, str]:
    return {CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL, **extra}


def _refused(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 503, response.text
    assert response.headers["retry-after"] == "60"
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    assert body["code"] == UPDATE_REASON
    assert body["module_code"] == UPDATE_MODULE_CODE
    assert body["message_key"] == "gateway.platform_update"
    return body


# ---------------------------------------------------------------------------
# Guard
# ---------------------------------------------------------------------------


def test_no_file_and_an_inactive_lock_stop_nothing(folder: Path) -> None:
    guard = HaltGuard(folder)
    assert guard.updating() is False
    write_lock(folder, active=False)
    assert guard.updating() is False
    assert all(guard.stops(effect) is None for effect in Effect)


@pytest.mark.parametrize(
    "data", [b"", b"not json", b"[]", b'{"active": false}', b"\xff\xfe", b" " * (64 * 1024 + 1)]
)
def test_a_damaged_file_counts_as_locked(folder: Path, data: bytes) -> None:
    (folder / LOCK_FILE).write_bytes(data)
    assert HaltGuard(folder).updating() is True


def test_a_link_and_a_missing_folder_count_as_locked(folder: Path, tmp_path: Path) -> None:
    write_lock(folder, active=False)
    (folder / LOCK_FILE).rename(tmp_path / "elsewhere.json")
    (folder / LOCK_FILE).symlink_to(tmp_path / "elsewhere.json")
    assert HaltGuard(folder).updating() is True
    assert HaltGuard(tmp_path / "missing").updating() is True


def test_without_a_folder_there_is_no_lock() -> None:
    guard = HaltGuard()
    assert guard.updating() is False
    assert all(guard.stops(effect) is None for effect in Effect)


def test_an_update_stops_every_effect_but_a_model_call_and_the_halt_wins(folder: Path) -> None:
    guard = HaltGuard(folder)
    write_lock(folder)
    assert {effect: guard.stops(effect) for effect in Effect} == {
        effect: None if effect is Effect.MODEL else UPDATE_REASON for effect in Effect
    }
    write_halt(folder)
    assert {guard.stops(effect) for effect in Effect} == {REASON}
    write_halt(folder, active=False)
    unlock(folder)
    assert all(guard.stops(effect) is None for effect in Effect)


def test_the_error_of_an_app_call() -> None:
    error = update_error()
    assert error.code is ErrorCode.UNAVAILABLE
    assert error.http_status == 503
    assert error.envelope() == {
        "ok": False,
        "error": {
            "code": "unavailable",
            "message_key": "gateway.platform_update",
            "retry_after": 60,
            "reason_codes": ["platform_update"],
            "module_code": "STUDIO-HALT-003",
        },
    }
    assert message(error.message_key, "de") == DE
    assert message(error.message_key, "en") == EN


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


@respx.mock
async def test_apps_read_and_ask_a_model_but_do_not_save(running: Harness, folder: Path) -> None:
    h = running
    llm = respx.post(LLM_EU).mock(
        return_value=httpx.Response(
            200, json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}
        )
    )
    write_lock(folder)
    for method, params in (
        ("store.insert", INSERT),
        ("store.update", {"table": "requests", "where": {"title": "x"}, "set": {"title": "y"}}),
        ("store.delete", {"table": "requests", "where": {"title": "x"}}),
        ("flow.run", {"target": "approval", "payload": {}}),
    ):
        response = await h.rpc(method, params)
        assert response.status_code == 503
        error = response.json()["error"]
        assert error["code"] == "unavailable"
        assert error["message_key"] == "gateway.platform_update"
        assert error["module_code"] == UPDATE_MODULE_CODE
        assert error["retry_after"] == 60
    assert (await h.open_frame()).status_code == 201
    assert (await h.rpc("app.info")).json()["ok"] is True
    # No storage is configured here: the query got past the lock and found none.
    query = (await h.rpc("store.query", {"table": "requests"})).json()["error"]
    assert query["message_key"] == "gateway.unavailable"
    assert (await h.rpc("llm.chat", CHAT)).json()["ok"] is True
    assert llm.called
    denied = [r for r in h.sink.access() if r.get("reason_code") == UPDATE_REASON]
    assert {r["method"] for r in denied} >= {"store.insert", "flow.run"}
    # No restart and no waiting: the first call after the lock is gone passes again.
    unlock(folder)
    error = (await h.rpc("store.insert", INSERT)).json()["error"]
    assert error["message_key"] == "gateway.unavailable"


async def test_the_console_reads_but_does_not_write(running: Harness, folder: Path) -> None:
    h = running
    write_lock(folder)
    before = len(h.control_plane.proxied)
    for method, path in (
        ("POST", "/api/v1/apps"),
        ("POST", "/api/v1/reviews/r1/approve"),
        ("PUT", "/api/v1/settings/branding"),
        ("DELETE", "/api/v1/killswitches/k1"),
        ("POST", "/gw/v1/attachments"),
    ):
        body = _refused(await h.client.request(method, path, json={}, headers=_writing(h)))
        assert body["detail"] == EN
    german = await h.client.post(
        "/api/v1/apps", json={}, headers=_writing(h, **{"Accept-Language": "de-DE,de;q=0.9"})
    )
    assert _refused(german)["detail"] == DE
    assert len(h.control_plane.proxied) == before
    assert (await h.client.get("/api/v1/apps/catalog")).status_code != 503
    unlock(folder)
    await h.client.post("/api/v1/apps", json={}, headers=_writing(h))
    assert len(h.control_plane.proxied) > before


async def test_signing_in_and_out_work_during_an_update(running: Harness, folder: Path) -> None:
    h = running
    write_lock(folder)
    device = await h.client.post(
        "/gw/v1/oauth/device_authorization", data={"client_id": "papaia-studio-cli"}
    )
    assert device.status_code == 200, device.text
    with respx.mock:
        respx.get(url__regex=r".*openid-configuration").mock(return_value=httpx.Response(500))
        # The sign-in reaches the identity provider's part; the lock is not its answer.
        assert (await h.client.get("/gw/v1/auth/login")).text != DE
        out = await h.client.post("/gw/v1/auth/logout", headers=_writing(h))
    assert out.status_code == 200, out.text
    assert (await h.client.get("/gw/v1/session")).status_code == 401


async def test_an_emergency_stop_can_be_set_during_an_update(
    running: Harness, folder: Path
) -> None:
    h = running
    write_lock(folder)
    before = len(h.control_plane.proxied)
    await h.client.post(
        "/api/v1/killswitches",
        json={"level": "app", "target": "a1", "reason": "x"},
        headers=_writing(h),
    )
    assert [r.url.path for r in h.control_plane.proxied[before:]] == ["/api/v1/killswitches"]
    # Only setting one: below the path everything waits.
    _refused(await h.client.post("/api/v1/killswitches/k1/lift", json={}, headers=_writing(h)))


async def test_a_halt_on_top_names_the_halt(running: Harness, folder: Path) -> None:
    write_lock(folder)
    write_halt(folder)
    response = await running.client.post("/api/v1/apps", json={}, headers=_writing(running))
    assert response.status_code == 503
    assert response.json()["code"] == REASON
    assert "retry-after" not in response.headers
    flags = (await running.client.get("/gw/v1/halt")).json()
    assert flags["active"] is True and flags["update"] is True


async def test_the_flag_comes_and_goes_and_names_nothing_else(
    running: Harness, folder: Path
) -> None:
    write_lock(folder)
    shown = await running.client.get("/gw/v1/halt")
    assert shown.json() == {
        "active": False,
        "message_key": "gateway.platform_halt",
        "update": True,
        "update_message_key": "gateway.platform_update",
    }
    unlock(folder)
    assert (await running.client.get("/gw/v1/halt")).json()["update"] is False


async def test_an_app_origin_is_refused_as_such(running: Harness, folder: Path) -> None:
    write_lock(folder)
    response = await running.client.post("/api/v1/apps", json={}, headers={"Origin": "null"})
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# Every route
# ---------------------------------------------------------------------------


def _writing_routes(app: FastAPI) -> Iterator[tuple[str, str]]:
    for route in app.routes:
        assert not isinstance(route, Mount), "a mounted application needs its own decision"
        if isinstance(route, Route):
            path = re.sub(r"\{[^}]+\}", "x1", route.path)
            for method in sorted((route.methods or set()) - {"GET", "HEAD", "OPTIONS"}):
                yield method, path


def _app(h: Harness) -> FastAPI:
    transport = h.client._transport  # noqa: SLF001 - the harness keeps no other handle
    assert isinstance(transport, httpx.ASGITransport)
    assert isinstance(transport.app, FastAPI)
    return transport.app


async def test_every_writing_route_is_refused_or_on_the_closed_list(
    running: Harness, folder: Path
) -> None:
    assert ALLOWED == EXEMPT
    routes = set(_writing_routes(_app(running)))
    assert len(routes) > len(ALLOWED)
    # Every entry of the list names a route; the emergency stop goes through the proxy.
    assert {p for m, p in routes if m == "POST"} >= ALLOWED - {"/api/v1/killswitches"}
    write_lock(folder)
    passed = set()
    for method, path in sorted(routes):
        response = await running.client.request(method, path)
        kind = response.headers.get("content-type", "")
        if kind.startswith("application/problem+json") and (
            response.json().get("code") == UPDATE_REASON
        ):
            continue
        passed.add((method, path))
    assert passed == {("POST", path) for path in ALLOWED - {"/api/v1/killswitches"}}
