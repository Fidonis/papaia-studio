"""``POST /gw/v1/admin/models/test``: test a model in force (ADR-0110).

The test makes the gateway call an address, so it asks for what registering that
address asks for: the role ``platform_admin``, a recent sign-in and an entry that a
second person has approved. The control plane checks role and entry again and
writes the trail before anything is sent. What is sent and what comes back:
:mod:`papaia_studio_gateway.model_test`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_core.policy import KillSwitchSet
from papaia_studio_core.scopes import Scope
from papaia_studio_gateway.controlplane import ControlPlaneError, LlmBackendConfig, PolicyBundle
from papaia_studio_gateway.errors import RpcError
from papaia_studio_gateway.halt import Effect
from papaia_studio_gateway.model_test import TestResult
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.sessions import Session
from papaia_studio_gateway.web import (
    BodyTooLargeError,
    StrictJsonError,
    parse_strict_json,
    read_body,
)
from papaia_studio_gateway.write_lock import stopped_problem

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway

__all__ = ["MODEL_TEST_ROLES", "register_model_routes"]

#: Role that may test a model: the one that may propose it.
MODEL_TEST_ROLES = frozenset({"platform_admin"})
#: Five tests at once, then one every fifteen seconds, for the whole tenant.
_BUCKET = BucketSpec(rate=1 / 15, burst=5)
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_MAX_BODY = 1024


class _ModelTest(BaseModel):
    """What to test: names of the catalog only, never an address, a model or a key."""

    model_config = ConfigDict(extra="forbid")

    alias: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]
    backend: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]


def _in_force(bundle: PolicyBundle, spec: _ModelTest) -> LlmBackendConfig | None:
    model = bundle.llm_model(spec.alias)
    if model is None or model.state != "active":
        return None
    return next((b for b in model.backends if b.id == spec.backend), None)


def _model_stopped(switches: KillSwitchSet, tenant: str, alias: str) -> bool:
    """Whether an emergency stop covers model calls of the tenant or of this alias."""
    # No app calls here, so only the levels that need none can match.
    return any(
        switches.match(
            tenant=tenant,
            app_id="",
            release_id="",
            owners=(),
            scope=Scope.llm(alias, with_data=with_data),
        )
        is not None
        for with_data in (False, True)
    )


def _problem(status: int, title: str, **extra: Any) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, **extra},
        status_code=status,
        media_type="application/problem+json",
        headers=_NO_STORE,
    )


def register_model_routes(app: FastAPI, gateway: Gateway) -> None:
    """Add the route that tests a model."""

    async def admitted(request: Request) -> Session | JSONResponse:
        """The administrator's session, or the refusal of this request."""
        session = await gateway.load_session(request)
        if session is None:
            return _problem(401, "Unauthorized")
        tenant = session.identity.tenant
        if not session.identity.roles & MODEL_TEST_ROLES:
            gateway.security.emit("admin_forbidden", tenant=tenant, path=request.url.path[:80])
            return _problem(403, "Forbidden")
        refusal = gateway.write_refusal(request, session)
        if refusal is not None:
            return refusal
        # Only a model is asked: the halt stops it.
        stopped = gateway.halt.stops(Effect.MODEL)
        if stopped is not None:
            return stopped_problem(stopped, session.identity.locale)
        taken = await gateway.limiter.take(f"model-test:{tenant}", _BUCKET)
        if not taken.allowed:
            refusal = _problem(429, "Too many requests")
            refusal.headers["Retry-After"] = str(taken.retry_after)
            return refusal
        return session

    async def record_model_test(session: Session, spec: _ModelTest) -> JSONResponse | None:
        """The control plane's consent and trail entry; its refusal otherwise."""
        identity = session.identity
        try:
            status = await gateway.control_plane.record_model_test(
                tenant=identity.tenant,
                assertion=gateway.tokens.mint_principal_assertion(
                    identity.principal(session.created_at),
                    display_name=identity.display_name,
                    qualification_claims=identity.qualification_claims(),
                ),
                alias=spec.alias,
                backend=spec.backend,
            )
        except ControlPlaneError:
            return _problem(503, "Unavailable")
        if status == 204:  # noqa: PLR2004
            return None
        if status == 404:  # noqa: PLR2004
            return _problem(404, "Not found", code="model_not_in_force")
        return _problem(403, "Forbidden") if status in {401, 403} else _problem(503, "Unavailable")

    @app.post("/gw/v1/admin/models/test")
    async def test_model(request: Request) -> Response:  # noqa: PLR0911 - one exit per refusal
        session = await admitted(request)
        if isinstance(session, JSONResponse):
            return session
        tenant = session.identity.tenant
        try:
            body = await read_body(request, _MAX_BODY)
            spec = _ModelTest.model_validate(parse_strict_json(body))
        except (BodyTooLargeError, StrictJsonError, ValidationError, ValueError):
            return _problem(400, "Invalid request")
        try:
            if _model_stopped(gateway.state.killswitches(), tenant, spec.alias):
                return _problem(409, "Stopped", code="model_stopped")
            bundle = await gateway.state.bundle(tenant)
        except RpcError:
            return _problem(503, "Unavailable")
        backend = _in_force(bundle, spec)
        if backend is None:
            return _problem(404, "Not found", code="model_not_in_force")
        refused = await record_model_test(session, spec)
        if refused is not None:
            return refused
        tester = gateway.rpc.model_tester()
        outcome = tester.refused(backend, bundle.parsed_preset(), gateway.rpc.platform_routes())
        result = (
            TestResult(outcome, None, 0.0)
            if outcome is not None
            else await tester.run(spec.alias, backend)
        )
        gateway.security.emit(
            "model_tested",
            tenant=tenant,
            model=spec.alias,
            backend=spec.backend,
            outcome=result.outcome,
            by=gateway.access_log.pseudonym(tenant, session.identity.sub),
        )
        return JSONResponse(result.to_json(), headers=_NO_STORE)
