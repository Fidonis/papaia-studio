"""Flow processes and enabling requests for the console (ADR-0092, ADR-0123).

=====================================================  =====================================
``GET /gw/v1/flow/processes``                          workflows the person may start
``POST /gw/v1/flow/enable-requests``                   ask to enable one for apps
``GET /gw/v1/flow/enable-requests``                    open requests (administrators)
``POST /gw/v1/flow/enable-requests/{id}/decline``      decline one (administrators)
``GET /gw/v1/flow/delegation``                         where the person grants the delegation
``POST /gw/v1/flow/app-uses``                          workflows that use the named apps
``GET /gw/v1/flow/workflow-requests``                  the person's requests for workflows
``POST /gw/v1/flow/workflow-requests``                 ask Flow for a new workflow
=====================================================  =====================================

``app-uses`` only reads; it is a ``POST`` because it names up to 50 apps in
its body, so the overview needs one call and Flow a bounded number. What an app
is used by, and what became of a request, is Flow's answer to the person: Flow
lists only workflows the person may see. A Flow before 0.5 offers neither; the
answer then has the state ``unsupported`` and the console keeps its earlier
words and its text to copy.

Only the console's session reaches these routes: a shared terminal is refused,
writes need the CSRF token, bodies are small and strictly parsed. Which
workflows a person may start is Flow's answer to that person; Studio adds
whether an approved start target or an open request exists. Flow missing,
stopped or failing is a state of the answer, never an error page.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_core.observability import current_request_id
from papaia_studio_gateway.controlplane import ControlPlaneError, FlowDeclined, FlowRequested
from papaia_studio_gateway.errors import ErrorCode, RpcError, flow_error, reason_error
from papaia_studio_gateway.flow_steps import (
    ASSIGN_OPERATION,
    REQUEST_DESCRIPTION_MAX,
    REQUEST_TITLE_MAX,
    FlowProcess,
    FlowReference,
    FlowStepError,
    FlowSteps,
    app_path,
    app_uses,
    origin_label,
)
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
#: A Flow that is there but does not offer the route yet (before 0.5).
UseState = Literal["ready", "absent", "stopped", "unavailable", "unsupported"]
#: Apps in one ``app-uses`` call, Flow calls at a time and the time for all of them.
_MAX_APPS: Final = 50
_PARALLEL: Final = 4
_USES_SECONDS: Final = 15.0
#: 50 apps of about 120 bytes each.
_MAX_USES_BODY: Final = 16 * 1024
#: Title, a description of 4000 characters (each up to four bytes or an escape) and the app.
_MAX_REQUEST_BODY: Final = 40 * 1024
_SLUG_PATTERN: Final = r"^[a-z0-9-]{3,40}$"
_UUID_PATTERN: Final = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
#: Prefix of the key Flow keeps for a request, so that a repeat files it once.
_REQUEST_KEY_PREFIX: Final = "studio-request-"


class _EnableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workflow: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]


class _Decline(BaseModel):
    """What the person who asked reads; without a body there is no reason."""

    model_config = ConfigDict(extra="forbid", strict=True)

    reason: Annotated[str, Field(min_length=1, max_length=500)] | None = None


class _AppAsked(BaseModel):
    """One app of ``app-uses``: what the console knows of it from the release."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: Annotated[str, Field(pattern=_UUID_PATTERN)]
    slug: Annotated[str, Field(pattern=_SLUG_PATTERN)]
    #: The app's code serves a Flow step (link ``task``).
    serves: bool = False
    #: A table of the app may be assigned by a run (link ``assign``).
    assigns: bool = False


class _UsesAsked(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    apps: Annotated[list[_AppAsked], Field(min_length=1, max_length=_MAX_APPS)]


class _RequestApp(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Annotated[str, Field(pattern=_UUID_PATTERN)]
    slug: Annotated[str, Field(pattern=_SLUG_PATTERN)]
    name: Annotated[str, Field(min_length=1, max_length=200)]


class _WorkflowRequest(BaseModel):
    """A request for a workflow as the console sends it; ``key`` names the attempt."""

    model_config = ConfigDict(extra="forbid", strict=True)

    title: Annotated[str, Field(min_length=1, max_length=REQUEST_TITLE_MAX)]
    description: Annotated[str, Field(max_length=REQUEST_DESCRIPTION_MAX)] = ""
    app: _RequestApp | None = None
    key: Annotated[str, Field(pattern=_UUID_PATTERN)]


def _request_key(session: Session, key: str) -> str:
    """The key Flow keeps: one per session and attempt, never the console's own value."""
    material = f"{session.id_hash.hex()}\x1f{key}".encode()
    return _REQUEST_KEY_PREFIX + hashlib.sha256(material).hexdigest()


def _use_state(exc: FlowStepError) -> UseState:
    return "unsupported" if exc.kind == "unsupported" else "unavailable"


async def _bounded[T](calls: list[Callable[[], Awaitable[T]]]) -> list[T]:
    """Run ``calls`` a few at a time, all within :data:`_USES_SECONDS`."""
    slots = asyncio.Semaphore(_PARALLEL)

    async def one(call: Callable[[], Awaitable[T]]) -> T:
        async with slots:
            return await call()

    async with asyncio.timeout(_USES_SECONDS):
        answers = await asyncio.gather(*(one(c) for c in calls), return_exceptions=True)
    for answer in answers:
        if isinstance(answer, BaseException):
            raise answer
    return [a for a in answers if not isinstance(a, BaseException)]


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

    async def as_person(session: Session) -> tuple[UseState, FlowSteps | None, str]:
        """Flow's routes and the person's token, or the state that stands in their way."""
        state = flow_state()
        if state != "ready":
            return state, None, ""
        try:
            steps, token = await gateway.rpc.flow_as_person(session)
        except RpcError as exc:
            if exc.code is ErrorCode.SESSION_EXPIRED:
                raise
            _LOG.info("flow unavailable for the person: %s", exc.reason_codes[0])
            connected = "flow_not_connected" not in exc.reason_codes
            return ("unavailable" if connected else "absent"), None, ""
        return "ready", steps, token

    @app.post("/gw/v1/flow/app-uses", include_in_schema=False)
    async def flow_app_uses(request: Request) -> Response:
        """Per app, the workflows the person may see that use it (Flow ADR 0234)."""
        try:
            session = await admitted(request, write=True)
            try:
                asked = _UsesAsked.model_validate(
                    parse_strict_json(await read_body(request, _MAX_USES_BODY))
                )
            except (BodyTooLargeError, StrictJsonError, ValueError, ValidationError):
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "apps") from None
            state, steps, token = await as_person(session)
        except RpcError as exc:
            return rest_error(exc)
        apps: dict[str, Any] = {}
        if steps is not None:
            # Every route once: the ids and slugs of the apps that serve a step,
            # the operation once for all apps with entries to assign.
            paths = sorted(
                {app_path(ref) for a in asked.apps if a.serves for ref in (a.id, a.slug)}
                | ({ASSIGN_OPERATION} if any(a.assigns for a in asked.apps) else set())
            )
            request_id = current_request_id()

            def read(path: str) -> Callable[[], Awaitable[tuple[tuple[FlowReference, ...], bool]]]:
                return lambda: steps.references(path, token=token, request_id=request_id)

            try:
                answers = dict(zip(paths, await _bounded([read(p) for p in paths]), strict=True))
            except FlowStepError as exc:
                # Flow refusing the person's token is no ended session of the console.
                _LOG.info("flow references unavailable: %s", exc.kind)
                state = _use_state(exc)
            except TimeoutError:
                _LOG.info("flow references took too long")
                state = "unavailable"
            else:
                operation = answers.get(ASSIGN_OPERATION, ((), False))
                for app_asked in asked.apps:
                    own = (
                        [answers[app_path(r)] for r in (app_asked.id, app_asked.slug)]
                        if (app_asked.serves)
                        else []
                    )
                    parts = [*own, operation] if app_asked.assigns else own
                    uses = app_uses(
                        (ref for found, _ in parts for ref in found),
                        app_id=app_asked.id,
                        slug=app_asked.slug,
                        assigns=app_asked.assigns,
                    )
                    apps[app_asked.id] = {
                        "uses": [u.to_dict() for u in uses],
                        "truncated": any(more for _, more in parts),
                    }
        return JSONResponse(
            {
                "state": state,
                "apps": apps if state == "ready" else {},
                "console": flow_console("ready") if state == "ready" else None,
            },
            headers=_NO_STORE,
        )

    @app.get("/gw/v1/flow/workflow-requests", include_in_schema=False)
    async def my_workflow_requests(request: Request) -> Response:
        """The person's own requests for workflows with state and reason (Flow ADR 0235)."""
        try:
            session = await admitted(request, write=False)
            state, steps, token = await as_person(session)
            items: list[dict[str, Any]] = []
            open_max = 0
            if steps is not None:
                try:
                    found, open_max = await steps.my_requests(
                        token=token, request_id=current_request_id()
                    )
                    items = [r.to_dict() for r in found]
                except FlowStepError as exc:
                    _LOG.info("flow requests unavailable: %s", exc.kind)
                    state = _use_state(exc)
        except RpcError as exc:
            return rest_error(exc)
        return JSONResponse(
            {
                "state": state,
                "items": items,
                "open_max": open_max,
                "console": flow_console("ready") if state == "ready" else None,
            },
            headers=_NO_STORE,
        )

    @app.post("/gw/v1/flow/workflow-requests", include_in_schema=False)
    async def submit_workflow_request(request: Request) -> Response:
        """Ask Flow for a workflow as the person; Flow's authors decide in its console."""
        try:
            session = await admitted(request, write=True)
            try:
                spec = _WorkflowRequest.model_validate(
                    parse_strict_json(await read_body(request, _MAX_REQUEST_BODY))
                )
            except (BodyTooLargeError, StrictJsonError, ValueError, ValidationError):
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "request") from None
            title = " ".join(spec.title.split())
            if not title:
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "title")
            state, steps, token = await as_person(session)
            if steps is None:
                raise reason_error("flow_not_connected", ErrorCode.UNAVAILABLE)
            app_asked = spec.app
            try:
                request_id, request_state = await steps.submit_request(
                    title=title,
                    description=spec.description.strip(),
                    app_ref=None if app_asked is None else app_asked.id,
                    origin="Studio"
                    if app_asked is None
                    else origin_label(app_asked.name, slug=app_asked.slug),
                    key=_request_key(session, spec.key),
                    token=token,
                    request_id=current_request_id(),
                )
            except FlowStepError as exc:
                raise _request_refused(exc) from exc
        except RpcError as exc:
            return rest_error(exc)
        return JSONResponse(
            {"id": request_id, "state": request_state}, status_code=201, headers=_NO_STORE
        )


def _request_refused(exc: FlowStepError) -> RpcError:
    """Studio's answer to a request Flow did not take; never Flow's text."""
    if exc.kind == "unsupported":
        return reason_error("flow_requests_unsupported", ErrorCode.NOT_FOUND)
    if exc.kind == "refused" and exc.refusal.reason is not None:
        return flow_error(exc.refusal.reason)
    if exc.kind == "invalid":
        return reason_error("flow_request_invalid", ErrorCode.INVALID_PARAMS)
    return RpcError.gateway(ErrorCode.UNAVAILABLE, "flow", retry_after=30)
