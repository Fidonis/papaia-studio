"""HTTP helpers shared by the routes: cookies, CSRF, strict JSON, safe redirects.

Cookie set (all ``__Host-`` prefixed: Secure, ``Path=/``, no ``Domain``, so a
sibling subdomain can neither read nor overwrite them):

=====================  =========  ========  ================================
Cookie                 HttpOnly   SameSite  Content
=====================  =========  ========  ================================
``__Host-ty_session``  yes        Lax       opaque session id
``__Host-ty_csrf``     no         Strict    CSRF token (double submit)
``__Host-ty_login``    yes        Lax       sealed login state, 10 minutes
=====================  =========  ========  ================================

``SameSite=Lax`` on the session cookie is required for deep links from mail
and chat clients (top-level cross-site navigation); state-changing requests
are protected by the CSRF header instead, which a cross-site page cannot set.
"""

from __future__ import annotations

import json
import re
from typing import Any

from starlette.requests import Request
from starlette.responses import Response

__all__ = [
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "LOGIN_COOKIE",
    "SESSION_COOKIE",
    "BodyTooLargeError",
    "StrictJsonError",
    "clear_cookie",
    "is_cross_site",
    "parse_strict_json",
    "read_body",
    "safe_return_path",
    "set_cookie",
]

SESSION_COOKIE = "__Host-ty_session"
CSRF_COOKIE = "__Host-ty_csrf"
LOGIN_COOKIE = "__Host-ty_login"
CSRF_HEADER = "X-Papaia-Studio-CSRF"
_RETURN_PATH = re.compile(r"^/(?![/\\])[A-Za-z0-9\-._~!$&'()*+,;=:@%/?#]*$")


class BodyTooLargeError(ValueError):
    """The request body exceeds the configured limit."""


class StrictJsonError(ValueError):
    """The body is not strict JSON (duplicate keys, NaN, trailing data)."""


def set_cookie(
    response: Response,
    name: str,
    value: str,
    *,
    max_age: int | None,
    http_only: bool = True,
    same_site: str = "lax",
) -> None:
    """Set a ``__Host-`` cookie with the mandatory attributes."""
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=http_only,
        samesite=same_site,  # type: ignore[arg-type]  # starlette's Literal
    )


def clear_cookie(response: Response, name: str, *, http_only: bool = True) -> None:
    """Expire a ``__Host-`` cookie."""
    response.delete_cookie(name, path="/", secure=True, httponly=http_only, samesite="lax")


def forget_on_device(response: Response) -> None:
    """Ask the browser to drop its HTTP cache of the origin after signing out.

    Answers with data are ``no-store`` already; this also takes what a browser
    kept on its own (pictures, files of the console), so a phone keeps nothing of
    a session it no longer has. ``"storage"`` is not asked for: it would drop
    the offline queue's key before the console has said what it discards, and the
    console empties the Cache Storage itself (``deviceData.ts``).
    """
    response.headers["Clear-Site-Data"] = '"cache"'


async def read_body(request: Request, limit: int) -> bytes:
    """Read the body, refusing more than ``limit`` bytes without buffering it all."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise BodyTooLargeError("declared body too large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise BodyTooLargeError("body too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrictJsonError("duplicate key")
        result[key] = value
    return result


def _reject_constant(_: str) -> Any:
    raise StrictJsonError("non-finite number")


def parse_strict_json(body: bytes) -> Any:
    """Parse JSON rejecting duplicate keys and ``NaN``/``Infinity``.

    Duplicate keys are a classic parser-differential vector: the shell's
    validator and this gateway must never see different values.
    """
    try:
        return json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise StrictJsonError("malformed JSON") from exc


def is_cross_site(request: Request, public_origin: str) -> bool:
    """True when fetch metadata or ``Origin`` show a cross-site request."""
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        return True
    origin = request.headers.get("origin")
    return origin is not None and origin != public_origin


def safe_return_path(value: str | None) -> str:
    """A same-origin path to return to after login (open-redirect safe)."""
    if not value or len(value) > 2048 or not _RETURN_PATH.fullmatch(value) or "\\" in value:  # noqa: PLR2004
        return "/"
    return value
