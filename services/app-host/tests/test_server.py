"""End-to-end over a real socket with uvicorn.

The ASGI tests construct ``raw_path`` themselves; this test sends raw request
lines so that the server's own parsing (and any normalisation it might do)
is part of what is verified.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from papaia_studio_app_host.__main__ import MAX_HEADER_BYTES, build_app
from papaia_studio_app_host.config import Settings

DIGEST = "a" * 64


@pytest.fixture
def server(bundle_root: Path, tmp_path: Path) -> Iterator[int]:
    kill_file = tmp_path / "kill.json"
    kill_file.write_text(json.dumps({"version": 1, "tenants": [], "releases": []}))
    settings = Settings.from_env(
        {
            "PAPAIA_STUDIO_SHELL_ORIGIN": "https://tools.example.com",
            "PAPAIA_STUDIO_BUNDLE_PATH": str(bundle_root),
            "PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE": str(kill_file),
        }
    )
    config = uvicorn.Config(
        build_app(settings),
        host="127.0.0.1",
        port=0,
        log_config=None,
        access_log=False,
        server_header=False,
        h11_max_incomplete_event_size=MAX_HEADER_BYTES,
        lifespan="on",
    )
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        if time.monotonic() > deadline:  # pragma: no cover - environment failure
            raise RuntimeError("server did not start")
        time.sleep(0.02)
    port: int = srv.servers[0].sockets[0].getsockname()[1]
    yield port
    srv.should_exit = True
    thread.join(timeout=10)


def _raw(port: int, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
        conn.sendall(request)
        chunks = []
        while chunk := conn.recv(65536):
            chunks.append(chunk)
    return b"".join(chunks)


def _get(port: int, target: str, method: str = "GET", extra: bytes = b"") -> bytes:
    return _raw(
        port,
        f"{method} {target} HTTP/1.1\r\nHost: u.example\r\nConnection: close\r\n".encode()
        + extra
        + b"\r\n",
    )


def test_serves_bundle_over_socket(server: int) -> None:
    response = _get(server, f"/a/acme/{DIGEST}/index.html", extra=b"Sec-Fetch-Dest: iframe\r\n")
    head, _, body = response.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200")
    assert b"connect-src 'none'" in head
    assert b"server:" not in head.lower()
    assert body.startswith(b"<!doctype html>")


@pytest.mark.parametrize(
    "target",
    [
        f"/a/acme/{DIGEST}/../../../secret.txt",
        f"/a/acme/{DIGEST}/%2e%2e/%2e%2e/%2e%2e/secret.txt",
        f"/a/acme/{DIGEST}/..%2f..%2f..%2fsecret.txt",
        f"/a/acme/{DIGEST}/%252e%252e/secret.txt",
        f"/a/acme/{DIGEST}/%c0%ae%c0%ae/secret.txt",
        f"/a/acme/{DIGEST}/link.txt",
        "/a/acme/" + "c" * 64 + "/secret.txt",
    ],
)
def test_traversal_over_socket(server: int, target: str) -> None:
    response = _get(server, target)
    assert response.startswith(b"HTTP/1.1 404")
    assert b"TOP SECRET" not in response


def test_body_rejected_over_socket(server: int) -> None:
    response = _raw(
        server,
        f"GET /a/acme/{DIGEST}/index.html HTTP/1.1\r\nHost: u\r\nConnection: close\r\n".encode()
        + b"Content-Length: 5\r\n\r\nhello",
    )
    assert response.startswith(b"HTTP/1.1 413")


def test_oversized_headers_rejected(server: int) -> None:
    response = _get(
        server, f"/a/acme/{DIGEST}/index.html", extra=b"X-Big: " + b"x" * 20000 + b"\r\n"
    )
    assert response.startswith(b"HTTP/1.1 431")


def test_head_over_socket(server: int) -> None:
    response = _get(server, f"/a/acme/{DIGEST}/app.js", method="HEAD")
    head, _, body = response.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200")
    assert b"content-length: 19" in head.lower()
    assert body == b""
