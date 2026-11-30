"""Shared fixtures: a bundle store on disk, a controllable kill list and an ASGI caller."""

from __future__ import annotations

import os
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from papaia_studio_app_host.app import AppHost
from papaia_studio_app_host.csp import DEFAULT_TEMPLATE
from papaia_studio_app_host.killlist import KillList, KillListError, KillListMonitor
from papaia_studio_app_host.store import FilesystemBundleStore

TENANT = "acme"
DIGEST = "a" * 64
OTHER_DIGEST = "b" * 64
SHELL = "https://tools.example.com"

FILES: dict[str, bytes] = {
    "index.html": b"<!doctype html><title>t</title><script src=app.js></script>",
    "app.js": b"console.log('app');",
    "mod.mjs": b"export const x = 1;",
    "style.css": b"body{color:red}",
    "data.json": b'{"a":1}',
    "icon.svg": b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
    "logo.png": b"\x89PNG\r\n\x1a\n",
    "photo.jpg": b"\xff\xd8\xff",
    "photo.jpeg": b"\xff\xd8\xff",
    "img.webp": b"RIFF....WEBP",
    "font.woff2": b"wOF2",
    "favicon.ico": b"\x00\x00\x01\x00",
    "notes.txt": b"hello",
    "README.md": b"# readme",
    "assets/deep/x.js": b"1;",
    # Not on the allowlist:
    "server.php": b"<?php ?>",
    "archive.zip": b"PK",
    "Makefile": b"all:",
    "page.HTML": b"<p>",
    "map.js.map": b"{}",
    ".hidden.js": b"1;",
}


@dataclass
class FakeSource:
    """A kill list source whose result the test controls."""

    result: KillList | None = field(default_factory=KillList)
    calls: int = 0
    closed: bool = False

    async def fetch(self, current: KillList | None) -> KillList:
        del current
        self.calls += 1
        if self.result is None:
            raise KillListError("unavailable")
        return self.result

    async def aclose(self) -> None:
        self.closed = True


@dataclass
class Clock:
    """Manually advanced monotonic clock."""

    now: float = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def bundle_root(tmp_path: Path) -> Path:
    root = tmp_path / "bundles"
    base = root / TENANT / DIGEST
    for rel, content in FILES.items():
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    (base / "emptydir.js").mkdir()
    (base / "sub").mkdir()
    (base / "sub" / "inner.js").write_bytes(b"inner;")
    (root / TENANT / OTHER_DIGEST).mkdir(parents=True)
    (root / TENANT / OTHER_DIGEST / "index.html").write_bytes(b"<p>other</p>")
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"TOP SECRET")
    os.symlink(secret, base / "link.txt")
    os.symlink(base / "sub", base / "linkdir")
    os.symlink(tmp_path, root / TENANT / ("c" * 64))
    return root


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def monitor(source: FakeSource, clock: Clock) -> KillListMonitor:
    return KillListMonitor(source, poll_interval=1.0, max_staleness=10.0, clock=clock)


@pytest.fixture
def make_app(bundle_root: Path, monitor: KillListMonitor) -> Callable[..., AppHost]:
    def factory(**kwargs: Any) -> AppHost:
        params: dict[str, Any] = {
            "store": FilesystemBundleStore(bundle_root, max_file_bytes=1024 * 1024),
            "monitor": monitor,
            "shell_origin": SHELL,
            "csp_template": DEFAULT_TEMPLATE,
        }
        params.update(kwargs)
        return AppHost(**params)

    return factory


@dataclass
class Result:
    status: int
    headers: dict[str, str]
    body: bytes


async def call(
    app: AppHost,
    raw_path: bytes,
    *,
    method: str = "GET",
    headers: list[tuple[bytes, bytes]] | None = None,
    query: bytes = b"",
    fetch_dest: bytes | None = b"iframe",
) -> Result:
    """Invoke the ASGI app with an exact raw path (no client-side normalisation).

    Requests carry ``Sec-Fetch-Dest: iframe`` like the shell's frame unless
    ``fetch_dest`` says otherwise (``None`` sends no fetch metadata).
    """
    headers = list(headers or [])
    if fetch_dest is not None:
        headers.append((b"sec-fetch-dest", fetch_dest))
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": raw_path.decode("latin-1"),
        "raw_path": raw_path,
        "query_string": query,
        "headers": headers,
        "server": ("usercontent.example", 443),
        "client": ("192.0.2.1", 1234),
    }
    messages: list[MutableMapping[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(message)

    await app(scope, receive, send)
    start = messages[0]
    body = b"".join(m.get("body", b"") for m in messages[1:])
    hdrs = {k.decode("latin-1"): v.decode("latin-1") for k, v in start["headers"]}
    return Result(start["status"], hdrs, body)


AsgiCall = Callable[..., Any]


@pytest.fixture
def asgi() -> AsgiCall:
    """The raw ASGI caller (fixtures are the importable surface of conftest)."""
    return call
