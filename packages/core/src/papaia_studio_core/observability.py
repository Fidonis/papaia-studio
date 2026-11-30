"""Shared log format and request ids for every papaia Studio service (OPS-05).

Why this lives in ``papaia_studio_core``: all services must emit the same JSON
line shape and propagate the same request id, otherwise log shippers need a
parser per component and a request cannot be followed from the gateway into
the control plane or a connector. The module has no I/O of its own; it only
configures the standard :mod:`logging` machinery and provides a plain ASGI
middleware (no web framework dependency).

Privacy rules (spec section 7, works-council promises):

* Log lines never contain exception *messages* or tracebacks. Database and
  HTTP client errors routinely quote payload values (``Key (email)=(...)
  already exists``); only the exception type and the raising code location
  are written.
* ``extra`` fields are written only when they are scalars; callers must not
  pass identifiers, payloads or exception text in them.
* The request id is random per request and carries no user information.

W3C Trace Context: the same middleware binds a ``traceparent``. A service
that trusts its callers adopts the caller's trace id; the gateway (edge)
starts a new trace for every request, so browsers cannot choose or join
traces. Outbound HTTP clients add the header through
:func:`inject_trace_headers` (an ``httpx`` request hook). Trace ids are
random and carry no user information either.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import secrets
import sys
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any, Literal, override

__all__ = [
    "REQUEST_ID_HEADER",
    "JsonFormatter",
    "RequestIdMiddleware",
    "TextFormatter",
    "TRACEPARENT_HEADER",
    "configure_logging",
    "current_request_id",
    "current_traceparent",
    "inject_trace_headers",
    "new_request_id",
    "set_request_id",
]

REQUEST_ID_HEADER = "X-Request-Id"
TRACEPARENT_HEADER = "traceparent"
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
_trace: contextvars.ContextVar[tuple[str, str, str] | None] = contextvars.ContextVar(
    "papaia_studio_trace", default=None
)
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "papaia_studio_request_id", default=None
)

#: Attributes every ``LogRecord`` has; anything else came from ``extra``.
_STANDARD_ATTRS = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys()
    | {"message", "asctime", "taskName"}
)

LogFormat = Literal["json", "text"]


def new_request_id() -> str:
    """A fresh random request id (128 bit, hex)."""
    return secrets.token_hex(16)


def current_request_id() -> str:
    """Request id of the running request; a fresh one outside a request."""
    value = _request_id.get()
    if value is None:
        value = new_request_id()
        _request_id.set(value)
    return value


def set_request_id(value: str | None) -> contextvars.Token[str | None]:
    """Bind ``value`` (validated) or a fresh id to the current context."""
    valid = value if value is not None and _REQUEST_ID_PATTERN.fullmatch(value) else None
    return _request_id.set(valid or new_request_id())


def _new_trace(incoming: str | None) -> tuple[str, str, str]:
    """``(trace id, span id of this service, flags)`` from a valid incoming header."""
    match = _TRACEPARENT.fullmatch(incoming.strip().lower()) if incoming else None
    if match and match.group(1) != "0" * 32 and match.group(2) != "0" * 16:
        return match.group(1), secrets.token_hex(8), match.group(3)
    return secrets.token_hex(16), secrets.token_hex(8), "01"


def current_traceparent() -> str:
    """``traceparent`` for an outbound call (this service's span as parent)."""
    value = _trace.get()
    if value is None:
        value = _new_trace(None)
        _trace.set(value)
    trace_id, span_id, flags = value
    return f"00-{trace_id}-{span_id}-{flags}"


async def inject_trace_headers(request: Any) -> None:
    """``httpx`` request hook: add ``traceparent`` unless the caller set one."""
    if TRACEPARENT_HEADER not in request.headers:
        request.headers[TRACEPARENT_HEADER] = current_traceparent()


def _exception_location(record: logging.LogRecord) -> str | None:
    if not record.exc_info or record.exc_info[2] is None:
        return None
    tb = record.exc_info[2]
    while tb.tb_next is not None:
        tb = tb.tb_next
    code = tb.tb_frame.f_code
    return f"{code.co_filename.rsplit('/', 1)[-1]}:{tb.tb_lineno}"


def _fields(record: logging.LogRecord) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "level": record.levelname.lower(),
        "logger": record.name,
        "msg": record.getMessage(),
    }
    request_id = _request_id.get()
    if request_id is not None:
        entry["request_id"] = request_id
    trace = _trace.get()
    if trace is not None:
        entry["trace_id"] = trace[0]
    if record.exc_info and record.exc_info[0] is not None:
        entry["exc_type"] = record.exc_info[0].__name__
        location = _exception_location(record)
        if location is not None:
            entry["exc_at"] = location
    for key, value in vars(record).items():
        if key in _STANDARD_ATTRS or key.startswith("_") or key in entry:
            continue
        if value is None or isinstance(value, str | int | float | bool):
            entry[key] = value
    return entry


class JsonFormatter(logging.Formatter):
    """One JSON object per line; no exception messages or tracebacks."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        entry = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), **_fields(record)}
        return json.dumps(entry, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    """Human-readable variant with the same privacy rules as :class:`JsonFormatter`."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        fields = _fields(record)
        head = (
            f"{self.formatTime(record, '%Y-%m-%dT%H:%M:%S%z')} {fields.pop('level').upper()} "
            f"{fields.pop('logger')} {fields.pop('msg')}"
        )
        rest = " ".join(f"{k}={v}" for k, v in fields.items())
        return f"{head} {rest}".rstrip()


def configure_logging(level: str = "info", fmt: str = "json") -> None:
    """Install one stderr handler on the root logger (idempotent).

    ``uvicorn``'s own loggers propagate to the root logger so that its error
    messages share the format; its access logger is silenced because request
    paths and client addresses must not be logged (works-council promise).
    """
    if fmt not in {"json", "text"}:
        raise ValueError("log format must be json or text")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers[:] = []
    access.propagate = False
    access.disabled = True


Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
AsgiApp = Callable[[Scope, Receive, Send], Awaitable[None]]


class RequestIdMiddleware:
    """Bind a request id to every HTTP request and echo it in the response.

    ``trust_incoming`` decides whether an ``X-Request-Id`` sent by the caller
    is adopted. Edge services (the gateway) set it to ``False`` so browsers
    cannot choose ids; internal services adopt the id the gateway forwards so
    one request can be followed across components.
    """

    def __init__(self, app: AsgiApp, *, trust_incoming: bool) -> None:
        self._app = app
        self._trust_incoming = trust_incoming

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        incoming: str | None = None
        incoming_trace: str | None = None
        if self._trust_incoming:
            for name, value in scope.get("headers", ()):
                lowered = name.lower()
                if lowered == b"x-request-id" and incoming is None:
                    incoming = value.decode("latin-1")
                elif lowered == b"traceparent" and incoming_trace is None:
                    incoming_trace = value.decode("latin-1")
        token = set_request_id(incoming)
        trace_token = _trace.set(_new_trace(incoming_trace))
        request_id = current_request_id()

        async def send_with_id(message: Message) -> None:
            if message.get("type") == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self._app(scope, receive, send_with_id)
        finally:
            _trace.reset(trace_token)
            _request_id.reset(token)
