"""SCIM 2.0 pass-through to the control plane (M6, ADR-0050 item 5).

The control plane implements SCIM (``/scim/v2/Users``, ``/scim/v2/Groups``)
and authenticates each request with a per-tenant bearer token. It sits on an
internal network, so the identity provider can only reach it through the
gateway, the one public entry point for API traffic. Without this route, a
leaver in the IdP would never deactivate the person in the platform and CLI
grants would outlive the employment.

The gateway adds nothing here: no session, no principal assertion, no CSRF
(SCIM clients are servers, not browsers). It only

* keeps the path below ``/scim/v2/`` (the same dot-segment and encoding
  checks as the ``/api/v1`` proxy, so a crafted path cannot reach
  ``/internal/v1``);
* forwards the ``Authorization`` header, which the control plane checks, and
  a small set of content headers, never cookies;
* refuses requests that carry a session cookie or come from a browser
  context (``Sec-Fetch-Site: cross-site``), because SCIM must never ride on a
  person's browser session;
* caps the body size and rate-limits per client address so token guessing
  is slow.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.web import SESSION_COOKIE, BodyTooLargeError, read_body

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway

__all__ = ["SCIM_PREFIX", "register_scim_routes", "upstream_scim_path"]

SCIM_PREFIX: Final = "/scim/v2/"
_NO_STORE: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_MAX_PATH: Final = 512
_MAX_BODY: Final = 1024 * 1024
#: SCIM clients send bursts during a sync; this still makes token guessing slow.
_SCIM_BUCKET: Final = BucketSpec(rate=20.0, burst=200)
_REQUEST_HEADERS: Final = frozenset({"authorization", "accept", "content-type", "if-match"})
_RESPONSE_HEADERS: Final = frozenset({"content-type", "etag", "location", "www-authenticate"})
_PCHAR_SAFE: Final = "!$&'()*+,;=:@~-._"
_SCIM_ERROR: Final = "urn:ietf:params:scim:api:messages:2.0:Error"


def upstream_scim_path(path: str) -> str | None:
    """Upstream path for ``/scim/v2/{path}``, or ``None`` to refuse (see module docs)."""
    if not path or len(path) > _MAX_PATH:
        return None
    segments = path.split("/")
    for segment in segments:
        if segment in {"", ".", ".."} or "%" in segment or "\\" in segment:
            return None
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in segment):  # noqa: PLR2004
            return None
    return SCIM_PREFIX + "/".join(quote(segment, safe=_PCHAR_SAFE) for segment in segments)


def _scim_error(status: int, detail: str) -> JSONResponse:
    return JSONResponse(
        {"schemas": [_SCIM_ERROR], "status": str(status), "detail": detail},
        status_code=status,
        media_type="application/scim+json",
        headers=_NO_STORE,
    )


def register_scim_routes(app: FastAPI, gateway: Gateway) -> None:
    """Register ``/scim/v2/{path}`` on the gateway application."""

    @app.api_route(
        "/scim/v2/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def scim_proxy(path: str, request: Request) -> Response:  # noqa: PLR0911 - one exit per refusal
        client_key = request.client.host if request.client is not None else "unknown"
        taken = await gateway.limiter.take(f"scim:{client_key}", _SCIM_BUCKET)
        if not taken.allowed:
            return _scim_error(429, "Too many requests.")
        if request.cookies.get(SESSION_COOKIE) is not None or (
            request.headers.get("sec-fetch-site", "").lower() == "cross-site"
        ):
            gateway.security.emit("scim_browser_context", path="scim")
            return _scim_error(403, "SCIM is not available from a browser session.")
        if not request.headers.get("authorization", "").lower().startswith("bearer "):
            return _scim_error(401, "A bearer token is required.")
        upstream_path = upstream_scim_path(path)
        if upstream_path is None:
            gateway.security.emit("proxy_path_rejected", path="scim")
            return _scim_error(404, "Not found.")
        try:
            body = await read_body(request, _MAX_BODY)
        except BodyTooLargeError:
            return _scim_error(413, "The request is too large.")
        headers = {k: v for k, v in request.headers.items() if k.lower() in _REQUEST_HEADERS}
        client = gateway.api_http or gateway.control_plane_http
        outgoing = client.build_request(
            request.method,
            upstream_path,
            params=list(request.query_params.multi_items()),
            content=body or None,
            headers=headers,
        )
        expected = client.base_url.path.rstrip("/")
        if not outgoing.url.path.startswith(expected + SCIM_PREFIX):
            gateway.security.emit("proxy_path_rejected", path="scim")
            return _scim_error(404, "Not found.")
        try:
            upstream = await client.send(outgoing)
        except httpx.HTTPError:
            return _scim_error(502, "The provisioning service is not reachable.")
        out_headers = {k: v for k, v in upstream.headers.items() if k.lower() in _RESPONSE_HEADERS}
        out_headers.update(_NO_STORE)
        return Response(upstream.content, status_code=upstream.status_code, headers=out_headers)
