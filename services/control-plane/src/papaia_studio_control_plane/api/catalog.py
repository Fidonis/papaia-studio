"""``/api/v1``: connectors, pinned tools and drift, data sources, views, LLM aliases.

Writes need ``connector_admin`` (or ``platform_admin``). Builders need the
catalog to declare permissions, so every authenticated principal may list
it, but only catalog readers (connector, platform and inventory
administrators, compliance readers) see internals: connector URLs,
audiences and token-exchange configuration, view definitions (SQL text,
source names), LLM backend URLs and key references, drift reports and
pending changes. Everyone else gets names, classes and descriptions of the
entries whose ``required_groups`` they satisfy (QUA-06: never reveal
resources the user cannot use). Upserts are keyed by name (``PUT``) so
config-as-code (``papaia-studio admin apply``) is idempotent.

**Four eyes for protection-relevant changes (ADR-0030).** A change to an
*existing* connector, data source, view or model alias takes effect for every
approved app at once: a new connector URL or LLM backend receives the next
prompt or the next user token. Such a change is therefore stored as a
pending configuration change (``config_changes``) and answered with HTTP 202;
what is in force stays in force until a second person approves it under
``POST /config-changes/{id}:approve``. Only fields that cannot redirect or
widen a data flow apply directly (``_DIRECT`` below).

**Four eyes for creation (B-4EYES, ADR-0035).** Creating a connector, data
source or model alias also waits for a second person: a new entry contacts a
new address and may use a stored secret, so one administrator alone could
otherwise send the gateway's client secret or a person's token to a host they
control. The request stores a disabled placeholder (``state =
pending_creation``) and a pending change and answers 202; the placeholder is
left out of the policy bundle and of catalog listings for non-readers until
approved, and is deleted on rejection. Documents from the operator's read-only seed
directory create missing entries without a second person (``seed=True``),
because the host operator controls that directory as they control secrets.

**Four eyes for new views and new tool pins (RT-04, third review round).** A
view or tool adds no address, but it *declares* the class, the aggregation
and the groups of data from a source that is already approved. Release 0.2
created both directly, on the premise that no approved app can use a new
entry before a review. Tier G has no reviewer, so one administrator could
label HR salaries ``public`` and an author could publish an app reading them
without anybody looking. A new view therefore only proposes (202 with
``pending_change_id``, nothing stored until approval), and a new tool pin
starts at the strictest protection (the highest class, ``read`` access) with
the requested protection waiting for a data owner under ``:approve-change``.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Response, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.api.schemas import (
    SOURCE_OPTION_KEYS,
    ConnectorIn,
    ConnectorOut,
    DataSourceIn,
    DataSourceOut,
    DriftReport,
    Input,
    LlmModelIn,
    LlmModelOut,
    ToolChangeOut,
    ToolOut,
    ToolPins,
    ToolProtection,
    ViewIn,
    ViewOut,
)
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.errors import conflict, forbidden, not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    Connector,
    ConnectorTool,
    DataSource,
    DataView,
    LlmModel,
)
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import configdocs, four_eyes
from papaia_studio_control_plane.services.catalog import legacy_passthrough_allowed, schema_hash
from papaia_studio_control_plane.services.catalog_rules import (
    check_file_path,
    check_mssql_dsn,
    check_secret_refs,
    check_token_endpoint,
)
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_control_plane.services.platform_sources import model_routes, route_bound
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.reporting import display_names
from papaia_studio_control_plane.services.sql_guard import SqlGuardError
from papaia_studio_control_plane.services.sql_guard import check as guard_sql
from papaia_studio_core.catalog import passthrough_target_refused
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.four_eyes import SELF_APPROVAL_FLAG
from papaia_studio_core.platform_services import platform_auth_problem
from papaia_studio_core.security_profile import insecure_url

#: Actor recorded for entries created from the operator's seed directory.
SEED_ACTOR = "system:seed"
PENDING = "pending_creation"
ACTIVE = "active"

router = APIRouter(tags=["catalog"])


_ACCESS_RANK = {"read": 0, "write": 1, "delete": 2}


def _protection(row: ConnectorTool) -> dict[str, object]:
    return {
        "access": row.access,
        "data_class": row.data_class,
        "required_groups": sorted(str(g) for g in row.required_groups),
    }


def _apply_protection(row: ConnectorTool, values: dict[str, Any]) -> None:
    row.access = str(values["access"])
    row.data_class = str(values["data_class"])
    row.required_groups = list(values["required_groups"])
    row.pending_change = None
    row.pending_by = None
    row.pending_at = None


def _strictest(proposed: dict[str, Any]) -> dict[str, Any]:
    """Protection of a newly pinned tool before a data owner confirms its class (RT-04)."""
    return {
        "access": "read",
        "data_class": DataClass.highest().value,
        "required_groups": list(proposed["required_groups"]),
    }


def _weakens(row: ConnectorTool, proposed: dict[str, Any]) -> bool:
    """Lower class, fewer required groups or broader access than in force now."""
    lower_class = parse_data_class(str(proposed["data_class"])) < parse_data_class(row.data_class)
    dropped_groups = not {str(g) for g in row.required_groups} <= set(proposed["required_groups"])
    broader = _ACCESS_RANK.get(str(proposed["access"]), 2) > _ACCESS_RANK.get(row.access, 2)
    return lower_class or dropped_groups or broader


def _catalog_reader(actor: Actor) -> bool:
    return actor.has_role(
        Role.CONNECTOR_ADMIN, Role.PLATFORM_ADMIN, Role.INVENTORY_ADMIN, *COMPLIANCE_READERS
    )


def _usable(actor: Actor, required_groups: list[Any]) -> bool:
    return {str(g) for g in required_groups} <= set(actor.principal.groups)


def _admin(actor: Actor) -> None:
    actor.require_role(Role.CONNECTOR_ADMIN, Role.PLATFORM_ADMIN)


async def _connector(session: AsyncSession, tenant: str, name: str) -> Connector:
    row = (
        await session.execute(
            select(Connector).where(Connector.tenant_id == tenant, Connector.name == name)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("connector")
    return row


async def _trail(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    event: TrailEventType,
    subject: dict[str, object],
    data: dict[str, object] | None = None,
) -> None:
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=event,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject=subject,
        data=data,
    )


# -- current specs and four eyes (ADR-0030) ----------------------------------------------------


async def current_connector(session: AsyncSession, tenant: str, name: str) -> dict[str, Any] | None:
    """The connector in force as a ``ConnectorIn`` document (``None`` when absent)."""
    row = (
        await session.execute(
            select(Connector).where(Connector.tenant_id == tenant, Connector.name == name)
        )
    ).scalar_one_or_none()
    if row is None or row.state == PENDING:
        return None
    return {
        "name": row.name,
        "url": row.url,
        "transport": row.transport,
        "auth_mode": row.auth_mode,
        "audience": row.audience,
        "location": row.location,
        "processor_agreement": row.processor_agreement,
        "enabled": row.enabled,
        "knowledge_source": row.knowledge_source,
        "origin": row.origin,
        "data_owner": row.data_owner,
        **{k: v for k, v in (row.config or {}).items() if k in _CONNECTOR_CONFIG_KEYS},
    }


async def current_source(session: AsyncSession, tenant: str, name: str) -> dict[str, Any] | None:
    """The data source in force as a ``DataSourceIn`` document."""
    row = (
        await session.execute(
            select(DataSource).where(DataSource.tenant_id == tenant, DataSource.name == name)
        )
    ).scalar_one_or_none()
    if row is None or row.state == PENDING:
        return None
    return {
        "name": row.name,
        "kind": row.kind,
        "dsn_ref": row.dsn_ref,
        "base_url": row.base_url,
        "credential_ref": row.credential_ref,
        "pool_max_size": row.pool_max_size,
        "statement_timeout_ms": row.statement_timeout_ms,
        "enabled": row.enabled,
        "identity": row.identity,
        **{k: v for k, v in (row.options or {}).items() if k in SOURCE_OPTION_KEYS},
    }


async def current_view(session: AsyncSession, tenant: str, name: str) -> dict[str, Any] | None:
    """The view in force as a ``ViewIn`` document."""
    row = (
        await session.execute(
            select(DataView).where(DataView.tenant_id == tenant, DataView.name == name)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "name": row.name,
        **dict(row.definition or {}),
        "params": dict(row.params or {}),
        "data_class": row.data_class,
        "owner": row.owner_sub,
        "purpose": row.purpose,
        "aggregating": row.aggregating,
        "k_min": row.k_min,
        "required_groups": list(row.required_groups),
        "enabled": row.enabled,
    }


async def current_model(session: AsyncSession, tenant: str, name: str) -> dict[str, Any] | None:
    """The model alias in force as an ``LlmModelIn`` document."""
    row = (
        await session.execute(
            select(LlmModel).where(LlmModel.tenant_id == tenant, LlmModel.alias == name)
        )
    ).scalar_one_or_none()
    if row is None or row.state == PENDING:
        return None
    return {
        "alias": row.alias,
        "backends": list(row.backends),
        "required_groups": list(row.required_groups),
        "enabled": row.enabled,
    }


#: Fields that apply without a second person: they cannot redirect a data flow,
#: widen who receives data or lower a class. Everything else (URLs, audiences,
#: auth modes, token exchange, locations, backends, queries, classes, groups,
#: aggregation, parameters) waits for approval.
_DIRECT: dict[str, frozenset[str]] = {
    "connectors": frozenset(
        {"enabled", "timeout_seconds", "processor_agreement", "knowledge_source"}
    ),
    "data-sources": frozenset({"enabled", "pool_max_size", "statement_timeout_ms"}),
    "views": frozenset({"enabled", "purpose", "owner"}),
    "llm-models": frozenset({"enabled"}),
}

#: Roles that may approve a pending catalog change (besides being another person).
CATALOG_APPROVERS = (Role.PLATFORM_ADMIN, Role.DATA_OWNER)

#: Connector settings kept in ``connectors.config`` (secret *references* only).
_CONNECTOR_CONFIG_KEYS = frozenset(
    {
        "token_exchange",
        "timeout_seconds",
        "context_assertion",
        "document_classification",
        "write_actions",
    }
)

#: ``collection -> (model, key column)`` of entries with an endpoint (B-4EYES).
_ENDPOINT_TABLES: dict[str, tuple[type[Connector | DataSource | LlmModel], Any]] = {
    "connectors": (Connector, Connector.name),
    "data-sources": (DataSource, DataSource.name),
    "llm-models": (LlmModel, LlmModel.alias),
}


def canonical_spec(model: type[Input], spec: dict[str, Any]) -> dict[str, Any]:
    """A stored entry as its input model would write it."""
    try:
        return model.model_validate(spec).model_dump(mode="json", exclude_none=True)
    except ValidationError:
        # Stored before a validation rule existed: compare raw, which counts
        # as a change and therefore needs a second person.
        return {k: v for k, v in spec.items() if v is not None}


async def _propose_if_protected(  # noqa: PLR0913 - change facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    collection: str,
    name: str,
    current: dict[str, Any] | None,
    body: Input,
) -> uuid.UUID | None:
    """Queue ``body`` for a second person when it changes a protection-relevant field."""
    if current is None:
        return None
    model = type(body)
    old = canonical_spec(model, current)
    new = body.model_dump(mode="json", exclude_none=True)
    keys = (set(old) | set(new)) - _DIRECT[collection]
    if all(old.get(k) == new.get(k) for k in keys):
        return None
    diff = configdocs.unified_diff(collection, name, old, new)
    change = await configdocs.propose_change(ctx, session, actor, collection, name, new, diff)
    for role in CATALOG_APPROVERS:
        await notify_role(
            session,
            actor.tenant,
            role,
            "config.change_proposed",
            data={"collection": collection, "name": name, "change_id": str(change.id)},
        )
    return change.id


async def _propose_creation(  # noqa: PLR0913 - change facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    collection: str,
    name: str,
    body: Input,
) -> uuid.UUID:
    """Queue the creation of an entry with an endpoint for a second person (ADR-0035)."""
    new = body.model_dump(mode="json", exclude_none=True)
    diff = configdocs.unified_diff(collection, name, None, new)
    change = await configdocs.propose_change(ctx, session, actor, collection, name, new, diff)
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.CATALOG_CREATION_PROPOSED,
        {"collection": collection, "name": name, "change_id": str(change.id)},
    )
    for role in CATALOG_APPROVERS:
        await notify_role(
            session,
            actor.tenant,
            role,
            "config.creation_proposed",
            data={"collection": collection, "name": name, "change_id": str(change.id)},
        )
    return change.id


async def discard_pending_creation(
    ctx: AppContext, session: AsyncSession, actor: Actor, collection: str, name: str
) -> bool:
    """Delete the placeholder of a rejected creation; ``True`` when one was removed."""
    table = _ENDPOINT_TABLES.get(collection)
    if table is None:
        return False
    model, key = table
    row = (
        await session.execute(
            select(model).where(
                model.tenant_id == actor.tenant, key == name, model.state == PENDING
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.CATALOG_CREATION_REJECTED,
        {"collection": collection, "name": name},
    )
    return True


async def _creation_applied(
    ctx: AppContext, session: AsyncSession, actor: Actor, collection: str, name: str, *, seed: bool
) -> None:
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.CATALOG_SEED_APPLIED if seed else TrailEventType.CATALOG_CREATION_APPROVED,
        {"collection": collection, "name": name},
    )


def _pending(response: Response | None) -> None:
    if response is not None:
        response.status_code = status.HTTP_202_ACCEPTED


#: ``apply_*`` functions per typed collection, used when a pending change is approved.
Applier = Callable[..., Awaitable[Any]]


#: Audiences no connector may use: they belong to platform components.
_RESERVED_AUDIENCES = frozenset({"control-plane", "gateway", "papaia-studio", "builder"})


async def _check_audience(
    ctx: AppContext, session: AsyncSession, tenant: str, name: str, audience: str
) -> None:
    """Refuse audiences that would let a connector operator replay user tokens.

    Downstream tokens and principal assertions share issuer and signing keys.
    A connector whose audience equals the control plane's would receive
    tokens the control plane accepts as ``X-Papaia-Studio-Principal``; a connector
    sharing another connector's audience could replay tokens there.
    """
    settings = ctx.settings
    folded = audience.strip().casefold()
    reserved = {a.casefold() for a in _RESERVED_AUDIENCES} | {
        settings.principal_audience.casefold(),
        settings.principal_issuer.rstrip("/").casefold(),
    }
    if folded in reserved or folded.rstrip("/") in reserved or audience != audience.strip():
        raise unprocessable(
            "audience_reserved", "This token audience is reserved for the platform."
        )
    clash = (
        await session.execute(
            select(Connector.name).where(
                Connector.tenant_id == tenant,
                Connector.name != name,
                Connector.audience == audience,
            )
        )
    ).first()
    if clash is not None:
        raise unprocessable(
            "audience_in_use", "Another connector already uses this token audience."
        )


@router.get("/connectors", response_model=list[ConnectorOut])
async def list_connectors(session: SessionDep, actor: ActorDep) -> list[ConnectorOut]:
    """Registered connectors."""
    rows = (
        await session.execute(
            select(Connector).where(Connector.tenant_id == actor.tenant).order_by(Connector.name)
        )
    ).scalars()
    items = [ConnectorOut.model_validate(r) for r in rows]
    if _catalog_reader(actor):
        return items
    return [
        c.model_copy(update={"url": "", "audience": "", "config": {}})
        for c in items
        if c.state == ACTIVE
    ]


@router.put("/connectors/{name}", response_model=ConnectorOut)
async def put_connector(  # noqa: PLR0913 - path, body, response and dependencies
    name: str,
    body: ConnectorIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ConnectorOut:
    """Create or update a connector (protection-relevant changes wait for four eyes)."""
    return await apply_connector(name, body, ctx, session, actor, response=response)


async def apply_connector(  # noqa: PLR0913 - path, body and dependencies plus flags
    name: str,
    body: ConnectorIn,
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    response: Response | None = None,
    approved: bool = False,
    seed: bool = False,
) -> ConnectorOut:
    """Validate and write a connector.

    ``approved`` applies a change or creation a second person accepted;
    ``seed`` creates a missing entry from the operator's seed directory.
    """
    if not (approved or seed):
        _admin(actor)
    if body.name != name:
        raise unprocessable("name_mismatch", "The body name must match the path.")
    row = (
        await session.execute(
            select(Connector).where(Connector.tenant_id == actor.tenant, Connector.name == name)
        )
    ).scalar_one_or_none()
    if body.auth_mode == "legacy_passthrough" and passthrough_target_refused(str(body.url)):
        raise unprocessable(
            "connector.passthrough_to_flow_refused",
            "legacy_passthrough is refused for the workflow module's MCP paths; "
            "use token_exchange to its audience (ADR-0066).",
        )
    if body.auth_mode == "legacy_passthrough" and row is not None:
        classes = (
            await session.execute(
                select(ConnectorTool.data_class).where(ConnectorTool.connector_id == row.id)
            )
        ).scalars()
        if not all(legacy_passthrough_allowed(DataClass(c)) for c in classes):
            raise unprocessable(
                "legacy_passthrough_forbidden",
                "legacy_passthrough is forbidden for tools of class personal or higher.",
            )
    _refuse_under_kritis(
        ctx,
        [
            ("auth_mode", "legacy_passthrough forwards the person's IdP token unchanged")
            if body.auth_mode == "legacy_passthrough"
            else None,
            ("context_assertion", "off: the MCP server cannot check the app context")
            if body.context_assertion == "off"
            else None,
            ("url", "not https: tool calls in plain text") if insecure_url(str(body.url)) else None,
        ],
    )
    await _check_audience(ctx, session, actor.tenant, name, body.audience)
    if (
        platform_auth_problem(
            body.origin or (row.origin if row is not None else None),
            body.auth_mode,
            body.token_exchange.kind if body.token_exchange is not None else None,
        )
        is not None
    ):
        raise unprocessable(
            "platform_connection_needs_exchange",
            "A connection from the platform catalog reads only with the person's token "
            "exchanged in the core realm (auth_mode token_exchange, kind rfc8693).",
        )
    if body.auth_mode == "token_exchange" and body.token_exchange is None:
        raise unprocessable(
            "token_exchange_required", "auth_mode token_exchange needs a token_exchange block."
        )
    exchange = body.token_exchange
    endpoint = exchange.token_endpoint if exchange is not None else None
    check_token_endpoint(ctx.settings, endpoint)
    check_secret_refs(
        ctx.settings,
        [exchange.client_secret_ref if exchange is not None else None],
        token_endpoint=endpoint,
    )
    creating = row is None or row.state == PENDING
    if creating and not (approved or seed):
        created = await _propose_creation(ctx, session, actor, "connectors", name, body)
        row = await _write_connector(ctx, session, actor, row, body, state=PENDING)
        _pending(response)
        return ConnectorOut.model_validate(row).model_copy(update={"pending_change_id": created})
    if row is not None and not creating and not approved:
        current = await current_connector(session, actor.tenant, name)
        change = await _propose_if_protected(ctx, session, actor, "connectors", name, current, body)
        if change is not None:
            _pending(response)
            return ConnectorOut.model_validate(row).model_copy(update={"pending_change_id": change})
    row = await _write_connector(ctx, session, actor, row, body, state=ACTIVE)
    if creating:
        await _creation_applied(ctx, session, actor, "connectors", name, seed=seed)
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.CONNECTOR_CHANGED,
        {"connector": name},
        {"auth_mode": body.auth_mode, "enabled": body.enabled},
    )
    return ConnectorOut.model_validate(row)


async def _write_connector(  # noqa: PLR0913 - row facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    row: Connector | None,
    body: ConnectorIn,
    *,
    state: str,
) -> Connector:
    """Write ``body`` into ``row`` (or a new row); a placeholder stays disabled."""
    values = body.model_dump(exclude=set(_CONNECTOR_CONFIG_KEYS))
    config = {
        key: value
        for key, value in {
            "token_exchange": body.token_exchange.model_dump(exclude_none=True)
            if body.token_exchange
            else None,
            "timeout_seconds": body.timeout_seconds,
            "context_assertion": body.context_assertion,
            "document_classification": body.document_classification.model_dump(
                mode="json", by_alias=True
            )
            if body.document_classification
            else None,
            "write_actions": {
                name: action.model_dump(mode="json", exclude_defaults=True)
                for name, action in sorted(body.write_actions.items())
            }
            if body.write_actions
            else None,
        }.items()
        if value is not None
    }
    if state == PENDING:
        values["enabled"] = False
    if row is None:
        row = Connector(
            tenant_id=actor.tenant, created_by=actor.sub, config=config, state=state, **values
        )
        session.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
        row.config = config
        row.state = state
        row.updated_at = ctx.clock()
    await session.flush()
    return row


async def _active_connector(session: AsyncSession, tenant: str, name: str) -> Connector:
    """A connector whose creation was approved (``409 pending_creation`` otherwise)."""
    connector = await _connector(session, tenant, name)
    if connector.state == PENDING:
        raise conflict(
            "pending_creation", "This entry waits for a second person to approve its creation."
        )
    return connector


@router.get("/connectors/{name}/tools", response_model=list[ToolOut])
async def list_tools(name: str, session: SessionDep, actor: ActorDep) -> list[ToolOut]:
    """Pinned tools with their schema hashes and drift state."""
    connector = await _connector(session, actor.tenant, name)
    if connector.state == PENDING and not _catalog_reader(actor):
        raise not_found("connector")
    rows = (
        await session.execute(
            select(ConnectorTool)
            .where(
                ConnectorTool.tenant_id == actor.tenant, ConnectorTool.connector_id == connector.id
            )
            .order_by(ConnectorTool.name)
        )
    ).scalars()
    if _catalog_reader(actor):
        return [ToolOut.model_validate(r) for r in rows]
    return [
        ToolOut.model_validate(r).model_copy(update={"pending_change": None})
        for r in rows
        if _usable(actor, r.required_groups)
    ]


@router.put("/connectors/{name}/tools", response_model=list[ToolOut])
async def pin_tools(
    name: str, body: ToolPins, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[ToolOut]:
    """Pin or re-pin tools (clears drift for the pinned schema)."""
    _admin(actor)
    connector = await _active_connector(session, actor.tenant, name)
    now = ctx.clock()
    result: list[ConnectorTool] = []
    for pin in body.tools:
        if connector.auth_mode == "legacy_passthrough" and not legacy_passthrough_allowed(
            pin.data_class
        ):
            raise unprocessable(
                "legacy_passthrough_forbidden",
                "legacy_passthrough is forbidden for tools of class personal or higher.",
            )
        digest = schema_hash(
            pin.name,
            pin.input_schema,
            description=pin.description,
            output_schema=pin.output_schema,
        )
        row = (
            await session.execute(
                select(ConnectorTool).where(
                    ConnectorTool.tenant_id == actor.tenant,
                    ConnectorTool.connector_id == connector.id,
                    ConnectorTool.name == pin.name,
                )
            )
        ).scalar_one_or_none()
        proposed = {
            "access": pin.access,
            "data_class": pin.data_class.value,
            "required_groups": sorted(pin.required_groups),
        }
        if row is None:
            row = ConnectorTool(tenant_id=actor.tenant, connector_id=connector.id, name=pin.name)
            session.add(row)
            # RT-04: a new tool starts at the strictest protection; what the
            # administrator asked for waits for a data owner when it is weaker.
            _apply_protection(row, _strictest(proposed))
        # The definition first: the trail write below flushes the row.
        row.input_schema = pin.input_schema
        row.description = pin.description
        row.output_schema = pin.output_schema
        row.schema_hash = digest
        row.pinned_by = actor.sub
        row.pinned_at = now
        row.drift = row.observed_schema_hash is not None and row.observed_schema_hash != digest
        row.missing = False
        if _weakens(row, proposed):
            # Effective immediately for every approved release, so it needs a
            # data owner as second person; the current values stay in force.
            row.pending_change = proposed
            row.pending_by = actor.sub
            row.pending_at = now
            await _trail(
                ctx,
                session,
                actor,
                TrailEventType.TOOL_CHANGE_PROPOSED,
                {"connector": name, "tool": pin.name},
                {"from": _protection(row), "to": proposed},
            )
        else:
            _apply_protection(row, proposed)
        result.append(row)
        await _trail(
            ctx,
            session,
            actor,
            TrailEventType.TOOL_PINNED,
            {"connector": name, "tool": pin.name},
            {"schema_hash": digest, "data_class": pin.data_class.value, "access": pin.access},
        )
    await session.flush()
    return [ToolOut.model_validate(r) for r in result]


@router.get("/tool-changes", response_model=list[ToolChangeOut])
async def list_tool_changes(session: SessionDep, actor: ActorDep) -> list[ToolChangeOut]:
    """Pending tool changes for data owners (who decide) and catalog readers (F2)."""
    if not _catalog_reader(actor):
        actor.require_role(Role.DATA_OWNER)
    rows = (
        await session.execute(
            select(ConnectorTool, Connector.name)
            .join(Connector, Connector.id == ConnectorTool.connector_id)
            .where(
                ConnectorTool.tenant_id == actor.tenant,
                # Set together with the change; a cleared JSON column holds JSON null.
                ConnectorTool.pending_by.is_not(None),
            )
            .order_by(ConnectorTool.pending_at, Connector.name, ConnectorTool.name)
        )
    ).all()
    # Display names only: a person without one is not shown by subject id.
    names = {
        sub: name
        for sub, name in (
            await display_names(session, actor.tenant, [t.pending_by or "" for t, _ in rows])
        ).items()
        if name != sub
    }
    out: list[ToolChangeOut] = []
    for tool, connector in rows:
        change = dict(tool.pending_change or {})
        proposed = {**_protection(tool), **{k: change[k] for k in _protection(tool) if k in change}}
        out.append(
            ToolChangeOut(
                connector=connector,
                tool=tool.name,
                current=ToolProtection.model_validate(_protection(tool)),
                proposed=ToolProtection.model_validate(
                    {
                        **proposed,
                        "required_groups": sorted(str(g) for g in proposed["required_groups"]),
                    }
                ),
                proposed_by_name=names.get(tool.pending_by or ""),
                proposed_at=tool.pending_at,
                mine=tool.pending_by == actor.sub,
            )
        )
    return out


@router.post("/connectors/{name}/tools/{tool}:approve-change", response_model=ToolOut)
async def approve_tool_change(
    name: str, tool: str, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ToolOut:
    """A data owner (not the proposer) applies a pending weakening of a tool's protection.

    Part of a connection's approval, so it follows the platform four-eyes
    setting (E-18): while it is off, a data owner may approve her own
    proposal, flagged ``selbstfreigabe: true`` in the trail.
    """
    actor.require_role(Role.DATA_OWNER)
    connector = await _connector(session, actor.tenant, name)
    row = (
        await session.execute(
            select(ConnectorTool)
            .where(
                ConnectorTool.tenant_id == actor.tenant,
                ConnectorTool.connector_id == connector.id,
                ConnectorTool.name == tool,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("tool")
    if row.pending_change is None:
        raise conflict("no_pending_change", "No change of this tool waits for approval.")
    # Compare persons, not only accounts: one person with an administrator and
    # a data-owner account must not approve their own proposal (RT-12).
    proposer = await configdocs.identity_key(session, actor.tenant, row.pending_by or "")
    own = row.pending_by == actor.sub or proposer == actor.principal.identity_key
    if own and four_eyes.current(ctx.settings).required:
        raise forbidden("four_eyes_required", "A second person must approve this change.")
    flag = {SELF_APPROVAL_FLAG: True} if own else {}
    previous = _protection(row)
    change = dict(row.pending_change)
    _apply_protection(row, change)
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.TOOL_CHANGE_APPROVED,
        {"connector": name, "tool": tool},
        {"from": previous, "to": change, **flag},
    )
    await session.flush()
    return ToolOut.model_validate(row)


@router.get("/connectors/{name}/drift", response_model=DriftReport)
async def drift_report(name: str, session: SessionDep, actor: ActorDep) -> DriftReport:
    """Tools whose observed schema differs from the pinned one (catalog readers only)."""
    if not _catalog_reader(actor):
        raise forbidden()
    connector = await _connector(session, actor.tenant, name)
    rows = (
        (
            await session.execute(
                select(ConnectorTool).where(
                    ConnectorTool.tenant_id == actor.tenant,
                    ConnectorTool.connector_id == connector.id,
                )
            )
        )
        .scalars()
        .all()
    )
    observed = [r.observed_at for r in rows if r.observed_at is not None]
    return DriftReport(
        connector=name,
        drifted=sorted(r.name for r in rows if r.drift and not r.missing),
        missing=sorted(r.name for r in rows if r.missing),
        checked_at=max(observed) if observed else None,
    )


@router.get("/data-sources", response_model=list[DataSourceOut])
async def list_sources(session: SessionDep, actor: ActorDep) -> list[DataSourceOut]:
    """Registered data sources (references only, readable by administrators)."""
    _admin(actor)
    rows = (
        await session.execute(
            select(DataSource).where(DataSource.tenant_id == actor.tenant).order_by(DataSource.name)
        )
    ).scalars()
    return [DataSourceOut.model_validate(r) for r in rows]


@router.put("/data-sources/{name}", response_model=DataSourceOut)
async def put_source(  # noqa: PLR0913 - path, body, response and dependencies
    name: str,
    body: DataSourceIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> DataSourceOut:
    """Create or update a data source (protection-relevant changes wait for four eyes)."""
    return await apply_source(name, body, ctx, session, actor, response=response)


def _refuse_under_kritis(ctx: AppContext, problems: list[tuple[str, str] | None]) -> None:
    """Under the security profile ``kritis`` refuse weakening catalog entries (ADR-0068)."""
    if not ctx.settings.security_profile.strict:
        return
    found = [p for p in problems if p is not None]
    if found:
        raise unprocessable(
            "security_profile_kritis",
            "The security profile kritis refuses: "
            + "; ".join(f"{field}: {why}" for field, why in found),
            fields=[field for field, _ in found],
        )


def _validate_source(ctx: AppContext, body: DataSourceIn) -> None:  # noqa: C901, PLR0912 - one rule per kind
    """Kind-specific rules (ADR-0039); refused here so the gateway never sees a broken source."""
    kind = body.kind
    _refuse_under_kritis(
        ctx,
        [
            ("base_url", "not https: data in plain text")
            if body.base_url is not None and insecure_url(str(body.base_url))
            else None
        ],
    )
    if kind == "postgres" and not body.dsn_ref:
        raise unprocessable("dsn_ref_required", "PostgreSQL sources need dsn_ref.")
    if kind == "mssql":
        if not body.dsn:
            raise unprocessable("data_source_dsn_invalid", "MS SQL sources need dsn.")
        check_mssql_dsn(body.dsn)
        if not body.credential_ref:
            raise unprocessable(
                "credential_ref_required", "MS SQL sources need credential_ref for the password."
            )
    elif body.dsn is not None:
        raise unprocessable("data_source_dsn_invalid", "dsn is only used by MS SQL sources.")
    if kind == "rest" and not body.base_url:
        raise unprocessable("base_url_required", "REST sources need base_url.")
    if body.dialect is not None and kind != "rest":
        raise unprocessable("dialect_not_supported", "dialect applies to REST sources only.")
    if kind == "file":
        if not body.path:
            raise unprocessable("file_path_invalid", "File sources need path.")
        check_file_path(body.path)
    elif body.path is not None or body.format is not None:
        raise unprocessable("file_path_invalid", "path and format apply to file sources only.")
    if kind == "powerbi":
        if not body.dataset_id:
            raise unprocessable("dataset_id_required", "Power BI sources need dataset_id.")
        if body.identity != "user_token":
            raise unprocessable(
                "identity_not_supported", "Power BI sources always use the person's token."
            )
    allowed_identities = {
        "postgres": {"service", "user_context"},
        "mssql": {"service"},
        "rest": {"service", "user_token"},
        "file": {"service"},
        "powerbi": {"user_token"},
    }[kind]
    if body.identity not in allowed_identities:
        raise unprocessable(
            "identity_not_supported", f"A {kind} source cannot use identity {body.identity}."
        )
    if (body.identity == "user_context") != (body.user_context is not None):
        if body.identity == "user_context":
            raise unprocessable(
                "user_context_required", "identity user_context needs user_context."
            )
        raise unprocessable("user_context_not_used", "user_context needs identity user_context.")
    if (body.identity == "user_token") != (body.token_exchange is not None):
        if body.identity == "user_token":
            raise unprocessable(
                "token_exchange_required", "identity user_token needs a token_exchange block."
            )
        raise unprocessable("token_exchange_not_used", "token_exchange needs identity user_token.")
    exchange = body.token_exchange
    endpoint = exchange.token_endpoint if exchange is not None else None
    check_token_endpoint(ctx.settings, endpoint)
    check_secret_refs(
        ctx.settings,
        [
            body.dsn_ref,
            body.credential_ref,
            exchange.client_secret_ref if exchange is not None else None,
        ],
        token_endpoint=endpoint,
    )


def _source_options(body: DataSourceIn) -> dict[str, Any]:
    dumped = body.model_dump(mode="json", exclude_none=True)
    return {k: dumped[k] for k in SOURCE_OPTION_KEYS if k in dumped}


async def apply_source(  # noqa: PLR0913 - path, body and dependencies plus flags
    name: str,
    body: DataSourceIn,
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    response: Response | None = None,
    approved: bool = False,
    seed: bool = False,
) -> DataSourceOut:
    """Validate and write a data source (creation and protected changes wait for four eyes)."""
    if not (approved or seed):
        _admin(actor)
    if body.name != name:
        raise unprocessable("name_mismatch", "The body name must match the path.")
    _validate_source(ctx, body)
    row = (
        await session.execute(
            select(DataSource).where(DataSource.tenant_id == actor.tenant, DataSource.name == name)
        )
    ).scalar_one_or_none()
    creating = row is None or row.state == PENDING
    if creating and not (approved or seed):
        created = await _propose_creation(ctx, session, actor, "data-sources", name, body)
        row = await _write_source(ctx, session, actor, row, body, state=PENDING)
        _pending(response)
        return DataSourceOut.model_validate(row).model_copy(update={"pending_change_id": created})
    if row is not None and not creating and not approved:
        current = await current_source(session, actor.tenant, name)
        change = await _propose_if_protected(
            ctx, session, actor, "data-sources", name, current, body
        )
        if change is not None:
            _pending(response)
            return DataSourceOut.model_validate(row).model_copy(
                update={"pending_change_id": change}
            )
    row = await _write_source(ctx, session, actor, row, body, state=ACTIVE)
    if creating:
        await _creation_applied(ctx, session, actor, "data-sources", name, seed=seed)
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.DATA_SOURCE_CHANGED,
        {"data_source": name},
        {"kind": body.kind, "enabled": body.enabled, "identity": body.identity},
    )
    return DataSourceOut.model_validate(row)


async def _write_source(  # noqa: PLR0913 - row facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    row: DataSource | None,
    body: DataSourceIn,
    *,
    state: str,
) -> DataSource:
    if row is None:
        row = DataSource(tenant_id=actor.tenant, name=body.name)
        session.add(row)
    for key in (
        "kind",
        "dsn_ref",
        "base_url",
        "credential_ref",
        "pool_max_size",
        "statement_timeout_ms",
        "identity",
    ):
        setattr(row, key, getattr(body, key))
    row.enabled = body.enabled and state == ACTIVE
    row.options = _source_options(body)
    row.state = state
    row.updated_at = ctx.clock()
    await session.flush()
    return row


async def _source_identities(session: AsyncSession, tenant: str) -> dict[str, str]:
    rows = await session.execute(
        select(DataSource.name, DataSource.identity).where(DataSource.tenant_id == tenant)
    )
    return {name: identity for name, identity in rows.all()}


def _view_out(row: DataView, identities: dict[str, str]) -> ViewOut:
    """A view with its derived identity mode (S5: "runs with platform rights" when ``service``)."""
    source = str((row.definition or {}).get("source") or "")
    return ViewOut.model_validate(row).model_copy(
        update={"identity_mode": identities.get(source, "service")}
    )


@router.get("/views", response_model=list[ViewOut])
async def list_views(session: SessionDep, actor: ActorDep) -> list[ViewOut]:
    """Registered data views."""
    rows = (
        await session.execute(
            select(DataView).where(DataView.tenant_id == actor.tenant).order_by(DataView.name)
        )
    ).scalars()
    identities = await _source_identities(session, actor.tenant)
    if _catalog_reader(actor):
        return [_view_out(r, identities) for r in rows]
    return [
        # Name, purpose and class are what an author chooses by; who owns the view is not
        # their business, and subject ids are never shown (ADR-0065).
        _view_out(r, identities).model_copy(update={"definition": {}, "owner_sub": ""})
        for r in rows
        if _usable(actor, r.required_groups)
    ]


@router.put("/views/{name}", response_model=ViewOut)
async def put_view(  # noqa: PLR0913 - path, body, response and dependencies
    name: str,
    body: ViewIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ViewOut:
    """Create or update a data view; employee data needs an aggregating view with k >= preset k."""
    return await apply_view(name, body, ctx, session, actor, response=response)


async def apply_view(  # noqa: PLR0913 - path, body and dependencies plus flags
    name: str,
    body: ViewIn,
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    response: Response | None = None,
    approved: bool = False,
    seed: bool = False,
) -> ViewOut:
    """Validate and write a data view (``seed``: from the operator's seed directory)."""
    if not (approved or seed):
        _admin(actor)
    if body.name != name:
        raise unprocessable("name_mismatch", "The body name must match the path.")
    preset = await active_preset(ctx, session, actor.tenant)
    if body.aggregating and (body.k_min or 0) < preset.k_min:
        raise unprocessable("k_too_small", f"Aggregating views need k_min >= {preset.k_min}.")
    # WC-03: ``preset.employee_data_views_only`` is fixed to true.
    if body.data_class is DataClass.EMPLOYEE and not body.aggregating:
        raise unprocessable(
            "aggregation_required", "Employee data is only available through aggregating views."
        )
    source = (
        await session.execute(
            select(DataSource).where(
                DataSource.tenant_id == actor.tenant, DataSource.name == body.source
            )
        )
    ).scalar_one_or_none()
    if source is None:
        raise unprocessable("source_unknown", "Register the data source first.")
    _check_view_definition(body, source)
    # S5: a view that runs with the platform's own login is capped by the preset.
    if source.identity == "service" and body.data_class > preset.service_view_max_class:
        raise unprocessable(
            "view_class_exceeds_service_max",
            "Views that run with platform rights may not carry this data class; "
            "use a source with the person's identity or lower the class.",
        )
    if body.aggregating and body.k_column not in body.columns:
        raise unprocessable(
            "k_column_missing", "Aggregating views must return their k column (spec 4)."
        )
    row = (
        await session.execute(
            select(DataView).where(DataView.tenant_id == actor.tenant, DataView.name == name)
        )
    ).scalar_one_or_none()
    identities = {source.name: source.identity}
    if row is None and not (approved or seed):
        # RT-04: a new view declares the class of data from an approved source;
        # nothing is stored until a second person approves it.
        created = await _propose_creation(ctx, session, actor, "views", name, body)
        _pending(response)
        return _proposed_view_out(body, identities, created, ctx.clock())
    creating = row is None
    if row is not None and not (approved or seed):
        current = await current_view(session, actor.tenant, name)
        change = await _propose_if_protected(ctx, session, actor, "views", name, current, body)
        if change is not None:
            _pending(response)
            return _view_out(row, identities).model_copy(update={"pending_change_id": change})
    if row is None:
        row = DataView(tenant_id=actor.tenant, name=name)
        session.add(row)
    row.definition = {
        key: value
        for key, value in {
            "source": body.source,
            "query": body.query or None,
            "columns": list(body.columns),
            "k_column": body.k_column,
            "max_rows": body.max_rows,
            "rows_path": body.rows_path,
            "file_view": body.file_view.model_dump(mode="json") if body.file_view else None,
            "stale_after_hours": body.stale_after_hours,
        }.items()
        if value is not None
    }
    row.params = {k: v.model_dump(exclude_none=True) for k, v in body.params.items()}
    row.data_class = body.data_class.value
    row.owner_sub = body.owner
    row.purpose = body.purpose
    row.aggregating = body.aggregating
    row.k_min = body.k_min
    row.required_groups = list(body.required_groups)
    row.enabled = body.enabled
    row.updated_at = ctx.clock()
    await session.flush()
    if creating:
        await _creation_applied(ctx, session, actor, "views", name, seed=seed)
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.VIEW_CHANGED,
        {"view": name},
        {"data_class": body.data_class.value, "aggregating": body.aggregating},
    )
    return _view_out(row, identities)


def _proposed_view_out(
    body: ViewIn, identities: dict[str, str], change_id: uuid.UUID, now: datetime
) -> ViewOut:
    """What a proposed (not yet stored) view will look like once approved."""
    return ViewOut(
        id=uuid.uuid5(uuid.NAMESPACE_URL, f"pending-view:{change_id}"),
        name=body.name,
        definition={"source": body.source},
        params={},
        data_class=body.data_class.value,
        owner_sub=body.owner,
        purpose=body.purpose,
        aggregating=body.aggregating,
        k_min=body.k_min,
        required_groups=list(body.required_groups),
        enabled=False,
        created_at=now,
        identity_mode=identities.get(body.source, "service"),  # type: ignore[arg-type]
        pending_change_id=change_id,
    )


def _check_view_definition(body: ViewIn, source: DataSource) -> None:
    """A view's definition must fit its source kind; SQL passes the statement guard (M7)."""
    if source.kind == "file":
        if body.file_view is None:
            raise unprocessable("file_view_required", "Views on file sources need file_view.")
        known = set(body.file_view.columns)
        used = {
            *(f.column for f in body.file_view.filters),
            *body.file_view.group_by,
            *(a.column for a in body.file_view.aggregates),
        }
        if not used <= known:
            raise unprocessable(
                "file_view_invalid", "Filters, grouping and aggregates must use listed columns."
            )
        params = {f.param for f in body.file_view.filters}
        if not params <= set(body.params):
            raise unprocessable("file_view_invalid", "Every filter parameter must be declared.")
        return
    if body.file_view is not None:
        raise unprocessable("file_view_not_supported", "file_view applies to file sources only.")
    dialect = {"postgres": "postgres", "mssql": "mssql"}.get(source.kind)
    if dialect is None:
        return
    try:
        guard_sql(body.query, "mssql" if dialect == "mssql" else "postgres")
    except SqlGuardError as exc:
        raise unprocessable(
            "view_sql_forbidden_construct",
            "The view SQL contains a construct that is not allowed in a read-only view.",
            construct=exc.construct,
        ) from exc


def _model_out(ctx: AppContext, row: LlmModel, **update: Any) -> LlmModelOut:
    """A model alias with how the platform catalog bounds it (STU-04-A3).

    A seeded or imported backend class above the catalog class is accepted;
    the gateway uses the catalog class, and the list says so.
    """
    first = row.backends[0] if row.backends else {}
    bound, catalog_class = route_bound(model_routes(ctx), first)
    return LlmModelOut.model_validate(row).model_copy(
        update={"platform_bound": bound, "platform_max_class": catalog_class, **update}
    )


@router.get("/llm-models", response_model=list[LlmModelOut])
async def list_models(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> list[LlmModelOut]:
    """LLM catalog, each alias with the bound of the platform catalog."""
    rows = (
        await session.execute(
            select(LlmModel).where(LlmModel.tenant_id == actor.tenant).order_by(LlmModel.alias)
        )
    ).scalars()
    if _catalog_reader(actor):
        return [_model_out(ctx, r) for r in rows]
    return [
        _model_out(ctx, r, backends=[])
        for r in rows
        if _usable(actor, r.required_groups) and r.state == ACTIVE
    ]


@router.put("/llm-models/{alias}", response_model=LlmModelOut)
async def put_model(  # noqa: PLR0913 - path, body, response and dependencies
    alias: str,
    body: LlmModelIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> LlmModelOut:
    """Create or update a model alias (backend changes wait for four eyes)."""
    return await apply_model(alias, body, ctx, session, actor, response=response)


async def apply_model(  # noqa: PLR0913 - path, body and dependencies plus flags
    alias: str,
    body: LlmModelIn,
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    response: Response | None = None,
    approved: bool = False,
    seed: bool = False,
) -> LlmModelOut:
    """Validate and write a model alias (creation and backend changes wait for four eyes)."""
    if not (approved or seed):
        actor.require_role(Role.PLATFORM_ADMIN)
    if body.alias != alias:
        raise unprocessable("name_mismatch", "The body alias must match the path.")
    _refuse_under_kritis(
        ctx,
        [
            (f"backends[{b.id}].base_url", "not https: prompts and data in plain text")
            if insecure_url(str(b.base_url))
            else None
            for b in body.backends
        ],
    )
    if any(
        b.location == "third_country" and b.max_class >= DataClass.SPECIAL for b in body.backends
    ):
        raise unprocessable(
            "location_forbidden", "Special categories never go to third-country models."
        )
    # Key references follow the same namespaces; the platform's OIDC secret is
    # never an LLM key (no token endpoint), so it is refused here.
    check_secret_refs(ctx.settings, [b.api_key_ref for b in body.backends])
    row = (
        await session.execute(
            select(LlmModel).where(LlmModel.tenant_id == actor.tenant, LlmModel.alias == alias)
        )
    ).scalar_one_or_none()
    creating = row is None or row.state == PENDING
    if creating and not (approved or seed):
        created = await _propose_creation(ctx, session, actor, "llm-models", alias, body)
        row = _write_model(session, actor, row, body, state=PENDING)
        await session.flush()
        _pending(response)
        return _model_out(ctx, row, pending_change_id=created)
    if row is not None and not creating and not approved:
        current = await current_model(session, actor.tenant, alias)
        change = await _propose_if_protected(
            ctx, session, actor, "llm-models", alias, current, body
        )
        if change is not None:
            _pending(response)
            return _model_out(ctx, row, pending_change_id=change)
        if current is not None and bool(current["enabled"]) != body.enabled:
            # A change still waiting carries the old switch and would undo this
            # one when somebody approves it later (as for chat clients, ADR-0099).
            await configdocs.supersede_pending(ctx, session, actor.tenant, "llm-models", alias)
    row = _write_model(session, actor, row, body, state=ACTIVE)
    await session.flush()
    if creating:
        await _creation_applied(ctx, session, actor, "llm-models", alias, seed=seed)
    first = body.backends[0]
    await _trail(
        ctx,
        session,
        actor,
        TrailEventType.LLM_MODEL_CHANGED,
        {"alias": alias},
        {"backends": [b.id for b in body.backends], "location": first.location},
    )
    return _model_out(ctx, row)


def _write_model(
    session: AsyncSession, actor: Actor, row: LlmModel | None, body: LlmModelIn, *, state: str
) -> LlmModel:
    if row is None:
        row = LlmModel(tenant_id=actor.tenant, alias=body.alias)
        session.add(row)
    first = body.backends[0]
    # ``images`` is written only when it is set, so that an entry without it stays
    # byte for byte what the documents of config-as-code say.
    row.backends = [
        b.model_dump(mode="json", exclude_none=True, exclude=None if b.images else {"images"})
        for b in body.backends
    ]
    # The catalog used at release time mirrors the gateway without a routing
    # choice: the first backend represents the alias (ADR-0016).
    row.location = first.location
    row.max_class = first.max_class.value
    row.required_groups = list(body.required_groups)
    row.enabled = body.enabled and state == ACTIVE
    row.state = state
    return row


#: Appliers for approved pending changes, by collection.
APPLIERS: dict[str, Applier] = {
    "connectors": apply_connector,
    "data-sources": apply_source,
    "views": apply_view,
    "llm-models": apply_model,
}
