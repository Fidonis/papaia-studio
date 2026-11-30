"""ASGI middleware: request size limit, security headers and the erasure start check.

Pure ASGI (no ``BaseHTTPMiddleware``) so streaming responses and background
work are not buffered and exceptions keep their original tracebacks.
"""

from __future__ import annotations

from papaia_kit.erasure import ModuleNotReadyError, StartGate
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from papaia_studio_control_plane.errors import problem_response

__all__ = ["BodySizeLimitMiddleware", "SecurityHeadersMiddleware", "StartCheckMiddleware"]

#: Served while the database is behind the erasure journal: the probes (they
#: report the state) and the core's lifecycle actions (they end it).
START_CHECK_EXEMPT = frozenset({"/healthz", "/readyz", "/metrics", "/internal/lifecycle"})

_SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
}


class _TooLargeError(Exception):
    pass


class BodySizeLimitMiddleware:
    """Reject bodies above ``limit`` bytes with 413 (declared or streamed)."""

    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI call."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = -1
                if declared < 0 or declared > self.limit:
                    await self._reject(scope, receive, send)
                    return
        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.limit:
                    raise _TooLargeError
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLargeError:
            if started:
                raise
            await self._reject(scope, receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = problem_response(
            413, "payload_too_large", f"Request bodies are limited to {self.limit} bytes."
        )
        await response(scope, receive, send)


class SecurityHeadersMiddleware:
    """Add defensive headers to every HTTP response (JSON API, never framed)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI call."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _SECURITY_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, with_headers)


class StartCheckMiddleware:
    """Refuse every request while the database is behind the erasure journal (§4.9 (2)).

    A database from an older state (a VM backup played back without
    ``papaia-ctl restore``) would serve data deleted since. Until the core
    replays the journal, every request ends in 503 ``PK-UPSTREAM-001`` with
    ``Retry-After``; only the probes and ``/internal/lifecycle`` pass.
    """

    def __init__(self, app: ASGIApp, gate: StartGate) -> None:
        self.app = app
        self.gate = gate

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI call."""
        if scope["type"] != "http" or scope.get("path") in START_CHECK_EXEMPT:
            await self.app(scope, receive, send)
            return
        try:
            self.gate.require_ready()
        except ModuleNotReadyError as exc:
            envelope = exc.envelope(None, lang="en")
            response = JSONResponse(
                envelope.to_dict(), status_code=envelope.status, headers=envelope.http_headers()
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
