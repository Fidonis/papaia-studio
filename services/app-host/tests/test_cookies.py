"""The app-host neither receives nor sets cookies (security §4.1 (2), STU-25-A7).

Without a second domain the app-host shares the site with the platform, so a
platform cookie with a ``Domain`` attribute could reach it. Whatever arrives,
the app-host drops the ``Cookie`` header before any handling and never sends
``Set-Cookie``, in both operating modes.
"""

from __future__ import annotations

from collections.abc import Callable, MutableMapping
from typing import Any

import pytest
from starlette.responses import Response

from papaia_studio_app_host.app import AppHost
from papaia_studio_app_host.killlist import KillListMonitor

BASE = f"/a/acme/{'a' * 64}/"
COOKIE = (b"cookie", b"__Host-ty_session=secret-session; ty_csrf=abc")

AppFactory = Callable[..., AppHost]


@pytest.fixture
async def app(make_app: AppFactory, monitor: KillListMonitor) -> AppHost:
    assert await monitor.refresh()
    return make_app()


def _scope(path: str, headers: list[tuple[bytes, bytes]]) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "server": ("apps.example.com", 443),
        "client": ("192.0.2.1", 1234),
    }


async def _run(app: AppHost, scope: dict[str, Any]) -> list[MutableMapping[str, Any]]:
    messages: list[MutableMapping[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(message)

    await app(scope, receive, send)
    return messages


@pytest.mark.parametrize(
    "path", [f"{BASE}index.html", f"{BASE}app.js", "/healthz", "/readyz", "/nothing-here"]
)
async def test_incoming_cookies_are_dropped_before_handling(app: AppHost, path: str) -> None:
    scope = _scope(path, [(b"sec-fetch-dest", b"iframe"), COOKIE])
    messages = await _run(app, scope)
    assert all(name != b"cookie" for name, _ in scope["headers"])
    start = messages[0]
    assert all(name.lower() != b"set-cookie" for name, _ in start["headers"])


async def test_a_cookie_changes_nothing_in_the_answer(app: AppHost, asgi: Any) -> None:
    plain = await asgi(app, f"{BASE}index.html".encode())
    with_cookie = await asgi(app, f"{BASE}index.html".encode(), headers=[COOKIE])
    assert with_cookie.status == plain.status == 200
    assert with_cookie.body == plain.body
    assert with_cookie.headers == plain.headers
    assert "set-cookie" not in with_cookie.headers


async def test_no_response_ever_sets_a_cookie(
    app: AppHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def handle(scope: Any) -> Response:
        del scope
        response = Response("x")
        response.set_cookie("tracker", "1", domain="example.com")
        return response

    monkeypatch.setattr(app, "_handle", handle)
    messages = await _run(app, _scope("/healthz", []))
    assert all(name.lower() != b"set-cookie" for name, _ in messages[0]["headers"])
