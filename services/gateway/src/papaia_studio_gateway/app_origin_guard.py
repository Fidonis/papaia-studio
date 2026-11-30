"""Refuse state-changing requests from app origins (security §4.1 (3), STU-25-A7).

App code runs only in a sandboxed frame on the app origin and has no business
calling the gateway: its data path is the ``postMessage`` bridge, and the shell
calls the gateway from the console origin. Without a second domain the app
host is the same site as the console, so ``SameSite`` cookies alone would not
stop a request from there (E-20). This middleware therefore refuses every
request with a method other than ``GET``, ``HEAD`` or ``OPTIONS`` whose
``Origin`` is

- the app origin or a per-app host below it (``<app>.apps.<domain>``), or
- ``null``, the opaque origin of a sandboxed frame without
  ``allow-same-origin``,

or that carries no ``Origin`` but ``Sec-Fetch-Site: same-site``: without a
second domain the app host is the same site, and a browser write without an
``Origin`` cannot show it came from elsewhere. ``Origin``, where present, is
the stronger signal and decides alone. The guard runs before any session,
route or body handling, in both operating modes, and counts each refusal as
the security event ``app_origin_write``. The event carries the
kind of origin, the method, the path and the gateway's request id, never the
person, the origin value or anything from the request body. No session is
read, so the event is attributed to the installation's default tenant (as a
refused kiosk enrolment is) and reaches the control plane's security view
(ADR-0020); events without a tenant would stay in the log streams only.
Server-side clients (CLI, assistant, identity provider) send neither
``Origin`` nor ``Sec-Fetch-Site`` and are not affected.
"""

from __future__ import annotations

from typing import Final

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from papaia_studio_core.app_origin import is_app_origin
from papaia_studio_core.observability import current_request_id
from papaia_studio_gateway.audit import SecurityEvents

__all__ = ["AppOriginGuard"]

_SAFE: Final = frozenset({"GET", "HEAD", "OPTIONS"})
_OPAQUE: Final = "null"
_SAME_SITE: Final = "same-site"
_MAX_PATH: Final = 80


class AppOriginGuard:
    """Pure ASGI middleware: writes from app origins end with ``403``."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        app_origin: str | None,
        security: SecurityEvents,
        tenant: str,
    ) -> None:
        if not tenant:
            msg = "the app-origin guard needs the installation's default tenant"
            raise ValueError(msg)
        self._app = app
        self._app_origin = app_origin
        self._security = security
        self._tenant = tenant

    def _origin_kind(self, origin: str | None, fetch_site: str | None) -> str | None:
        if origin is None:
            if (fetch_site or "").strip().lower() == _SAME_SITE:
                return "same_site"
            return None
        if origin.strip() == _OPAQUE:
            return "opaque"
        if self._app_origin and is_app_origin(origin, self._app_origin):
            return "app_host"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass everything through except writes from an app origin."""
        if scope["type"] != "http" or scope["method"] in _SAFE:
            await self._app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        kind = self._origin_kind(headers.get("origin"), headers.get("sec-fetch-site"))
        if kind is None:
            await self._app(scope, receive, send)
            return
        self._security.emit(
            "app_origin_write",
            tenant=self._tenant,
            origin_kind=kind,
            method=scope["method"],
            path=str(scope.get("path", ""))[:_MAX_PATH],
            request_id=current_request_id(),
        )
        response = JSONResponse(
            {
                "type": "about:blank",
                "title": "Forbidden",
                "status": 403,
                "code": "app_origin_refused",
            },
            status_code=403,
            media_type="application/problem+json",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
        await response(scope, receive, send)
