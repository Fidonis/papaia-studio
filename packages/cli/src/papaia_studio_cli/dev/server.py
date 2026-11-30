"""``papaia-studio dev``: local shell plus sandboxed app on a second origin.

Two origins on the loopback interface, served by one uvicorn instance with two
listening sockets and an ASGI dispatcher keyed on the local port:

* **shell origin** (``--port``): a minimal shell page with a frame bar, the
  ``@papaia-studio/sdk`` bridge from ``packages/sdk/dist``, a mock gateway fed from
  fixtures, and a server-sent-event stream for hot reload;
* **app origin** (``--port + 1``): the app directory with the production
  CSP, permissions policy and sandbox, framed only by the shell origin.

Different ports are different origins, so the app cannot touch the shell even
if the sandbox were weakened, just as in production with its separate
registrable domain. The app itself has no network access (``connect-src
'none'``); hot reload therefore runs in the shell, which replaces the iframe
*and* the bridge together, as PROTOCOL.md section 2.1 requires.

The runner binds to loopback only: it serves unreviewed code and must never be
reachable from the network.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import socket
import stat
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from html import escape
from importlib import resources
from pathlib import Path
from typing import Any, Final

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from papaia_studio_cli.dev.fixtures import DevState, load_dev_state
from papaia_studio_cli.dev.headers import (
    SANDBOX_TOKENS,
    app_headers,
    document_headers,
    shell_headers,
)
from papaia_studio_cli.errors import CliError
from papaia_studio_core.checks.bundle import normalize_bundle_path
from papaia_studio_core.checks.runtime import inject_prelude, prelude_path, prelude_source

__all__ = [
    "LOOPBACK",
    "DevServerConfig",
    "ReloadHub",
    "create_app_origin",
    "create_dispatcher",
    "create_shell_origin",
    "find_sdk_dist",
    "run_dev_server",
]

LOOPBACK: Final = "127.0.0.1"
_HEARTBEAT_SECONDS: Final = 15.0
_QUEUE_SIZE: Final = 16
_SDK_SUFFIXES: Final = frozenset({".js", ".map"})
_TYPES: Final = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".wasm": "application/wasm",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}


def _content_type(path: str) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in _TYPES:
        return _TYPES[suffix]
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


def find_sdk_dist() -> Path:
    """Location of the built ``@papaia-studio/sdk`` (ESM files)."""
    explicit = os.environ.get("PAPAIA_STUDIO_SDK_DIST")
    candidates: list[Path] = [Path(explicit)] if explicit else []
    candidates.append(Path(__file__).resolve().parent.parent / "_sdk")
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file() and (parent / "packages" / "sdk").is_dir():
            candidates.append(parent / "packages" / "sdk" / "dist")
            break
    for candidate in candidates:
        if (candidate / "bridge" / "index.js").is_file():
            return candidate
    raise CliError(
        "The papaia Studio SDK build was not found. In a source checkout run "
        "'npm run build -w @papaia-studio/sdk', or set PAPAIA_STUDIO_SDK_DIST to its dist "
        "directory."
    )


def _read_regular_file(root: Path, raw_path: str) -> bytes | None:
    """File below ``root`` addressed by a URL path, or ``None``.

    Rejects traversal, hidden path segments, symlinks anywhere on the way and
    anything that is not a regular file.
    """
    path = normalize_bundle_path(raw_path)
    if path is None or any(part.startswith(".") for part in path.split("/")):
        return None
    current = root
    for part in path.split("/"):
        current = current / part
        try:
            info = current.lstat()
        except OSError:
            return None
        if stat.S_ISLNK(info.st_mode):
            return None
    if not stat.S_ISREG(info.st_mode):
        return None
    try:
        return current.read_bytes()
    except OSError:
        return None


class ReloadHub:
    """Fan-out of reload notifications to connected shell pages."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str | None]] = set()
        self.generation = 0

    def publish(self, reason: str = "change") -> None:
        """Notify every subscriber; slow subscribers miss intermediate events."""
        self.generation += 1
        payload = json.dumps({"generation": self.generation, "reason": reason})
        for queue in list(self._subscribers):
            with suppress(asyncio.QueueFull):
                queue.put_nowait(payload)

    def close(self) -> None:
        """End all streams (on shutdown)."""
        for queue in list(self._subscribers):
            with suppress(asyncio.QueueFull):
                queue.put_nowait(None)

    async def stream(self, heartbeat: float = _HEARTBEAT_SECONDS) -> AsyncIterator[str]:
        """Server-sent events for one subscriber."""
        queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=_QUEUE_SIZE)
        self._subscribers.add(queue)
        try:
            yield "retry: 1000\n\n"
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=heartbeat)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if item is None:
                    return
                yield f"event: reload\ndata: {item}\n\n"
        finally:
            self._subscribers.discard(queue)

    @property
    def subscriber_count(self) -> int:
        """Number of connected shell pages."""
        return len(self._subscribers)


@dataclass(slots=True)
class DevServerConfig:
    """Settings of one development session."""

    app_dir: Path
    sdk_dist: Path
    shell_port: int
    app_port: int
    recorded: Path | None = None
    hub: ReloadHub = field(default_factory=ReloadHub)

    @property
    def shell_origin(self) -> str:
        """Origin of the shell page."""
        return f"http://{LOOPBACK}:{self.shell_port}"

    @property
    def app_origin(self) -> str:
        """Origin of the sandboxed app."""
        return f"http://{LOOPBACK}:{self.app_port}"

    def state(self) -> DevState:
        """Current manifest and fixtures (read fresh for every page load)."""
        return load_dev_state(self.app_dir, self.recorded)


def create_app_origin(config: DevServerConfig) -> Starlette:
    """ASGI app of the app origin: static files with production headers.

    HTML documents get the platform prelude as their first script and the
    CSP ``sandbox``, exactly as the app-host serves them.
    """
    headers = app_headers(config.shell_origin)
    doc_headers = document_headers(config.shell_origin)
    prelude = prelude_source(config.shell_origin)
    prelude_route = prelude_path(config.shell_origin)

    async def serve(request: Request) -> Response:
        raw = request.path_params.get("path", "")
        if f"/{raw}" == prelude_route:
            return Response(prelude, headers=headers, media_type="text/javascript")
        if raw in {"", "/"}:
            raw = config.state().entry
        data = await asyncio.to_thread(_read_regular_file, config.app_dir, raw)
        if data is None:
            return Response("Not found", status_code=404, headers=headers, media_type="text/plain")
        if raw.lower().endswith((".html", ".htm")):
            return Response(
                inject_prelude(data, prelude_route),
                headers=doc_headers,
                media_type=_content_type(raw),
            )
        return Response(data, headers=headers, media_type=_content_type(raw))

    return Starlette(routes=[Route("/{path:path}", serve, methods=["GET", "HEAD"])])


def _shell_html(config: DevServerConfig, state: DevState) -> str:
    name = escape(str(state.fixtures.get("app", {}).get("name", "App")))
    sandbox = " ".join(SANDBOX_TOKENS)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} (local development)</title>
<link rel="stylesheet" href="/_dev/static/shell.css">
<script type="module" src="/_dev/static/shell.js"></script>
</head>
<body>
<header class="frame-bar" role="banner">
  <span class="app-name" id="ty-app-name">{name}</span>
  <span class="status" title="Local development: data comes from fixtures">draft, local</span>
  <details class="access">
    <summary>Data access</summary>
    <ul id="ty-scopes"></ul>
  </details>
  <span class="reload" id="ty-reload" aria-live="polite"></span>
</header>
<div id="ty-problems" class="problems" role="alert" hidden></div>
<div id="ty-notices" class="notices" aria-live="polite"></div>
<main id="ty-stage" class="stage" data-sandbox="{sandbox}"
      data-app-origin="{escape(config.app_origin)}"></main>
</body>
</html>
"""


def create_shell_origin(config: DevServerConfig) -> Starlette:
    """ASGI app of the shell origin."""
    headers = shell_headers(config.app_origin)
    static_root = resources.files("papaia_studio_cli.dev") / "static"

    async def index(_: Request) -> Response:
        state = await asyncio.to_thread(config.state)
        return Response(
            _shell_html(config, state), headers=headers, media_type="text/html; charset=utf-8"
        )

    async def dev_config(_: Request) -> Response:
        state = await asyncio.to_thread(config.state)
        return JSONResponse(state.to_config(config.app_origin), headers=headers)

    async def events(_: Request) -> Response:
        stream_headers = dict(headers) | {"x-accel-buffering": "no"}
        return StreamingResponse(
            config.hub.stream(), media_type="text/event-stream", headers=stream_headers
        )

    async def static(request: Request) -> Response:
        name = request.path_params["name"]
        if name not in {"shell.js", "shell.css"}:
            return Response("Not found", status_code=404, headers=headers)
        data = (static_root / name).read_bytes()
        return Response(data, headers=headers, media_type=_content_type(name))

    async def not_found(_: Request) -> Response:
        return Response("Not found", status_code=404, headers=headers, media_type="text/plain")

    async def sdk(request: Request) -> Response:
        raw = request.path_params["path"]
        if Path(raw).suffix not in _SDK_SUFFIXES:
            return Response("Not found", status_code=404, headers=headers)
        data = await asyncio.to_thread(_read_regular_file, config.sdk_dist, raw)
        if data is None:
            return Response("Not found", status_code=404, headers=headers)
        return Response(data, headers=headers, media_type=_content_type(raw))

    return Starlette(
        routes=[
            Route("/", index),
            # Deep links set by `ui.navigate` survive a browser reload.
            Route("/a/{rest:path}", index),
            Route("/_dev/config.json", dev_config),
            Route("/_dev/events", events),
            Route("/_dev/static/{name}", static),
            Route("/_sdk/{path:path}", sdk),
            Route("/{rest:path}", not_found),
        ]
    )


ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def create_dispatcher(config: DevServerConfig) -> ASGIApp:
    """One ASGI app that routes by the local port the request arrived on."""
    shell = create_shell_origin(config)
    app = create_app_origin(config)

    async def dispatch(scope: Scope, receive: Receive, send: Send) -> None:
        server = scope.get("server")
        port = server[1] if isinstance(server, tuple | list) and len(server) > 1 else None
        target = app if port == config.app_port else shell
        await target(scope, receive, send)

    return dispatch


def _bind(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((LOOPBACK, port))
    except OSError as exc:
        sock.close()
        raise CliError(f"Port {port} is already in use. Choose another one with --port.") from exc
    sock.listen(128)
    sock.setblocking(False)
    return sock


# How long the native watcher blocks per round. It bounds the start-up wait:
# the first round that returns, with or without changes, proves that the
# watch is registered with the operating system.
_WATCH_ROUND_MS: Final = 200


async def _watch(
    config: DevServerConfig,
    stop: asyncio.Event,
    notify: Callable[[], None],
    armed: asyncio.Event,
) -> None:
    from watchfiles import awatch  # noqa: PLC0415 - optional at import time, heavy native module

    paths = [str(config.app_dir)]
    if config.recorded is not None:
        paths.append(str(config.recorded))
    async for changes in awatch(
        *paths,
        stop_event=stop,
        debounce=150,
        rust_timeout=_WATCH_ROUND_MS,
        yield_on_timeout=True,
    ):
        armed.set()
        if changes:
            config.hub.publish()
            notify()


async def _arm_watcher(watcher: asyncio.Task[None], armed: asyncio.Event) -> None:
    """Wait until the file watch is registered; re-raise if the watcher failed first."""
    signal = asyncio.create_task(armed.wait())
    try:
        await asyncio.wait({signal, watcher}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        signal.cancel()
    if watcher.done() and not armed.is_set():
        watcher.result()
        raise CliError("The file watcher stopped before it started watching.")


async def run_dev_server(config: DevServerConfig, on_reload: Callable[[], None]) -> None:
    """Serve until interrupted; ``on_reload`` is called after each detected change.

    The origins only start answering once the file watch is registered, so a
    change made after the first successful request is always detected.
    """
    import uvicorn  # noqa: PLC0415 - only needed when the runner actually starts

    sockets = [_bind(config.shell_port), _bind(config.app_port)]
    server = uvicorn.Server(
        uvicorn.Config(
            create_dispatcher(config),
            log_level="warning",
            lifespan="off",
            timeout_graceful_shutdown=1,
        )
    )
    stop = asyncio.Event()
    armed = asyncio.Event()
    watcher = asyncio.create_task(_watch(config, stop, on_reload, armed))
    try:
        await _arm_watcher(watcher, armed)
        await server.serve(sockets=sockets)
    finally:
        stop.set()
        config.hub.close()
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher
        for sock in sockets:
            sock.close()


def describe(config: DevServerConfig) -> dict[str, Any]:
    """Summary printed by the CLI on start."""
    return {"shell": config.shell_origin + "/", "app": config.app_origin + "/"}
