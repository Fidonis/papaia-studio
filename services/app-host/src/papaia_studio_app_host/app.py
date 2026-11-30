"""The ASGI application.

The app-host is deliberately a plain ASGI callable rather than a routed web
framework app: routing frameworks match on the *decoded* path, while bundle
paths must be validated on the raw request target (see
:mod:`papaia_studio_app_host.content`). Starlette provides the response and header
primitives.

Request handling, in order:

1. Only ``/a/...``, the platform prelude (``/_ty/prelude-<hash>.js``),
   ``/healthz`` and ``/readyz`` exist; everything else is 404.
2. Only ``GET`` and ``HEAD``; other methods get 405.
3. Over-long targets get 414, oversized header blocks 431, and requests with
   a body (``Content-Length`` > 0 or ``Transfer-Encoding``) 413; nothing is
   ever uploaded to the app-host.
4. Without a fresh kill list, bundle requests get 503 (fail closed).
5. Killed releases get 404 with ``Clear-Site-Data``.
6. The extension must be on the allowlist and the file must exist as a
   regular file; otherwise 404.
7. HTML documents are served only for ``Sec-Fetch-Dest: iframe``. A
   top-level load (a mailed user-content link) would run the app outside the
   shell's frame bar, where nothing stops it from navigating itself to an
   attacker URL with data typed into it; such requests get 404. Requests
   without fetch metadata are refused unless explicitly allowed.
8. HTML documents with a query string get 404. Apps keep state in the
   fragment (which never leaves the browser); a query can only be the result
   of app code navigating its own frame to smuggle data into a request.
9. HTML documents that contain frame-like markup get 404 (a statically
   parsed ``about:blank`` frame would hand app code a realm the prelude has
   not locked down; the check pipeline blocks such bundles before release).
10. HTML documents are served with the platform prelude inserted as their
    first script (:mod:`papaia_studio_core.checks.runtime`).
11. ``If-None-Match`` is honoured with 304.

Cookies (security §4.1 (2), STU-25-A7): the ``Cookie`` header is removed
from every request before any handling, and no response carries
``Set-Cookie``. Without a second domain the app host shares the site with the
platform; whatever cookie a browser sends, the app host never sees it.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

import anyio
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send

from papaia_studio_app_host.content import (
    MAX_RAW_PATH_LENGTH,
    BundlePath,
    ContentKind,
    content_type_for,
    parse_bundle_path,
)
from papaia_studio_app_host.csp import build_policy, svg_policy
from papaia_studio_app_host.headers import (
    CACHE_IMMUTABLE,
    CACHE_NO_STORE,
    CACHE_REVALIDATE,
    CLEAR_SITE_DATA,
    ERROR_CSP,
    security_headers,
)
from papaia_studio_app_host.killlist import KillListMonitor
from papaia_studio_app_host.store import BundleStore
from papaia_studio_core.checks.runtime import (
    contains_frame_markup,
    inject_prelude,
    prelude_path,
    prelude_source,
)
from papaia_studio_core.metrics import CONTENT_TYPE as METRICS_CONTENT_TYPE
from papaia_studio_core.metrics import HttpMetrics, Registry, metrics_endpoint_allowed
from papaia_studio_core.serving import drain_state

__all__ = ["DOCUMENT_SANDBOX", "AppHost"]

logger = logging.getLogger(__name__)


MAX_QUERY_LENGTH: Final = 1024
#: Bound for all request header bytes together. The server's parser bounds
#: incomplete header blocks only, so the application checks the total too.
MAX_HEADER_BYTES: Final = 16 * 1024
_ALLOWED_METHODS: Final = frozenset({"GET", "HEAD"})
_PLAIN: Final = "text/plain; charset=utf-8"
#: CSP ``sandbox`` for app documents, mirroring the shell's iframe sandbox
#: (ADR-0010: no ``allow-popups``; ``allow-forms`` stays because without it
#: browsers do not even fire ``submit`` events, and ``form-action 'none'``
#: stops every form submission).
DOCUMENT_SANDBOX: Final = "sandbox allow-scripts allow-forms allow-modals"
_JS: Final = "text/javascript; charset=utf-8"


_COOKIE: Final = b"cookie"
_SET_COOKIE: Final = b"set-cookie"

_FIXED_ROUTES = frozenset({b"/healthz", b"/readyz", b"/metrics"})


@dataclass(frozen=True, slots=True)
class _Route:
    """The route template the metrics label a request with (never the concrete path)."""

    path: str


class AppHost:
    """Serves immutable app bundles with the spec section 3 headers."""

    def __init__(
        self,
        *,
        store: BundleStore,
        monitor: KillListMonitor,
        shell_origin: str,
        csp_template: str,
        tenant_csp_templates: Mapping[str, str] | None = None,
        allow_missing_fetch_metadata: bool = False,
        metrics_token: str | None = None,
    ) -> None:
        self._store = store
        #: Prometheus metrics (ADR-0069); ``/metrics`` only with the bearer token.
        self.metrics = Registry()
        self._metrics_token = metrics_token
        self._measured = HttpMetrics(self._measured_http, registry=self.metrics)
        self._allow_missing_fetch_metadata = allow_missing_fetch_metadata
        self._monitor = monitor
        self._shell_origin = shell_origin
        default = build_policy(csp_template, shell_origin)
        self._default_csp = default.header_value
        self._tenant_csp: dict[str, str] = {}
        if default.overridden:
            logger.warning("CSP template overridden for: %s", ", ".join(default.overridden))
        for tenant, template in (tenant_csp_templates or {}).items():
            policy = build_policy(template, shell_origin)
            if policy.overridden:
                logger.warning(
                    "CSP template of a tenant overridden for: %s", ", ".join(policy.overridden)
                )
            self._tenant_csp[tenant] = policy.header_value
        self._svg_csp = svg_policy(shell_origin)
        self._prelude = prelude_source(shell_origin)
        self._prelude_path = prelude_path(shell_origin)
        self._prelude_etag = '"' + hashlib.sha256(self._prelude).hexdigest()[:32] + '"'

    @property
    def prelude_path(self) -> str:
        """Content-addressed path of the platform prelude."""
        return self._prelude_path

    # ------------------------------------------------------------------ ASGI

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """ASGI entry point."""
        if scope["type"] == "lifespan":
            await self._lifespan(receive, send)
        elif scope["type"] == "http":
            await self._measured(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})

    async def _lifespan(self, receive: Receive, send: Send) -> None:
        async with anyio.create_task_group() as group:
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    # One synchronous attempt so a healthy deployment is ready
                    # immediately; failure is not fatal (readiness stays false).
                    await self._monitor.refresh()
                    group.start_soon(self._monitor.run)
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    group.cancel_scope.cancel()
                    await self._monitor.source.aclose()
                    await send({"type": "lifespan.shutdown.complete"})
                    return

    async def _measured_http(self, scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        await self._http(scope, send)

    async def _http(self, scope: Scope, send: Send) -> None:
        # The app host neither receives nor sets cookies (security §4.1 (2)).
        scope["headers"] = [
            (name, value) for name, value in scope.get("headers", []) if name.lower() != _COOKIE
        ]
        response = await self._handle(scope)
        if scope["method"] == "HEAD":
            # Keep Content-Length of the GET representation, drop the body.
            response.body = b""

        async def send_without_cookies(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != _SET_COOKIE
                ]
            await send(message)

        await response(scope, _no_receive, send_without_cookies)

    # -------------------------------------------------------------- routing

    async def _handle(self, scope: Scope) -> Response:  # noqa: PLR0911 - one guard per rule
        raw_path: bytes = scope.get("raw_path") or scope["path"].encode("utf-8", "surrogateescape")
        raw_path = raw_path.split(b"?", 1)[0]
        method: str = scope["method"]
        if len(raw_path) > MAX_RAW_PATH_LENGTH or len(scope.get("query_string", b"")) > (
            MAX_QUERY_LENGTH
        ):
            return self._error(414, "URI too long")
        if method not in _ALLOWED_METHODS:
            response = self._error(405, "Method not allowed")
            response.headers["allow"] = "GET, HEAD"
            return response
        raw_headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
        if sum(len(name) + len(value) + 4 for name, value in raw_headers) > MAX_HEADER_BYTES:
            return self._error(431, "Request header fields too large")
        headers = Headers(scope=scope)
        if headers.get("transfer-encoding") or headers.get("content-length", "0") not in {"", "0"}:
            return self._error(413, "Request body not accepted")
        if raw_path in _FIXED_ROUTES:
            scope["route"] = _Route(raw_path.decode("ascii"))
        if raw_path == b"/healthz":
            return self._plain(200, "ok")
        if raw_path == b"/metrics":
            if not metrics_endpoint_allowed(
                headers.get("authorization"), self._metrics_token, public_facing=True
            ):
                return self._error(404, "Not found")
            response = Response(self.metrics.render(), status_code=200)
            response.headers["content-type"] = METRICS_CONTENT_TYPE
            response.headers["cache-control"] = "no-store"
            return response
        if raw_path == b"/readyz":
            if drain_state().draining:
                return self._plain(503, "draining")
            ready = self._monitor.fresh() and await anyio.to_thread.run_sync(self._store.readable)
            return self._plain(200, "ready") if ready else self._plain(503, "not ready")
        if raw_path == self._prelude_path.encode("ascii"):
            scope["route"] = _Route("/prelude")
            return self._prelude_response(headers)
        # Bundle paths carry content hashes and file names: one template.
        scope["route"] = _Route("/{bundle}/{path}")
        query: bytes = scope.get("query_string", b"")
        return await self._bundle(raw_path, headers, has_query=bool(query))

    def _prelude_response(self, headers: Headers) -> Response:
        response_headers = dict(security_headers(self._default_csp, bundle=True))
        response_headers.update({"cache-control": CACHE_IMMUTABLE, "etag": self._prelude_etag})
        if _etag_matches(headers.get("if-none-match"), self._prelude_etag):
            return Response(status_code=304, headers=response_headers)
        response_headers["content-type"] = _JS
        return Response(self._prelude, status_code=200, headers=response_headers)

    async def _bundle(  # noqa: PLR0911, PLR0912 - one guard per rule, in documented order
        self, raw_path: bytes, headers: Headers, *, has_query: bool = False
    ) -> Response:
        request = parse_bundle_path(raw_path)
        if request is None:
            return self._error(404, "Not found")
        current = self._monitor.current
        if current is None or not self._monitor.fresh():
            response = self._error(503, "Temporarily unavailable")
            response.headers["retry-after"] = "5"
            return response
        if current.is_killed(request.tenant, request.digest):
            response = self._error(404, "Not found")
            response.headers["clear-site-data"] = CLEAR_SITE_DATA
            return response
        content_type = content_type_for(request.file_path)
        if content_type is None:
            return self._error(404, "Not found")
        document = content_type.kind == ContentKind.DOCUMENT
        if document and (has_query or not self._framed(headers)):
            return self._error(404, "Not found")
        found = await anyio.to_thread.run_sync(self._store.read, self._components(request))
        if found is None:
            return self._error(404, "Not found")
        content = found.content
        if document:
            if contains_frame_markup(content):
                # Never log the path: it identifies the app and the user's activity.
                logger.warning("document refused: frame-like markup in a released bundle")
                return self._error(404, "Not found")
            content = inject_prelude(content, self._prelude_path)
        etag = '"' + hashlib.sha256(content).hexdigest()[:32] + '"'
        if content_type.kind == ContentKind.SVG:
            csp = self._svg_csp
        else:
            csp = self._tenant_csp.get(request.tenant, self._default_csp)
        if document:
            # Same flags as the shell's iframe sandbox (spec section 3), so the
            # intersection inside the frame changes nothing; a document loaded
            # any other way still gets an opaque origin.
            csp = f"{csp}; {DOCUMENT_SANDBOX}"
        cache = CACHE_REVALIDATE if document else CACHE_IMMUTABLE
        response_headers = dict(security_headers(csp, bundle=True))
        response_headers.update({"cache-control": cache, "etag": etag})
        if _etag_matches(headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=response_headers)
        response_headers["content-type"] = content_type.media_type
        return Response(content, status_code=200, headers=response_headers)

    def _framed(self, headers: Headers) -> bool:
        """True when the browser loads the document into an iframe."""
        dest = headers.get("sec-fetch-dest")
        if dest is None:
            return self._allow_missing_fetch_metadata
        return dest.strip().lower() == "iframe"

    @staticmethod
    def _components(request: BundlePath) -> tuple[str, ...]:
        return (request.tenant, request.digest, *request.segments)

    # ------------------------------------------------------------- helpers

    def _plain(self, status: int, text: str) -> Response:
        headers = dict(security_headers(ERROR_CSP))
        headers["cache-control"] = CACHE_NO_STORE
        headers["content-type"] = _PLAIN
        return Response(text + "\n", status_code=status, headers=headers)

    def _error(self, status: int, text: str) -> Response:
        headers = dict(security_headers(ERROR_CSP, frame_ancestors=self._shell_origin))
        headers["cache-control"] = CACHE_NO_STORE
        headers["content-type"] = _PLAIN
        return Response(text + "\n", status_code=status, headers=headers)


def _etag_matches(header: str | None, etag: str) -> bool:
    """RFC 9110 weak comparison for ``If-None-Match``."""
    if not header:
        return False
    if header.strip() == "*":
        return True
    candidates = (part.strip() for part in header.split(","))
    return any(c.removeprefix("W/") == etag for c in candidates)


async def _no_receive() -> Message:  # pragma: no cover - responses never read the body
    return {"type": "http.disconnect"}
