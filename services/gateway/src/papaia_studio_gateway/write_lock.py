"""Refuse writing requests while the platform is updated (ADR-0100).

The core sets a write lock before it saves the data of a staged update. What
is written after that point would be missing if the update were rolled back, so
the platform's rule is: nothing is changed or sent, reading, signing in and
asking a model go on.

This middleware is the gateway's half for plain HTTP requests: while the lock
is on, every request that is not ``GET``, ``HEAD`` or ``OPTIONS`` ends with
``503``, unless it stands in the closed list :data:`EXEMPT`. A new writing
route is therefore refused until somebody decides otherwise; a test walks all
registered routes and names those on neither side. App calls
(``/gw/v1/rpc``) are on the list because the RPC service decides them one by
one: a page may read during an update, and must not save.

The refusal comes before session, body and rate limit, and says nothing about
the caller or the target. Which text it carries follows ``Accept-Language``:
no session is read.
"""

from __future__ import annotations

from typing import Final

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from papaia_studio_gateway.errors import UPDATE_RETRY_AFTER
from papaia_studio_gateway.halt import (
    MODULE_CODE,
    REASON,
    UPDATE_MODULE_CODE,
    UPDATE_REASON,
    Effect,
    HaltGuard,
)
from papaia_studio_gateway.messages import message
from papaia_studio_gateway.rpc import browser_language

__all__ = ["EXEMPT", "WriteLock", "stopped_problem"]

_SAFE: Final = frozenset({"GET", "HEAD", "OPTIONS"})

#: ``POST`` paths that go on during an update. Everything here changes no data
#: a person entered; the exception is the emergency stop, which must always work.
EXEMPT: Final = frozenset(
    {
        # Signing in and out: sessions, and the sign-in of a command line or chat client.
        "/gw/v1/auth/logout",
        "/gw/v1/auth/backchannel-logout",
        "/auth/logout",
        "/gw/v1/oauth/device_authorization",
        "/gw/v1/oauth/device",
        "/gw/v1/oauth/token",
        "/gw/v1/oauth/introspect",
        "/gw/v1/oauth/revoke",
        # Opening an app, and its calls: the RPC service decides per effect.
        "/gw/v1/frames",
        "/gw/v1/rpc",
        "/gw/v1/security-events",
        # Asking a model, and asking the policy: the answer is all that comes of it.
        "/gw/v1/speech",
        "/gw/v1/builder/chat",
        "/gw/v1/builder/screens",
        "/gw/v1/builder/knowledge-hints",
        "/gw/v1/admin/simulate",
        # The frame's own forms (menu width, language, colours): a cookie or a redirect.
        "/_kit/sidebar",
        "/_kit/appearance",
        "/_kit/language",
        # The assistant's questions: read-only tools.
        "/gw/v1/assistant/mcp",
        # An emergency stop must always work.
        "/api/v1/killswitches",
    }
)

_NO_STORE: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_TITLES: Final = {REASON: "Platform halted", UPDATE_REASON: "Platform update"}
_MODULE_CODES: Final = {REASON: MODULE_CODE, UPDATE_REASON: UPDATE_MODULE_CODE}


def stopped_problem(reason: str, locale: str | None) -> JSONResponse:
    """The ``503`` for a request the platform stops: halt or update (``HaltGuard.stops``)."""
    headers = dict(_NO_STORE)
    if reason == UPDATE_REASON:
        # An update ends by itself within minutes; a halt lasts until somebody lifts it.
        headers["Retry-After"] = str(UPDATE_RETRY_AFTER)
    return JSONResponse(
        {
            "type": "about:blank",
            "title": _TITLES[reason],
            "status": 503,
            "code": reason,
            "module_code": _MODULE_CODES[reason],
            "message_key": f"gateway.{reason}",
            "detail": message(f"gateway.{reason}", locale),
        },
        status_code=503,
        media_type="application/problem+json",
        headers=headers,
    )


class WriteLock:
    """Pure ASGI middleware: writes end with ``503`` while the platform is updated."""

    def __init__(self, app: ASGIApp, *, halt: HaltGuard) -> None:
        self._app = app
        self._halt = halt

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass on reads and the exempt paths; refuse every other request during an update."""
        if (
            scope["type"] != "http"
            or scope["method"] in _SAFE
            or (scope["method"] == "POST" and scope["path"] in EXEMPT)
            or not self._halt.updating()
        ):
            await self._app(scope, receive, send)
            return
        # With a halt on top the person reads about the halt: it wins (HaltGuard.stops).
        reason = self._halt.stops(Effect.WRITE) or UPDATE_REASON
        locale = browser_language(Headers(scope=scope).get("accept-language"))
        await stopped_problem(reason, locale)(scope, receive, send)
