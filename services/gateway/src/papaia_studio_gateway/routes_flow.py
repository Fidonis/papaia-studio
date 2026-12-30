"""Flow processes and enabling requests for the console (ADR-0092).

=====================================================  =====================================
``GET /gw/v1/flow/processes``                          workflows the person may start
``POST /gw/v1/flow/enable-requests``                   ask to enable one for apps
``GET /gw/v1/flow/enable-requests``                    open requests (administrators)
``POST /gw/v1/flow/enable-requests/{id}/decline``      decline one (administrators)
``GET /gw/v1/flow/delegation``                         where the person grants the delegation
=====================================================  =====================================

Only the console's session reaches these routes: a shared terminal is refused,
writes need the CSRF token, bodies are small and strictly parsed. Which
workflows a person may start is Flow's answer to that person; Studio adds
whether an approved start target or an open request exists. Flow missing,
stopped or failing is a state of the answer, never an error page.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_gateway.controlplane import ControlPlaneError, FlowDeclined, FlowRequested
from papaia_studio_gateway.errors import ErrorCode, RpcError, reason_error
from papaia_studio_gateway.flow_steps import FlowProcess
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.routes_devices import rest_error
from papaia_studio_gateway.web import (
    BodyTooLargeError,
    StrictJsonError,
    is_cross_site,
    parse_strict_json,
    read_body,
)

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway
    from papaia_studio_gateway.sessions import Session

__all__ = ["register_flow_routes"]

_LOG = logging.getLogger("papaia_studio.gateway.flow")
_NO_STORE: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
#: Per person: the builder reads the list when a block is set up.
_BUCKET: Final = BucketSpec(rate=30 / 60, burst=20)
_MAX_BODY: Final = 1024
#: A reason of 500 characters, each up to four bytes or an escape.
_MAX_DECLINE: Final = 8 * 1024
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

State = Literal["ready", "absent", "stopped", "unavailable"]


class _EnableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflow: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]


class _Decline(BaseModel):
    """What the person who asked reads; without a body there is no reason."""

    model_config = ConfigDict(extra="forbid", strict=True)

    reason: Annotated[str, Field(min_length=1, max_length=500)] | None = None


def _shown(
    process: FlowProcess, target: str | None, *, requested: bool, declined: FlowDeclined | None
) -> dict[str, Any]:
    return {
        "workflow": process.workflow,
        "title": dict(process.title),
        "description": None if process.description is None else dict(process.description),
        "target": target,
        "requested": requested,
        # The answer to the person's own last request; a new request replaces it.
        "declined": None
        if declined is None or requested or target is not None
        else {
            "at": declined.closed_at.isoformat(),
            "reason": declined.reason,
            "expired": declined.expired,
        },
        "fields": [dict(field) for field in process.fields],
        "unsupported": list(process.unsupported),
    }


def register_flow_routes(  # noqa: PLR0915 - route table
    app: FastAPI, gateway: Gateway
) -> None:
    """Add the console's Flow routes."""

    async def admitted(request: Request, *, write: bool) -> Session:
        """The console's session, or the refusal of this request."""
        session = await gateway.load_session(request)
        if session is None:
            raise RpcError.gateway(ErrorCode.SESSION_EXPIRED)
        tenant = session.identity.tenant
        if is_cross_site(request, gateway.config.public_url) or (
            write and not gateway.csrf_ok(request, session)
        ):
            gateway.security.emit("csrf_failure", tenant=tenant, path="flow")
            raise RpcError.gateway(ErrorCode.CSRF_FAILED)
        if session.is_kiosk:
            gateway.security.emit("kiosk_route_refused", tenant=tenant)
            raise RpcError.gateway(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
        if request.url.query:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "no parameters")
        pseudonym = gateway.access_log.pseudonym(tenant, session.identity.sub)
        taken = await gateway.limiter.take(f"flow:{tenant}:{pseudonym}", _BUCKET)
        if not taken.allowed:
            raise RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=taken.retry_after)
        return session

    def assertion(session: Session) -> str:
        identity = session.identity
        return gateway.tokens.mint_principal_assertion(
            identity.principal(session.created_at),
            display_name=identity.display_name,
            qualification_claims=identity.qualification_claims(),
        )

    def flow_state() -> State:
        links = gateway.links
        if links is not None:
            return links.flow_state()
        return "ready" if gateway.rpc.flow_connected else "absent"

    async def processes_of(session: Session) -> tuple[State, tuple[FlowProcess, ...]]:
        state = flow_state()
        if state != "ready":
            return state, ()
        try:
            return "ready", await gateway.rpc.flow_processes(session)
        except RpcError as exc:
            if exc.code is ErrorCode.SESSION_EXPIRED:
                raise
            _LOG.info("flow processes unavailable: %s", exc.reason_codes[0])
            # No confirmed pairing: for the person Flow is simply not connected.
            connected = "flow_not_connected" not in exc.reason_codes
            return ("unavailable" if connected else "absent"), ()

    async def start_targets(tenant: str) -> dict[str, str]:
        """Workflow -> name of the start target in force (the first by name)."""
        bundle = await gateway.state.bundle(tenant)
        found: dict[str, str] = {}
        for target in sorted(bundle.egress_targets, key=lambda t: t.target):
            if target.channel == "flow" and target.mode == "start" and target.workflow:
                found.setdefault(target.workflow, target.target)
        return found

    def flow_console(state: State) -> str | None:
        """Flow's console for links to a workflow or a run; only an https address."""
        if state != "ready":
            return None
        links = gateway.links
        if links is None:
            url = gateway.rpc.flow_console_url
        else:
            configured = links.flow()
            url = None if configured is None else configured.console_url
        if url is None:
            return None
        url = url.rstrip("/")
        return url if url.startswith("https://") else None

    @app.get("/gw/v1/flow/processes", include_in_schema=False)
    async def flow_processes(request: Request) -> Response:
        """The person's processes with their fields; empty with a state when Flow is not there."""
        try:
            session = await admitted(request, write=False)
            tenant = session.identity.tenant
            state, processes = await processes_of(session)
            targets = await start_targets(tenant) if processes else {}
        except RpcError as exc:
            return rest_error(exc)
        asked = FlowRequested()
        if processes:
            try:
                asked = await gateway.control_plane.flow_requested(
                    tenant=tenant, assertion=assertion(session)
                )
            except ControlPlaneError as exc:
                # The list is useful without it; asking twice files one request.
                _LOG.info("open flow requests unavailable: %s", exc)
        requested = set(asked.workflows)
        declined = {d.workflow: d for d in asked.declined}
        items = [
            _shown(
                p,
                targets.get(p.workflow),
                requested=p.workflow in requested,
                declined=declined.get(p.workflow),
            )
            for p in processes
        ]
        return JSONResponse(
            {"state": state, "items": items, "console": flow_console(state)}, headers=_NO_STORE
        )

    @app.get("/gw/v1/flow/delegation", include_in_schema=False)
    async def flow_delegation(request: Request) -> Response:
        """Flow's own page for the delegation, from the platform catalog; else ``null``.

        The shell offers it beside an app whose start Flow refused for want of a
        delegation. An app frame can neither read nor open it.
        """
        try:
            await admitted(request, write=False)
        except RpcError as exc:
            return rest_error(exc)
        url = None if gateway.links is None else gateway.links.delegation_page()
        return JSONResponse({"url": url}, headers=_NO_STORE)

    @app.post("/gw/v1/flow/enable-requests", include_in_schema=False)
    async def request_enabling(request: Request) -> Response:
        """Ask the administrators to enable one of the person's own processes for apps."""
        try:
            session = await admitted(request, write=True)
            try:
                spec = _EnableRequest.model_validate(
                    parse_strict_json(await read_body(request, _MAX_BODY))
                )
            except (BodyTooLargeError, StrictJsonError, ValueError, ValidationError):
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "workflow") from None
            state, processes = await processes_of(session)
            if state != "ready":
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "flow", retry_after=30)
            process = next((p for p in processes if p.workflow == spec.workflow), None)
            if process is None:
                # Not said whether it exists: the person may not start it.
                raise RpcError.gateway(ErrorCode.NOT_FOUND, "process")
            tenant = session.identity.tenant
            try:
                status = await gateway.control_plane.flow_enable_request(
                    tenant=tenant,
                    assertion=assertion(session),
                    workflow=process.workflow,
                    title=process.title["de"],
                )
            except ControlPlaneError as exc:
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "request", retry_after=30) from exc
            if status == 403:  # noqa: PLR2004
                refusal = RpcError.gateway(ErrorCode.FORBIDDEN_OR_NOT_FOUND, "build right")
                refusal.module_code = "STUDIO-BUILD-001"
                raise refusal
            if status == 409:  # noqa: PLR2004
                raise reason_error("flow_process_enabled", ErrorCode.CONFLICT)
            if status != 202:  # noqa: PLR2004
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "request", retry_after=30)
        except RpcError as exc:
            return rest_error(exc)
        return JSONResponse({"state": "requested"}, status_code=202, headers=_NO_STORE)

    @app.get("/gw/v1/flow/enable-requests", include_in_schema=False)
    async def enabling_requests(request: Request) -> Response:
        """Open requests for the people who enable targets; nobody else sees them."""
        try:
            session = await admitted(request, write=False)
            try:
                items = await gateway.control_plane.flow_enable_requests(
                    tenant=session.identity.tenant, assertion=assertion(session)
                )
            except ControlPlaneError as exc:
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "requests", retry_after=30) from exc
            if items is None:
                raise RpcError.gateway(ErrorCode.FORBIDDEN_OR_NOT_FOUND, "requests")
        except RpcError as exc:
            return rest_error(exc)
        return JSONResponse(
            {"items": [item.model_dump(mode="json") for item in items]}, headers=_NO_STORE
        )

    @app.post("/gw/v1/flow/enable-requests/{request_id}/decline", include_in_schema=False)
    async def decline_enabling(request_id: str, request: Request) -> Response:
        """Close a request without enabling the process."""
        try:
            session = await admitted(request, write=True)
            if not _UUID.fullmatch(request_id):
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "request")
            try:
                body = await read_body(request, _MAX_DECLINE)
                answer = _Decline.model_validate(parse_strict_json(body) if body.strip() else {})
            except (BodyTooLargeError, StrictJsonError, ValueError, ValidationError):
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "reason") from None
            try:
                status = await gateway.control_plane.flow_enable_decline(
                    tenant=session.identity.tenant,
                    assertion=assertion(session),
                    request_id=request_id,
                    reason=answer.reason,
                )
            except ControlPlaneError as exc:
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "request", retry_after=30) from exc
            if status == 403:  # noqa: PLR2004
                raise RpcError.gateway(ErrorCode.FORBIDDEN_OR_NOT_FOUND, "request")
            if status == 404:  # noqa: PLR2004
                raise reason_error("flow_enable_request_unknown", ErrorCode.NOT_FOUND)
            if status != 204:  # noqa: PLR2004
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "request", retry_after=30)
        except RpcError as exc:
            return rest_error(exc)
        return Response(status_code=204, headers=_NO_STORE)
