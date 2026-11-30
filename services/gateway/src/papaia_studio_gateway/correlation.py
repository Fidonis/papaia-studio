"""Correlation id of a request (``X-Papaia-Correlation-Id``, kit ``papaia_kit.correlation``).

The gateway is the edge: it accepts a valid id from the caller (the shell may
send one) and replaces a missing, invalid or ambiguous one with a new UUIDv7.
The replaced value is never stored or logged. The accepted id is bound to the
request, echoed in the response, sent to every connector (header and MCP
``_meta``) and written into every audit row of the request (STU-05, PLT-19).
"""

from __future__ import annotations

import contextvars

from papaia_kit.correlation import (
    CORRELATION_HEADER,
    correlation_id_from_headers,
    new_correlation_id,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

__all__ = ["CorrelationIdMiddleware", "current_correlation_id"]

_current: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "papaia_studio_correlation_id", default=None
)
_HEADER = CORRELATION_HEADER.lower().encode("ascii")


def current_correlation_id() -> str:
    """The accepted correlation id of the running request; a new one outside a request."""
    value = _current.get()
    if value is None:
        value = new_correlation_id()
        _current.set(value)
    return value


class CorrelationIdMiddleware:
    """Accept or create the correlation id of each HTTP request and echo it."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        headers = [
            (name.decode("latin-1"), value.decode("latin-1"))
            for name, value in scope.get("headers", ())
            if name.lower() == _HEADER
        ]
        value = correlation_id_from_headers(headers)
        token = _current.set(value)

        async def send_with_id(message: Message) -> None:
            if message.get("type") == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if k.lower() != _HEADER]
                kept.append((_HEADER, value.encode("ascii")))
                message["headers"] = kept
            await send(message)

        try:
            await self._app(scope, receive, send_with_id)
        finally:
            _current.reset(token)
