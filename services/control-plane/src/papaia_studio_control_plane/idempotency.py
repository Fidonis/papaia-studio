"""``Idempotency-Key`` support for POST requests (spec section 8).

A client that retries a POST with the same key gets the stored response
instead of a second side effect (a second release, a second kill switch).
Keys are scoped per tenant and principal, so one user's key never replays
another user's response.

Implemented as ASGI middleware around the whole application because the
request transaction commits when the endpoint's session dependency exits,
which is *after* the route handler returned but *before* the response is
sent. Observing the response as it is sent therefore guarantees that only
committed results are stored for replay.

Semantics:

* The first request with a key inserts a ``pending`` record (unique per
  tenant, principal and key) before the request runs; a concurrent duplicate
  gets ``409 idempotency_in_progress`` instead of executing twice.
* A completed response with status < 500 is stored and replayed byte for
  byte (with ``Idempotent-Replayed: true``).
* A reused key with a different method, path or body gets
  ``422 idempotency_key_reused``.
* Server errors remove the pending record so the client can retry.

The personal area's module API (``/api/v1/me/section``, S-23) is left out: its
contract requires a key on every write, answers a reused key with ``409
conflict`` and replays the first answer itself
(:mod:`papaia_studio_control_plane.services.me_section`).

Records expire after ``PAPAIA_STUDIO_CP_IDEMPOTENCY_RETENTION_HOURS`` (cleanup job).
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from papaia_studio_control_plane.auth import PRINCIPAL_HEADER
from papaia_studio_control_plane.db import Database
from papaia_studio_control_plane.errors import ProblemError, problem_response
from papaia_studio_control_plane.models import IdempotencyRecord

__all__ = ["IDEMPOTENCY_HEADER", "IdempotencyMiddleware"]

IDEMPOTENCY_HEADER = "Idempotency-Key"
_KEY_RE = re.compile(r"^[\x21-\x7e]{1,255}$")
_SERVER_ERROR = 500
_PREFIX = "/api/v1/"
_ME_SECTION = "/api/v1/me/section"


async def _read_body(receive: Receive) -> bytes | None:
    """The full request body, or ``None`` when the client disconnected."""
    body = b""
    more = True
    while more:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        body += message.get("body", b"")
        more = bool(message.get("more_body", False))
    return body


async def _reserve(
    db: Database, where: tuple[Any, ...], tenant: str, sub: str, key: str, digest: str
) -> IdempotencyRecord | None:
    """Insert the pending record; return the existing record when the key is taken."""
    async with db.session() as session:
        inserted = (
            await session.execute(
                insert(IdempotencyRecord)
                .values(
                    tenant_id=tenant,
                    principal_sub=sub,
                    key=key,
                    request_hash=digest,
                    state="pending",
                )
                .on_conflict_do_nothing(index_elements=["tenant_id", "principal_sub", "key"])
                .returning(IdempotencyRecord.id)
            )
        ).first()
        if inserted is not None:
            return None
        return (await session.execute(select(IdempotencyRecord).where(*where))).scalar_one_or_none()


def _request_hash(method: str, path: str, query: bytes, body: bytes) -> str:
    hasher = hashlib.sha256()
    for part in (method.encode(), path.encode("utf-8"), query):
        hasher.update(part)
        hasher.update(b"\x00")
    hasher.update(body)
    return hasher.hexdigest()


class IdempotencyMiddleware:
    """ASGI middleware applying idempotency keys to ``POST /api/v1/...``."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI call."""
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not str(scope["path"]).startswith(_PREFIX)
            or str(scope["path"]).startswith(_ME_SECTION)
        ):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        key = headers.get(IDEMPOTENCY_HEADER)
        if key is None:
            await self.app(scope, receive, send)
            return
        if not _KEY_RE.match(key):
            response = problem_response(
                400, "invalid_idempotency_key", "Idempotency-Key must be 1-255 visible ASCII."
            )
            await response(scope, receive, send)
            return
        ctx = scope["app"].state.ctx
        try:
            claims = await ctx.verifier.verify(headers.get(PRINCIPAL_HEADER))
        except ProblemError as exc:
            await problem_response(exc.status, exc.code, exc.detail, headers=exc.headers)(
                scope, receive, send
            )
            return

        body = await _read_body(receive)
        if body is None:
            return
        digest = _request_hash(scope["method"], scope["path"], scope.get("query_string", b""), body)
        where = (
            IdempotencyRecord.tenant_id == claims.tenant,
            IdempotencyRecord.principal_sub == claims.sub,
            IdempotencyRecord.key == key,
        )
        existing = await _reserve(ctx.db, where, claims.tenant, claims.sub, key, digest)
        if existing is not None:
            await self._replay(existing, digest, scope, receive, send)
            return

        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        status = 0
        content_type: str | None = None
        chunks: list[bytes] = []

        async def capture_send(message: Message) -> None:
            nonlocal status, content_type
            if message["type"] == "http.response.start":
                status = int(message["status"])
                content_type = Headers(raw=message.get("headers", [])).get("content-type")
            elif message["type"] == "http.response.body":
                chunks.append(bytes(message.get("body", b"")))
            await send(message)

        try:
            await self.app(scope, replay_receive, capture_send)
        except BaseException:
            async with ctx.db.session() as session:
                await session.execute(delete(IdempotencyRecord).where(*where))
            raise
        async with ctx.db.session() as session:
            stored = (
                delete(IdempotencyRecord).where(*where)
                if status == 0 or status >= _SERVER_ERROR
                else update(IdempotencyRecord)
                .where(*where)
                .values(
                    state="done",
                    status_code=status,
                    response_body=b"".join(chunks),
                    response_content_type=content_type,
                )
            )
            await session.execute(stored)

    @staticmethod
    async def _replay(
        record: IdempotencyRecord, digest: str, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if record.request_hash != digest:
            response: Any = problem_response(
                422,
                "idempotency_key_reused",
                "This Idempotency-Key was used for a different request.",
            )
        elif record.state != "done" or record.status_code is None:
            response = problem_response(
                409, "idempotency_in_progress", "A request with this key is in progress."
            )
        else:
            headers = [(b"idempotent-replayed", b"true")]
            if record.response_content_type:
                headers.append((b"content-type", record.response_content_type.encode("latin-1")))
            await send(
                {"type": "http.response.start", "status": record.status_code, "headers": headers}
            )
            await send({"type": "http.response.body", "body": record.response_body or b""})
            return
        await response(scope, receive, send)
