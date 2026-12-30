"""Calls of papaia Flow runs: a workflow gives an entry to a person (ADR-0113).

``POST /api/v1/apps/{app}/tables/{table}/entries/{entry}/assignment``
    A step of a run acting as a person assigns the entry to somebody, or takes
    it back. The operation ``assign_entry`` of the catalog entry ``studio.api``
    declares it. Only the person's exchanged token of the run is accepted:
    signature, issuer, exactly the audience ``papaia-studio``, ``azp`` the run
    client of Flow (:data:`papaia_studio_core.channels.RUN_CALLER`), no
    ``client_id`` (a service account of Flow has no grant in an app), a short
    lifetime, and groups in the token. A token without groups is refused: the
    groups of the last console sign-in, which the task routes fall back to,
    may hold a right taken away since.

    The body names the person by the subject Flow uses for people (``person``,
    ``null`` takes the entry back) and the class of the run (``data_class``),
    which the call starts from, so that the rule against writing down holds.
    Everything else is :meth:`RpcService.run_assign`, the same code as the
    console's ``store.assign``: decision, grant ``assign``, row scope, trail,
    the task of the driver, decision log and audit. A repeat changes nothing;
    the header ``Idempotency-Key`` is accepted and needs no memory.

Answers: ``200 {"count": 0|1}``; ``0`` when the entry is not there for the
person. Refusals carry the protocol envelope with a REST status. No token, no
person and no content reach a log line.
"""

from __future__ import annotations

import hashlib
import re
from datetime import timedelta
from typing import TYPE_CHECKING, Annotated, Final

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.errors import RpcError
from papaia_studio_gateway.oidc import TokenResponse
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.routes_devices import rest_error
from papaia_studio_gateway.sessions import Session, seal_tokens
from papaia_studio_gateway.task_source import TaskSourceError, looks_like_jwt
from papaia_studio_gateway.web import (
    BodyTooLargeError,
    StrictJsonError,
    parse_strict_json,
    read_body,
)

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway

__all__ = ["ASSIGN_PATH", "register_run_routes"]

ASSIGN_PATH: Final = "/api/v1/apps/{app}/tables/{table}/entries/{entry}/assignment"
_NO_STORE: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_MAX_BODY: Final = 1024
_SLUG = re.compile(r"^[a-z0-9-]{3,40}$")
_TABLE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")
_ENTRY = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class _Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    #: The subject of the person, as Flow names people; ``None`` takes the entry back.
    person: Annotated[str, Field(min_length=1, max_length=255)] | None
    #: Class of the run (its ``data_class``): what the call has seen before.
    data_class: Annotated[DataClass, Field(strict=False)]


def _problem(status: int, title: str, code: str | None = None) -> JSONResponse:
    body: dict[str, object] = {"type": "about:blank", "title": title, "status": status}
    if code is not None:
        body["code"] = code
    headers = dict(_NO_STORE)
    if status == 401:  # noqa: PLR2004
        headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
    return JSONResponse(body, status_code=status, headers=headers)


def register_run_routes(app: FastAPI, gateway: Gateway) -> None:
    """Register the routes workflow runs call; before the generic API proxy."""

    @app.post(ASSIGN_PATH, include_in_schema=False)
    async def assign_entry(  # noqa: PLR0911 - one exit per refusal
        app: str, table: str, entry: str, request: Request
    ) -> Response:
        surface = gateway.task_source
        runs = None if surface is None else surface.runs
        if surface is None or runs is None:
            return _problem(404, "Not found")
        header = request.headers.get("authorization", "")
        bearer = header[7:].strip() if header[:7].lower() == "bearer " else ""
        if not looks_like_jwt(bearer):
            return _problem(401, "Unauthorized")
        try:
            caller = await runs.authenticate(bearer)
        except TaskSourceError as exc:
            gateway.security.emit("run_call_refused", code=exc.code)
            title = {401: "Unauthorized", 403: "Forbidden"}.get(exc.status, "Service unavailable")
            return _problem(exc.status, title, exc.code)
        identity = caller.identity
        if not identity.groups:
            # Never the groups of an older sign-in for a right to assign.
            gateway.security.emit("run_call_refused", code="groups_missing")
            return _problem(403, "Forbidden", "groups_missing")
        if not (_SLUG.fullmatch(app) and _TABLE.fullmatch(table) and _ENTRY.fullmatch(entry)):
            return _problem(404, "Not found")
        pseudonym = gateway.access_log.pseudonym(identity.tenant, identity.sub)
        rate = surface.rate_per_minute
        taken = await gateway.limiter.take(
            f"runs:{identity.tenant}:{pseudonym}", BucketSpec(rate=rate / 60, burst=rate)
        )
        if not taken.allowed:
            response = _problem(429, "Too many requests")
            response.headers["Retry-After"] = str(taken.retry_after)
            return response
        try:
            body = _Assignment.model_validate(
                parse_strict_json(await read_body(request, _MAX_BODY))
            )
        except BodyTooLargeError:
            return _problem(413, "Payload too large")
        except (StrictJsonError, ValidationError, ValueError):
            return _problem(400, "Bad request", "invalid_input")
        now = gateway.clock()
        tokens = TokenResponse(bearer, None, None, int(caller.expires_at.timestamp()))
        # Lives for this one call and is never stored.
        session = Session(
            id_hash=hashlib.sha256(f"run:{bearer}".encode()).digest(),
            identity=identity,
            sealed_tokens=seal_tokens(gateway.sealed, tokens),
            csrf_hash=b"",
            created_at=now,
            last_seen=now,
            expires_at=min(caller.expires_at, now + timedelta(minutes=5)),
        )
        try:
            result = await gateway.rpc.run_assign(
                session,
                slug=app,
                table=table,
                entry=entry,
                person=body.person,
                data_class=body.data_class,
            )
        except RpcError as exc:
            return rest_error(exc)
        return JSONResponse(result, headers=_NO_STORE)
