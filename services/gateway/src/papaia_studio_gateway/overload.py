"""Global overload guard of the gateway (ADR-0067).

Per-person and per-app rate limits (:mod:`papaia_studio_gateway.ratelimit`)
protect against one noisy caller. They do not help when the whole platform is
overloaded: every request then waits for a database connection, the waits
grow, and the gateway answers late or not at all. The guard sheds load early
and cheaply instead: while more requests are in flight than
``PAPAIA_STUDIO_OVERLOAD_MAX_IN_FLIGHT``, or more requests wait for a
database connection than ``PAPAIA_STUDIO_OVERLOAD_MAX_DB_WAITING``, a new
request is answered ``429`` with ``Retry-After`` before it touches the
database. The answer is the protocol's ``rate_limited`` envelope with the
reason code ``overloaded``, so the SDK's retry policy and the console's
message apply unchanged.

Never shed: health probes, metrics, the published keys (connectors verify
tokens with them) and the sign-out routes (they end sessions and so lower the
load). A shed request is not an error of the availability objective.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any

from papaia_studio_gateway.errors import ErrorCode, RpcError

__all__ = ["OverloadGuard", "OverloadLimits", "OverloadStats"]

logger = logging.getLogger(__name__)

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_NEVER_SHED_EXACT = frozenset(
    {
        "/healthz",
        "/readyz",
        "/metrics",
        "/.well-known/jwks.json",
        "/.well-known/security.txt",
        "/gw/v1/auth/logout",
        "/gw/v1/auth/backchannel-logout",
    }
)


@dataclass(frozen=True, slots=True)
class OverloadLimits:
    """Bounds of the guard; ``0`` disables a bound."""

    max_in_flight: int = 512
    max_db_waiting: int = 32
    retry_after_s: int = 5


@dataclass(slots=True)
class OverloadStats:
    """Counters for the metrics endpoint (no labels beyond the reason)."""

    in_flight: int = 0
    shed: dict[str, int] = field(default_factory=lambda: {"in_flight": 0, "db_waiting": 0})


class OverloadGuard:
    """Pure ASGI middleware: count requests in flight and shed above the bounds."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        limits: OverloadLimits,
        stats: OverloadStats,
        db_waiting: Callable[[], int] | None = None,
    ) -> None:
        self._app = app
        self._limits = limits
        self._stats = stats
        self._db_waiting = db_waiting

    def _reason(self) -> str | None:
        limits = self._limits
        if limits.max_in_flight and self._stats.in_flight >= limits.max_in_flight:
            return "in_flight"
        if limits.max_db_waiting and self._db_waiting is not None:
            try:
                waiting = self._db_waiting()
            except Exception:  # noqa: BLE001 - a failed sample sheds nothing
                return None
            if waiting > limits.max_db_waiting:
                return "db_waiting"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path", "") in _NEVER_SHED_EXACT:
            await self._app(scope, receive, send)
            return
        reason = self._reason()
        if reason is not None:
            self._stats.shed[reason] = self._stats.shed.get(reason, 0) + 1
            logger.warning("overloaded: shedding a request", extra={"reason": reason})
            await _shed(send, self._limits.retry_after_s)
            return
        self._stats.in_flight += 1
        try:
            await self._app(scope, receive, send)
        finally:
            self._stats.in_flight -= 1


async def _shed(send: Send, retry_after: int) -> None:
    import json  # noqa: PLC0415 - only on the shedding path

    error = RpcError(
        ErrorCode.RATE_LIMITED,
        f"gateway.{ErrorCode.RATE_LIMITED.value}",
        retry_after,
        "overloaded",
        None,
        ("overloaded",),
    )
    body = json.dumps(error.envelope()).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 429,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
                (b"retry-after", str(retry_after).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
