"""Administration routes for the information-flow layer (ADR-0020).

==============================================  ==========================================
``GET  /gw/v1/admin/decisions``                 pseudonymous decision log (filters, pages)
``POST /gw/v1/admin/simulate``                  "what if this person made this call?"
``GET  /gw/v1/admin/freezes``                   apps frozen by volume anomalies
``POST /gw/v1/admin/freezes/{app_id}:lift``     lift a freeze (CSRF, step-up)
``GET  /gw/v1/admin/role-mapping``              which claims carry roles, groups and level
==============================================  ==========================================

The role mapping is read-only: it shows how this gateway reads the sign-in
token (claim names, the qualification source and the platform role names it
translates), so an administrator can see which role or group of the identity
provider leads to which right in Studio. It is changed at the identity
provider or in the manager, never here.

Who may read: governance roles only. The decision log never contains a
subject identifier, only the keyed pseudonym; an administrator who looks for
one person passes ``user_sub`` and the gateway pseudonymises it with the same
key, so the log can be searched without ever storing who is who. In the papaia
stack (``PAPAIA_STUDIO_MODE=suite``) looking for one person is purpose-bound:
only the ``auditor`` role (``papaia-auditor``) may pass ``user_sub`` or
``user``; everyone else gets ``403`` with ``STUDIO-AUDIT-001`` (PLT-64-A1). Lifting a
freeze is a change to production behaviour and therefore needs a recent
sign-in like publishing does.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.principal import Principal
from papaia_studio_gateway.claims import BASE_ROLES, ClaimMapping, studio_roles
from papaia_studio_gateway.decisions import DecisionQuery
from papaia_studio_gateway.errors import ErrorCode, RpcError
from papaia_studio_gateway.sessions import Session
from papaia_studio_gateway.web import (
    BodyTooLargeError,
    StrictJsonError,
    parse_strict_json,
    read_body,
)

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway

__all__ = [
    "MAPPING_ROLES",
    "PERSON_FILTER_MODULE_CODE",
    "PERSON_FILTER_ROLE",
    "READ_ROLES",
    "WRITE_ROLES",
    "register_admin_routes",
]

#: Roles that may read decisions and run the simulator.
READ_ROLES = frozenset(
    {"platform_admin", "iso", "auditor", "helpdesk", "dpo", "dpo_reader", "privacy_coordinator"}
)
#: Role that may filter the decision log by person in the papaia stack (PLT-64-A1).
PERSON_FILTER_ROLE = "auditor"
#: Module code of that refusal (platform error table, V-06).
PERSON_FILTER_MODULE_CODE = "STUDIO-AUDIT-001"
#: Roles that may read the role mapping: the administration readers (``_READERS`` of the
#: control plane's ``api/admin.py``), whose page also loads the RBAC overview.
MAPPING_ROLES = frozenset(
    {"platform_admin", "inventory_admin", "works_council_reader", "dpo_reader", "auditor"}
)
#: Roles that may lift a freeze (same people who may pull a kill switch).
WRITE_ROLES = frozenset({"platform_admin", "iso", "killswitch"})
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_MAX_BODY = 16 * 1024


class _Subject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Optional subject id, so owner- and author-dependent outcomes (reach,
    #: author ceiling) can be simulated; nothing is looked up by it (RT-8).
    sub: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    groups: Annotated[list[Annotated[str, Field(max_length=256)]], Field(max_length=200)] = []
    roles: Annotated[list[Annotated[str, Field(max_length=128)]], Field(max_length=50)] = []
    attributes: dict[str, Annotated[str, Field(max_length=256)]] = Field(default_factory=dict)


class _Simulation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_slug: Annotated[str, Field(min_length=1, max_length=64)]
    version: Annotated[str, Field(min_length=1, max_length=64)]
    scope: Annotated[str, Field(min_length=3, max_length=300)]
    subject: _Subject
    label_class: str | None = None


def _problem(status: int, title: str, **extra: Any) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, **extra},
        status_code=status,
        media_type="application/problem+json",
        headers=_NO_STORE,
    )


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("bad timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamp needs a time zone")
    return parsed


def role_mapping_document(claims: ClaimMapping) -> dict[str, Any]:
    """How this gateway reads roles, groups and the level from the sign-in token.

    ``translations`` are the platform role names it turns into Studio roles
    (:data:`BASE_ROLES`), as applied in this mode: ``reviewer`` counts in the
    papaia stack only.
    """
    pattern = claims.qualification_group_pattern
    names = sorted(BASE_ROLES)
    return {
        "claims": {
            "roles": claims.roles,
            "groups": claims.groups,
            "qualification": claims.qualification,
        },
        "qualification_group": None if pattern is None else pattern.pattern,
        "suite": claims.suite,
        "translations": [
            {"idp_role": name, "studio_roles": sorted(BASE_ROLES[name])}
            for name in names
            if studio_roles([name], suite=claims.suite) != {name}
        ],
    }


def register_admin_routes(app: FastAPI, gateway: Gateway) -> None:  # noqa: PLR0915 - one route each
    """Add the information-flow administration routes."""

    async def authorized(
        request: Request, roles: frozenset[str], *, write: bool = False
    ) -> Session | JSONResponse:
        session = await gateway.load_session(request)
        if session is None:
            return _problem(401, "Unauthorized")
        if not session.identity.roles & roles:
            gateway.security.emit(
                "admin_forbidden", tenant=session.identity.tenant, path=request.url.path[:80]
            )
            return _problem(403, "Forbidden")
        if write:
            refusal = gateway.write_refusal(request, session)
            if refusal is not None:
                return refusal
        return session

    @app.get("/gw/v1/admin/decisions")
    async def decisions(  # noqa: PLR0913, PLR0917 - query filters
        request: Request,
        user_sub: str | None = None,
        user: str | None = None,
        app_id: str | None = None,
        decision: str | None = None,
        reason: str | None = None,
        decision_id: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
        page_token: str | None = None,
    ) -> Response:
        session = await authorized(request, READ_ROLES)
        if isinstance(session, JSONResponse):
            return session
        tenant = session.identity.tenant
        if (
            gateway.config.suite
            and (user_sub or user)
            and PERSON_FILTER_ROLE not in session.identity.roles
        ):
            # Purpose-bound: in the stack only the auditor looks for one person.
            gateway.security.emit(
                "person_filter_refused", tenant=tenant, path=request.url.path[:80]
            )
            return _problem(
                403,
                "Forbidden",
                code="person_filter_refused",
                module_code=PERSON_FILTER_MODULE_CODE,
            )
        pseudonym = user
        if user_sub:
            pseudonym = gateway.access_log.pseudonym(tenant, user_sub[:256])
        try:
            query = DecisionQuery(
                tenant=tenant,
                user=pseudonym,
                app_id=app_id,
                decision=decision if decision in {"allow", "deny"} else None,
                reason=reason,
                decision_id=decision_id,
                since=_parse_time(since),
                until=_parse_time(until),
                limit=max(1, min(limit, 200)),
            )
            rows, token = await gateway.rpc.decisions.query(query, page_token)
        except ValueError:
            return _problem(400, "Invalid filter")
        gateway.security.emit(
            "decision_log_read",
            tenant=tenant,
            reader=gateway.access_log.pseudonym(tenant, session.identity.sub),
            filtered_user=pseudonym is not None,
        )
        return JSONResponse(
            {"items": [r.to_json() for r in rows], "next_page_token": token}, headers=_NO_STORE
        )

    @app.post("/gw/v1/admin/simulate")
    async def simulate(request: Request) -> Response:
        session = await authorized(request, READ_ROLES)
        if isinstance(session, JSONResponse):
            return session
        if not gateway.csrf_ok(request, session):
            return _problem(403, "Forbidden")
        try:
            body = await read_body(request, _MAX_BODY)
            spec = _Simulation.model_validate(parse_strict_json(body))
        except (BodyTooLargeError, StrictJsonError, ValidationError, ValueError):
            return _problem(400, "Invalid simulation")
        identity = session.identity
        subject = Principal(
            sub=spec.subject.sub or "simulated-subject",
            tenant=identity.tenant,
            groups=frozenset(spec.subject.groups),
            roles=frozenset(spec.subject.roles),
            attributes=spec.subject.attributes,
        )
        label: DataClass | None = (
            None if spec.label_class is None else parse_data_class(spec.label_class)
        )
        try:
            result = await gateway.rpc.simulate(
                session,
                slug=spec.app_slug,
                release_id=spec.version,
                subject=subject,
                scope=spec.scope,
                label_class=label,
            )
        except RpcError as exc:
            status = {ErrorCode.NOT_FOUND: 404, ErrorCode.UNAVAILABLE: 503}.get(exc.code, 400)
            return _problem(status, exc.code.value)
        return JSONResponse(result, headers=_NO_STORE)

    @app.get("/gw/v1/admin/role-mapping")
    async def role_mapping(request: Request) -> Response:
        session = await authorized(request, MAPPING_ROLES)
        if isinstance(session, JSONResponse):
            return session
        return JSONResponse(role_mapping_document(gateway.claims), headers=_NO_STORE)

    @app.get("/gw/v1/admin/freezes")
    async def freezes(request: Request) -> Response:
        session = await authorized(request, READ_ROLES)
        if isinstance(session, JSONResponse):
            return session
        items = await gateway.rpc.volume.store.freezes(session.identity.tenant)
        return JSONResponse({"items": [f.to_json() for f in items]}, headers=_NO_STORE)

    @app.post("/gw/v1/admin/freezes/{app_id}:lift")
    async def lift(app_id: str, request: Request) -> Response:
        session = await authorized(request, WRITE_ROLES, write=True)
        if isinstance(session, JSONResponse):
            return session
        tenant = session.identity.tenant
        if not await gateway.rpc.volume.store.lift(tenant, app_id[:64]):
            return _problem(404, "Not found")
        gateway.security.emit(
            "app_freeze_lifted",
            tenant=tenant,
            app=app_id[:64],
            by=gateway.access_log.pseudonym(tenant, session.identity.sub),
        )
        return Response(status_code=204, headers=_NO_STORE)
