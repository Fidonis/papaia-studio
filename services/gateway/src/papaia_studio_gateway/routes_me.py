"""Studio's module API for the personal area at the gateway (S-23, D-08, PLT-57).

======================================  ============================================
``GET|PUT|POST /api/v1/me/section/...``  the ``exposes`` entry ``studio.me``
======================================  ============================================

The personal area calls with a person token for the audience
``papaia-studio-me`` (:mod:`papaia_studio_gateway.me_auth`). The gateway
checks it, limits calls per person and forwards the request to the control
plane with a principal assertion of the channel ``me`` (the token's ``sub``
and ``auth_time``; never a person named in a header, the path or the query).
The control plane serves the contract; only the channel ``me`` reaches it and
the channel reaches nothing else (:mod:`papaia_studio_core.channels`).

Every answer carries ``Cache-Control: no-store``. Errors leave the gateway as
contract errors (``application/problem+json`` with a contract ``code``); an
error of the control plane in another shape is reduced to its status's code,
so no internal detail reaches the personal area.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from papaia_kit.correlation import CORRELATION_HEADER, correlation_id_from_headers

from papaia_studio_core.observability import REQUEST_ID_HEADER, current_request_id
from papaia_studio_gateway.me_auth import MeAuth, MeAuthError
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.web import BodyTooLargeError, read_body

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway

__all__ = ["BASE_PATH", "MeSettings", "MeSurface", "register_me_routes"]

BASE_PATH: Final = "/api/v1/me/section"
_MAX_BODY: Final = 64 * 1024
_MAX_SEGMENTS: Final = 4
_SEGMENT: Final = re.compile(r"[A-Za-z0-9_-]{1,64}")
_NO_STORE: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_PROBLEM: Final = "application/problem+json"
_FORWARDED_REQUEST: Final = ("content-type", "if-match", "idempotency-key")
_FORWARDED_RESPONSE: Final = ("content-type", "etag", "retry-after")
_SERVED_METHODS: Final = frozenset({"GET", "PUT", "POST"})
#: Contract error codes (kit ``me-contract.v2`` ``$defs/error``).
_CODES: Final = frozenset(
    {
        "malformed_request",
        "unauthorized",
        "forbidden",
        "step_up_required",
        "unknown_group",
        "unknown_item",
        "unknown_operation",
        "not_allowed_now",
        "conflict",
        "undo_expired",
        "stale",
        "invalid",
        "precondition_required",
        "rate_limited",
        "maintenance",
    }
)
#: Code of an error whose body is not a contract error, by status.
_CODE_OF_STATUS: Final = {
    400: "malformed_request",
    401: "unauthorized",
    403: "forbidden",
    404: "unknown_group",
    405: "not_allowed_now",
    409: "conflict",
    412: "stale",
    413: "malformed_request",
    415: "malformed_request",
    422: "malformed_request",
    428: "precondition_required",
    429: "rate_limited",
}
_ERROR_MEMBERS: Final = ("etag", "max_age", "errors", "detail")
_PLAIN: Final = re.compile(r"[^\x00-\x1f\x7f<>]{1,300}")


@dataclass(frozen=True, slots=True)
class MeSettings:
    """Limits of the module API."""

    #: Calls per person and minute.
    rate_per_minute: int = 60


@dataclass(frozen=True, slots=True)
class MeSurface:
    """What the routes need beyond the gateway: the verifier and the limits."""

    auth: MeAuth
    settings: MeSettings


def _problem(status: int, code: str, **extra: Any) -> JSONResponse:
    headers = dict(_NO_STORE)
    if status == 401:  # noqa: PLR2004
        headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
    return JSONResponse(
        {"status": status, "code": code, **extra},
        status_code=status,
        media_type=_PROBLEM,
        headers=headers,
    )


def section_path(raw_path: bytes, path: str) -> str | None:
    """The validated path below the section (``""`` for the section itself), else ``None``.

    An encoded character in the raw path (``%2F``, ``%2e``) is refused before
    it is decoded, so nothing can act as a separator upstream.
    """
    if b"%" in raw_path or b"\\" in raw_path:
        return None
    if path == "":
        return ""
    segments = path.split("/")
    if len(segments) > _MAX_SEGMENTS or not all(_SEGMENT.fullmatch(s) for s in segments):
        return None
    return "/".join(segments)


def contract_error(status: int, content: bytes) -> JSONResponse:
    """An error of the control plane as a contract error with only contract members."""
    try:
        body = json.loads(content) if content else None
    except ValueError:
        body = None
    code = body.get("code") if isinstance(body, dict) else None
    if not isinstance(code, str) or code not in _CODES:
        fallback = _CODE_OF_STATUS.get(status)
        return _bad_gateway() if fallback is None else _problem(status, fallback)
    extra = {
        name: body[name]
        for name in _ERROR_MEMBERS
        if isinstance(body, dict) and name in body and _allowed_member(name, body[name])
    }
    return _problem(status, code, **extra)


def _allowed_member(name: str, value: Any) -> bool:
    if name == "detail":
        return isinstance(value, str) and _PLAIN.fullmatch(value) is not None
    if name == "max_age":
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 300  # noqa: PLR2004
    if name == "etag":
        return isinstance(value, str) and len(value) <= 128  # noqa: PLR2004
    return isinstance(value, list) and len(value) <= 64  # noqa: PLR2004


def _bad_gateway() -> JSONResponse:
    return JSONResponse(
        {"status": 502, "title": "Bad gateway"},
        status_code=502,
        media_type=_PROBLEM,
        headers=dict(_NO_STORE),
    )


def register_me_routes(app: FastAPI, gateway: Gateway) -> None:  # noqa: C901 - one route
    """Add the section routes (they answer 404 while the module API is off).

    Registered before the generic ``/api/v1/{path}`` proxy, so the section
    never reaches the control plane as a console request.
    """

    @app.api_route(
        BASE_PATH,
        methods=["GET", "HEAD", "PUT", "POST", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    @app.api_route(
        BASE_PATH + "/{path:path}",
        methods=["GET", "HEAD", "PUT", "POST", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def section(request: Request, path: str = "") -> Response:  # noqa: PLR0911 - one exit per refusal
        surface = gateway.me
        if surface is None:
            return JSONResponse({"status": 404, "title": "Not found"}, status_code=404)
        try:
            caller = await surface.auth.authenticate(request.headers.get("authorization"))
        except MeAuthError as exc:
            gateway.security.emit("me_auth_refused", code=exc.reason)
            if exc.status == 503:  # noqa: PLR2004
                return _bad_gateway()
            return _problem(exc.status, "unauthorized" if exc.status == 401 else "forbidden")  # noqa: PLR2004
        identity = caller.identity
        pseudonym = gateway.access_log.pseudonym(identity.tenant, identity.sub)
        rate = surface.settings.rate_per_minute
        taken = await gateway.limiter.take(
            f"me:{identity.tenant}:{pseudonym}", BucketSpec(rate=rate / 60, burst=rate)
        )
        if not taken.allowed:
            response = _problem(429, "rate_limited")
            response.headers["Retry-After"] = str(taken.retry_after)
            return response
        relative = section_path(request.scope.get("raw_path", b""), path)
        if relative is None:
            gateway.security.emit("proxy_path_rejected", tenant=identity.tenant, path="me")
            return _problem(404, "unknown_group")
        if request.method not in _SERVED_METHODS:
            return _problem(405, "not_allowed_now")
        try:
            body = await read_body(request, _MAX_BODY)
        except BodyTooLargeError:
            return _problem(400, "malformed_request", detail="The body is larger than 64 KiB.")
        assertion = gateway.tokens.mint_principal_assertion(
            identity.principal(gateway.clock()),
            display_name=identity.display_name,
            qualification_claims=identity.qualification_claims(),
            channel="me",
            auth_time=caller.auth_time,
        )
        headers = {k: v for k, v in request.headers.items() if k.lower() in _FORWARDED_REQUEST}
        headers["Accept"] = "application/json"
        headers["X-Papaia-Studio-Principal"] = assertion
        headers[CORRELATION_HEADER] = correlation_id_from_headers(request.headers.items())
        headers[REQUEST_ID_HEADER] = current_request_id()
        client = gateway.api_http or gateway.control_plane_http
        upstream_path = BASE_PATH + (f"/{relative}" if relative else "")
        try:
            upstream = await client.request(
                request.method, upstream_path, content=body or None, headers=headers
            )
        except httpx.HTTPError:
            return _bad_gateway()
        if upstream.status_code >= 400:  # noqa: PLR2004
            return contract_error(upstream.status_code, upstream.content)
        out = {k: v for k, v in upstream.headers.items() if k.lower() in _FORWARDED_RESPONSE}
        out.update(_NO_STORE)
        return Response(upstream.content, status_code=upstream.status_code, headers=out)
