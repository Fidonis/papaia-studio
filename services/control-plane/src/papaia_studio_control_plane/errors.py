"""RFC 9457 problem details for every error the API returns.

Handlers convert three sources into ``application/problem+json``:

* :class:`ProblemError` raised by services (stable ``code``, optional
  ``reason_code`` from :mod:`papaia_studio_core.decision` and extra members),
* framework errors (404 for unknown routes, 405, request validation),
* unexpected exceptions, which become an opaque 500 so that stack traces,
  SQL or resource names never reach a client.

``type`` is a URN derived from the code (``urn:papaia-studio:problem:<code>``) so
that clients can switch on it without depending on a hostname.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.messages import message

__all__ = ["PROBLEM_CONTENT_TYPE", "ProblemError", "install_error_handlers", "problem_response"]

PROBLEM_CONTENT_TYPE = "application/problem+json"
_LOG = logging.getLogger("papaia_studio.control_plane.errors")

_TITLES = {
    400: "Bad request",
    401: "Authentication required",
    403: "Forbidden",
    404: "Not found",
    405: "Method not allowed",
    409: "Conflict",
    412: "Precondition failed",
    413: "Payload too large",
    415: "Unsupported media type",
    422: "Unprocessable content",
    428: "Precondition required",
    429: "Too many requests",
    500: "Internal server error",
    503: "Service unavailable",
}


class ProblemError(Exception):
    """An error that maps to a problem+json response.

    ``code`` is a stable machine identifier (snake case). ``reason`` carries a
    core :class:`ReasonCode` when the error is a policy denial; its localised
    message is added as ``message`` (English) and ``message_key``.
    ``message_key`` names a more specific core message than the reason's.

    ``audit`` holds governance-trail events (keyword arguments of
    :meth:`~papaia_studio_control_plane.governance_trail.TrailService.append`) that
    must survive the rollback of the request transaction, such as a denied
    approval: the session dependency writes them in a fresh transaction after
    rolling back, so a refused action is still on the record.
    """

    def __init__(
        self,
        status: int,
        code: str,
        detail: str | None = None,
        *,
        reason: ReasonCode | None = None,
        extra: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        message_key: str | None = None,
    ) -> None:
        super().__init__(detail or code)
        self.status = status
        self.code = code
        self.detail = detail
        self.reason = reason
        self.message_key = message_key
        self.extra = dict(extra or {})
        self.headers = dict(headers or {})
        self.audit: list[dict[str, Any]] = []


def problem_body(
    status: int,
    code: str,
    detail: str | None = None,
    *,
    instance: str | None = None,
    reason: ReasonCode | None = None,
    extra: Mapping[str, Any] | None = None,
    message_key: str | None = None,
) -> dict[str, Any]:
    """Build a problem+json body."""
    body: dict[str, Any] = {
        "type": f"urn:papaia-studio:problem:{code}",
        "title": _TITLES.get(status, "Error"),
        "status": status,
        "code": code,
    }
    if detail:
        body["detail"] = detail
    if instance:
        body["instance"] = instance
    if reason is not None:
        body["reason_code"] = reason.value
        body["message_key"] = reason.message_key
        body["message"] = message(reason.message_key)
    if message_key is not None:
        body["message_key"] = message_key
        body["message"] = message(message_key)
    if extra:
        for key, value in extra.items():
            body.setdefault(key, value)
    return body


def problem_response(
    status: int,
    code: str,
    detail: str | None = None,
    *,
    instance: str | None = None,
    reason: ReasonCode | None = None,
    extra: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    message_key: str | None = None,
) -> JSONResponse:
    """A problem+json response."""
    return JSONResponse(
        problem_body(
            status,
            code,
            detail,
            instance=instance,
            reason=reason,
            extra=extra,
            message_key=message_key,
        ),
        status_code=status,
        media_type=PROBLEM_CONTENT_TYPE,
        headers=dict(headers or {}),
    )


def _status_code_name(status: int) -> str:
    return _TITLES.get(status, "error").lower().replace(" ", "_")


def install_error_handlers(app: FastAPI) -> None:
    """Register the handlers on ``app``."""

    async def on_problem(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ProblemError)  # noqa: S101 - registered for this type only
        return problem_response(
            exc.status,
            exc.code,
            exc.detail,
            instance=request.url.path,
            reason=exc.reason,
            extra=exc.extra,
            headers=exc.headers,
            message_key=exc.message_key,
        )

    async def on_http(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, StarletteHTTPException)  # noqa: S101
        detail: str | None = exc.detail or None
        return problem_response(
            exc.status_code,
            _status_code_name(exc.status_code),
            detail,
            instance=request.url.path,
            headers=exc.headers,
        )

    async def on_validation(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)  # noqa: S101
        errors = [
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
            for error in exc.errors()
        ]
        return problem_response(
            422,
            "validation_failed",
            "The request does not match the expected schema.",
            instance=request.url.path,
            extra={"errors": errors},
        )

    async def on_unexpected(request: Request, exc: Exception) -> JSONResponse:
        _LOG.exception("unhandled error on %s %s", request.method, request.url.path)
        return problem_response(500, "internal_error", instance=request.url.path)

    app.add_exception_handler(ProblemError, on_problem)
    app.add_exception_handler(StarletteHTTPException, on_http)
    app.add_exception_handler(RequestValidationError, on_validation)
    app.add_exception_handler(Exception, on_unexpected)


def not_found(what: str = "resource") -> ProblemError:
    """404 that never echoes identifiers (they may be guessable or sensitive)."""
    return ProblemError(404, "not_found", f"The {what} does not exist or is not visible to you.")


def forbidden(code: str = "forbidden", detail: str | None = None) -> ProblemError:
    """403 with a stable code."""
    return ProblemError(403, code, detail or "You are not allowed to perform this action.")


def conflict(code: str, detail: str) -> ProblemError:
    """409 with a stable code."""
    return ProblemError(409, code, detail)


def unprocessable(code: str, detail: str, **extra: Any) -> ProblemError:
    """422 with a stable code."""
    return ProblemError(422, code, detail, extra=extra)


def denied(
    reason: ReasonCode, *, status: int = 403, message_key: str | None = None, **extra: Any
) -> ProblemError:
    """A policy denial carrying a core reason code (and optionally a more specific message)."""
    return ProblemError(
        status, reason.value, None, reason=reason, extra=extra, message_key=message_key
    )
