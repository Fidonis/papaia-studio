"""Connections offered by the platform catalog (S-03, ADR-0070).

``GET /api/v1/platform-sources`` lists every entry of the catalog the core
renders, with its origin, its functions (effect and data class) and whether a
connector was made from it. ``POST /api/v1/platform-sources/{id}:connect``
submits a connector proposal; it never creates an active connector (HTTP 202
with the pending entry). Rights are checked on every request.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Path, Response
from pydantic import Field
from sqlalchemy import select

from papaia_studio_control_plane.api.schemas import (
    ConnectorOut,
    DataOwner,
    Input,
    Name,
    Output,
)
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.models import Connector, OfferedSource
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import platform_sources
from papaia_studio_core.platform_services import parse_origin, service_from_entry

router = APIRouter(prefix="/platform-sources", tags=["catalog"])

SourceId = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$")]


class OfferedFunctionOut(Output):
    """A declared function: what it does to data and the highest class it handles."""

    name: str
    title: dict[str, str]
    #: ``read``, ``write``, ``send``, ``delete`` or ``check``.
    effect: str
    data_class: str


class OfferedSourceOut(Output):
    """A catalog entry offered as a connection."""

    id: str
    #: Add-on name or ``core:<profile>``.
    provider: str
    version: str
    #: ``mcp``, ``rest``, ``ui`` or ``me``.
    kind: str
    title: dict[str, str]
    #: ``offered`` or ``missing`` (the catalog no longer lists it).
    state: str
    origin: str
    connectable: bool
    #: Why it cannot be connected, as an English sentence.
    reason: str | None = None
    #: The same as a stable code, for the interface language.
    reason_code: str | None = None
    audience: str | None = None
    max_class: str | None = None
    functions: list[OfferedFunctionOut] = Field(default_factory=list)
    #: Connectors made from this source (active or waiting for approval).
    connectors: list[str] = Field(default_factory=list)


class ConnectIn(Input):
    """Connect an offered source under a connector name."""

    name: Name
    #: ``person:<sub>`` or ``group:<name>``; who decides about the connection's data.
    data_owner: DataOwner | None = None


def _out(row: OfferedSource, connectors: list[str]) -> OfferedSourceOut:
    service = service_from_entry(row.entry)
    return OfferedSourceOut(
        id=row.source_id,
        provider=row.provider,
        version=row.version,
        kind=row.kind,
        title=service.title,
        state=row.state,
        origin=service.origin,
        connectable=service.connectable and row.state == "offered",
        reason=service.reason,
        reason_code=service.reason_code,
        audience=service.audience,
        max_class=service.max_class.value if service.max_class else None,
        functions=[
            OfferedFunctionOut(
                name=f.name, title=f.title, effect=f.effect, data_class=f.data_class.value
            )
            for f in service.functions
        ],
        connectors=connectors,
    )


@router.get("", response_model=list[OfferedSourceOut])
async def list_offered(session: SessionDep, actor: ActorDep) -> list[OfferedSourceOut]:
    """Entries of the platform catalog (empty when Studio runs without one)."""
    actor.require_role(Role.CONNECTOR_ADMIN, Role.PLATFORM_ADMIN, *COMPLIANCE_READERS)
    rows = (
        await session.execute(
            select(OfferedSource)
            .where(OfferedSource.tenant_id == actor.tenant)
            .order_by(OfferedSource.provider, OfferedSource.source_id)
        )
    ).scalars()
    made: dict[tuple[str, str], list[str]] = {}
    for name, origin in await session.execute(
        select(Connector.name, Connector.origin).where(
            Connector.tenant_id == actor.tenant, Connector.origin.is_not(None)
        )
    ):
        parsed = parse_origin(origin)
        if parsed is not None:
            made.setdefault((parsed[0], parsed[1]), []).append(name)
    return [_out(r, sorted(made.get((r.provider, r.source_id), []))) for r in rows]


@router.post(
    "/{source_id}:connect",
    response_model=ConnectorOut,
    status_code=202,
    responses={202: {"description": "Connector proposal waiting for approval"}},
)
async def connect_source(
    source_id: SourceId,
    body: ConnectIn,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    response: Response,
) -> Any:
    """Propose a connector for the source; a second administrator and the data owner approve."""
    return await platform_sources.connect(
        ctx,
        session,
        actor,
        source_id,
        name=body.name,
        data_owner=body.data_owner,
        response=response,
    )
