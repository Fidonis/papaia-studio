"""Graceful drain on the stop signal (ADR-0067)."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import time
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import httpx
import pytest

from papaia_studio_core.serving import DrainState, drain_state, drain_timings, serve

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def state() -> Iterator[DrainState]:
    own = DrainState()
    yield own
    drain_state().reset()


def _app(state: DrainState) -> Callable[[dict[str, Any], Receive, Send], Awaitable[None]]:
    async def app(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["path"] == "/slow":
            await asyncio.sleep(0.6)
        status = 503 if scope["path"] == "/readyz" and state.draining else 200
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"x"})

    return app


def test_drain_timings_defaults_and_bounds() -> None:
    assert drain_timings({}) == (5.0, 20)
    assert drain_timings({"PAPAIA_STUDIO_CP_DRAIN_DELAY_S": "0"}, "PAPAIA_STUDIO_CP_") == (0.0, 20)
    for env in (
        {"PAPAIA_STUDIO_DRAIN_DELAY_S": "61"},
        {"PAPAIA_STUDIO_DRAIN_DELAY_S": "soon"},
        {"PAPAIA_STUDIO_SHUTDOWN_TIMEOUT_S": "0"},
    ):
        with pytest.raises(ValueError):  # noqa: PT011 - message names the variable
            drain_timings(env)


def test_state_begins_once() -> None:
    own = DrainState()
    assert own.begin() is True
    assert own.begin() is False
    own.reset()
    assert own.draining is False


async def test_first_signal_drains_then_stops_and_finishes_requests(state: DrainState) -> None:
    port = _free_port()
    task = asyncio.create_task(
        serve(
            _app(state),
            delay=0.4,
            shutdown_timeout=5,
            state=state,
            host="127.0.0.1",
            port=port,
            log_config=None,
            lifespan="on",
        )
    )
    base = f"http://127.0.0.1:{port}"
    async with httpx.AsyncClient(base_url=base, timeout=5) as client:
        for _ in range(100):
            try:
                if (await client.get("/readyz")).status_code == 200:  # noqa: PLR2004
                    break
            except httpx.TransportError:
                await asyncio.sleep(0.02)
        slow = asyncio.create_task(client.get("/slow"))
        await asyncio.sleep(0.05)
        started = time.monotonic()
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.sleep(0.05)
        assert state.draining
        # Still accepting during the delay, but no longer ready.
        assert (await client.get("/readyz")).status_code == 503  # noqa: PLR2004
        # The request in flight is finished, not cut.
        assert (await slow).status_code == 200  # noqa: PLR2004
        await asyncio.wait_for(task, 5)
        assert time.monotonic() - started >= 0.35  # noqa: PLR2004


async def test_extra_listener_serves_and_stops_with_the_first(state: DrainState) -> None:
    """A further listener answers on its own port and closes with the first one (ADR-0073)."""
    port, extra_port = _free_port(), _free_port()
    task = asyncio.create_task(
        serve(
            _app(state),
            delay=0.1,
            shutdown_timeout=5,
            state=state,
            extra_listeners=[(_app(state), {"port": extra_port})],
            host="127.0.0.1",
            port=port,
            log_config=None,
            lifespan="on",
        )
    )
    async with httpx.AsyncClient(timeout=5) as client:
        for target in (port, extra_port):
            for _ in range(100):
                try:
                    response = await client.get(f"http://127.0.0.1:{target}/readyz")
                    break
                except httpx.TransportError:
                    await asyncio.sleep(0.02)
            assert response.status_code == 200  # noqa: PLR2004
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(task, 5)
        with pytest.raises(httpx.TransportError):
            await client.get(f"http://127.0.0.1:{extra_port}/readyz")
