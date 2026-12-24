"""Connections offered by the platform catalog and how they become connectors (S-03).

Three duties:

* **Sync.** The job ``platform_catalog_sync`` reads the catalog the core
  renders (``PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE``, mounted read-only)
  with the kit's checks every ``platform_services_poll_seconds`` (30 s), so a
  new entry is offered within 60 s without a restart. No file means Studio
  runs stand-alone and nothing changes; an invalid file changes nothing
  either (the last valid state stays). Every entry becomes an
  ``offered_sources`` row with origin ``platform:<provider>/<id>@<version>``,
  never an active connector; an entry a valid file no longer lists becomes
  ``missing``, and connectors made from it are marked ``source_missing`` in
  the policy bundle (the gateway refuses them). An entry whose
  ``approval_hash`` changed (a changed declaration, for example a function
  that now writes) is stored and reported as ``changed`` with a notice to
  connector administrators. A stop, a start or a changed list of approved
  callers is stored without a report. Every change is one trail event.
* **Connect.** Builds a connector from an offer and submits it through the
  normal connector route. A creation always waits for approval; nothing here
  writes an active connector.
* **Two approvals.** A connector change that names a data owner is applied
  only after a catalog approver *and* the data owner approved it, two
  different people, neither of them the proposer.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, forbidden, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import ConfigChange, Connector, OfferedSource
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_core.classes import strict_data_class
from papaia_studio_core.four_eyes import SELF_APPROVAL_FLAG
from papaia_studio_core.model_routes import PlatformRoutes, RouteProblem
from papaia_studio_core.platform_services import (
    MAX_BYTES,
    OfferedService,
    PlatformCatalogue,
    approval_hash,
    connector_proposal,
    load_catalogue,
    parse_origin,
    service_from_entry,
)

__all__ = [
    "SYSTEM_ACTOR",
    "approval_state",
    "connect",
    "missing_sources",
    "model_routes",
    "owner_matches",
    "route_bound",
    "record_approval",
    "required_owner",
    "run_sync",
]

_log = logging.getLogger(__name__)

SYSTEM_ACTOR = "system:platform-catalogue"
OFFERED = "offered"
MISSING = "missing"
Capacity = Literal["admin", "data_owner"]
_APPROVER_ROLES = (Role.PLATFORM_ADMIN, Role.DATA_OWNER)


def _tenant(ctx: AppContext) -> str:
    return ctx.settings.platform_services_tenant or ctx.settings.default_tenant


def _store(row: OfferedSource, service: OfferedService, now: datetime) -> None:
    row.provider = service.provider
    row.version = service.version
    row.kind = service.kind
    row.entry = service.raw
    row.content_hash = service.content_hash
    row.consumable = service.connectable
    row.state = OFFERED
    row.missing_since = None
    row.last_seen_at = now


def _read_catalogue(ctx: AppContext) -> PlatformCatalogue | None:
    """The valid catalog file, or ``None`` (absent, too large, unreadable or invalid)."""
    path = ctx.settings.platform_services_file
    if path is None or not path.is_file():
        return None
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("catalogue larger than 1 MiB")
        return load_catalogue(path.read_bytes())
    except (OSError, ValueError) as exc:
        _log.warning("platform services catalogue ignored: %s", exc)
        return None


RouteBound = Literal["none", "within", "bounded", "closed"]


def model_routes(ctx: AppContext) -> PlatformRoutes | None:
    """Class of each model route in the platform catalog; ``None`` stand-alone.

    The gateway decides with the same rule on every model call; here it only
    shows administrators what bounds an alias. A configured catalog that is
    absent or invalid closes every route, as in the gateway.
    """
    path = ctx.settings.platform_services_file
    if path is None:
        return None
    if not path.is_file():
        return PlatformRoutes.closed(RouteProblem.CATALOG_ABSENT)
    catalogue = _read_catalogue(ctx)
    if catalogue is None:
        return PlatformRoutes.closed(RouteProblem.CATALOG_INVALID)
    return catalogue.routes


def route_bound(
    routes: PlatformRoutes | None, backend: dict[str, Any]
) -> tuple[RouteBound, str | None]:
    """How the platform bounds one backend: state and the catalog class of its route.

    ``within``: the backend's class is not above the catalog class;
    ``bounded``: it is, and the catalog class counts; ``closed``: the catalog
    gives the route no usable class, or the backend's own class is not exactly
    a name of the scale, and the gateway refuses every call;
    ``none``: no platform catalog (stand-alone).
    """
    if routes is None:
        return "none", None
    ceiling = routes.ceiling(str(backend.get("model", "")))
    if ceiling.catalog_class is None:
        return "closed", None
    own = strict_data_class(backend.get("max_class"))
    if own is None:
        return "closed", None
    state: RouteBound = "bounded" if own > ceiling.catalog_class else "within"
    return state, ceiling.catalog_class.value


async def run_sync(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Job: mirror the catalog into ``offered_sources``; returns the number of changes."""
    catalogue = _read_catalogue(ctx)
    if catalogue is None:
        return 0
    tenant = _tenant(ctx)
    rows = {
        r.source_id: r
        for r in (
            await session.execute(select(OfferedSource).where(OfferedSource.tenant_id == tenant))
        ).scalars()
    }
    added: list[str] = []
    returned: list[str] = []
    changed: list[str] = []
    gone: list[str] = []
    for service in catalogue.services:
        row = rows.pop(service.id, None)
        if row is None:
            row = OfferedSource(
                tenant_id=tenant, source_id=service.id, first_seen_at=now, state=OFFERED
            )
            session.add(row)
            added.append(service.id)
        else:
            if row.state == MISSING:
                returned.append(service.id)
            if approval_hash(row.entry) != service.approval_hash:
                changed.append(service.id)
        _store(row, service, now)
    for row in rows.values():
        if row.state != MISSING:
            row.state = MISSING
            row.missing_since = now
            gone.append(row.source_id)
    await session.flush()
    touched = sorted({*added, *returned, *changed, *gone})
    if touched:
        await ctx.trail.append(
            session,
            tenant=tenant,
            event_type=TrailEventType.PLATFORM_SOURCES_CHANGED,
            actor_sub=SYSTEM_ACTOR,
            now=now,
            subject={"sources": touched},
            data={
                "missing": sorted(gone),
                "returned": sorted(returned),
                "added": sorted(added),
                "changed": sorted(changed),
            },
        )
    if changed:
        await notify_role(
            session,
            tenant,
            Role.CONNECTOR_ADMIN,
            "platform.source_changed",
            data={"sources": sorted(changed)},
        )
    if gone:
        await notify_role(
            session,
            tenant,
            Role.CONNECTOR_ADMIN,
            "platform.source_missing",
            data={"sources": sorted(gone)},
        )
    return len(touched)


async def missing_sources(session: AsyncSession, tenant: str) -> set[tuple[str, str]]:
    """``(provider, id)`` of every offered source that is currently missing."""
    rows = await session.execute(
        select(OfferedSource.provider, OfferedSource.source_id).where(
            OfferedSource.tenant_id == tenant, OfferedSource.state == MISSING
        )
    )
    return {(provider, source_id) for provider, source_id in rows}


def is_missing(origin: str | None, missing: set[tuple[str, str]]) -> bool:
    """Whether a connector's origin points to a missing source."""
    parsed = parse_origin(origin)
    return parsed is not None and (parsed[0], parsed[1]) in missing


async def connect(  # noqa: PLR0913 - request facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    source_id: str,
    *,
    name: str,
    data_owner: str | None,
    response: Response | None,
) -> Any:
    """Submit a connector proposal for an offered source (never active on its own)."""
    from papaia_studio_control_plane.api import catalog as catalog_api  # noqa: PLC0415 - cycle
    from papaia_studio_control_plane.api.schemas import ConnectorIn  # noqa: PLC0415

    actor.require_role(Role.CONNECTOR_ADMIN, Role.PLATFORM_ADMIN)
    row = (
        await session.execute(
            select(OfferedSource).where(
                OfferedSource.tenant_id == actor.tenant, OfferedSource.source_id == source_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("offered source")
    if row.state != OFFERED:
        raise conflict("source_missing", "The platform no longer offers this source.")
    service = service_from_entry(row.entry)
    if not service.connectable:
        raise unprocessable(
            "not_connectable", service.reason or "This source cannot be connected as a connector."
        )
    owner = data_owner
    if owner is None:
        raise unprocessable("data_owner_required", "Name who decides about this source's data.")
    issuer = ctx.settings.oidc_issuer
    if not issuer:
        raise conflict("issuer_not_configured", "PAPAIA_STUDIO_CP_OIDC_ISSUER is not set.")
    exists = (
        await session.execute(
            select(Connector.id).where(Connector.tenant_id == actor.tenant, Connector.name == name)
        )
    ).first()
    if exists is not None:
        raise conflict("name_taken", "A connector with this name exists already.")
    document = connector_proposal(
        service,
        name=name,
        token_endpoint=issuer.rstrip("/") + "/protocol/openid-connect/token",
        client_id=ctx.settings.platform_services_client_id,
        client_secret_ref=ctx.settings.platform_services_secret_ref,
        data_owner=owner,
    )
    try:
        body = ConnectorIn.model_validate(document)
    except ValidationError as exc:
        # The catalog accepts more than a connector takes (for example a longer
        # address). That is the entry's fault, not a server error; only the names
        # of the fields go out, never their content.
        fields = sorted({str(error["loc"][0]) for error in exc.errors() if error["loc"]})
        _log.warning("platform source %s does not fit a connector: %s", source_id, fields)
        raise unprocessable(
            "not_connectable",
            "This entry does not fit a connector: " + (", ".join(fields) or "document") + ".",
        ) from None
    return await catalog_api.apply_connector(name, body, ctx, session, actor, response=response)


# -- two approvals -----------------------------------------------------------------------


async def required_owner(session: AsyncSession, tenant: str, change: ConfigChange) -> str | None:
    """Data owner whose approval a connector change needs (in force first, else proposed)."""
    if change.collection != "connectors":
        return None
    current = (
        await session.execute(
            select(Connector.data_owner, Connector.state).where(
                Connector.tenant_id == tenant, Connector.name == change.name
            )
        )
    ).first()
    if current is not None and current.state == "active" and current.data_owner:
        return str(current.data_owner)
    proposed = (change.spec or {}).get("data_owner")
    return str(proposed) if isinstance(proposed, str) and proposed else None


def owner_matches(owner: str, actor: Actor) -> bool:
    """Whether ``actor`` is the data owner ``person:<sub>`` / member of ``group:<name>``."""
    kind, _, name = owner.partition(":")
    if kind == "person":
        return name == actor.sub
    if kind == "group":
        return name in actor.principal.groups
    return False


def approval_state(change: ConfigChange) -> list[Capacity]:
    """What a change that needs two approvals still waits for."""
    given = {str(a.get("as")) for a in change.approvals or []}
    return [c for c in ("admin", "data_owner") if c not in given]


async def record_approval(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    change_id: uuid.UUID,
    owner: str,
    *,
    self_approval_allowed: bool = False,
) -> tuple[ConfigChange, bool]:
    """Record one of the two approvals; ``True`` when the change is now complete.

    The caller applies a complete change (``decide_change``). Refuses the
    proposer, a second approval by the same person and people who are
    neither catalog approver nor data owner.

    ``self_approval_allowed`` (platform four-eyes setting off, E-18): one
    person may give every approval she qualifies for in one call, the
    proposer included; her approvals are flagged ``selbstfreigabe: true``.
    """
    from papaia_studio_control_plane.services import configdocs  # noqa: PLC0415 - cycle

    change = (
        await session.execute(
            select(ConfigChange)
            .where(ConfigChange.tenant_id == actor.tenant, ConfigChange.id == change_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if change is None:
        raise not_found("configuration change")
    if change.status != "pending":
        raise conflict("not_pending", "The change is no longer pending.")
    key = actor.principal.identity_key
    proposer = await configdocs.identity_key(session, actor.tenant, change.proposed_by)
    own = change.proposed_by == actor.sub or proposer == key
    if own and not self_approval_allowed:
        raise forbidden("four_eyes_required", "A second person must decide this change.")
    if any(a.get("key") == key for a in change.approvals or []):
        raise conflict("already_approved", "You approved this change already.")
    waiting = approval_state(change)
    capacities: list[Capacity] = []
    if "data_owner" in waiting and owner_matches(owner, actor):
        capacities.append("data_owner")
    if "admin" in waiting and actor.has_role(*_APPROVER_ROLES):
        capacities.append("admin")
    if not capacities:
        raise forbidden(
            "data_owner_approval_required",
            "This change waits for "
            + (" and ".join(waiting) if waiting else "nobody")
            + "; you cannot give that approval.",
        )
    if not self_approval_allowed:
        # With four eyes, one person gives one approval (data owner first).
        capacities = capacities[:1]
    flag = {SELF_APPROVAL_FLAG: True} if own else {}
    now = ctx.clock()
    for capacity in capacities:
        change.approvals = [
            *(change.approvals or []),
            {"as": capacity, "key": key, "at": now.isoformat()},
        ]
        await ctx.trail.append(
            session,
            tenant=actor.tenant,
            event_type=TrailEventType.CONFIG_APPROVAL_RECORDED,
            actor_sub=actor.sub,
            now=now,
            subject={
                "collection": change.collection,
                "name": change.name,
                "change_id": str(change.id),
            },
            data={"as": capacity, **flag},
        )
    await session.flush()
    return change, not approval_state(change)
