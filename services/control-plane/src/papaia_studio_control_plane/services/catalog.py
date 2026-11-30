"""Connector, data-view and LLM catalog; pinned tool schemas and drift.

The catalog is what turns a manifest into a risk tier: the data class of
every tool, view and model lives here (never in the manifest). The control
plane is the system of record; the gateway receives a read-only projection in
the policy bundle.

Schema pinning: an administrator pins each tool with its input schema. The
gateway reports the schemas it actually observes on the connector; any
difference marks the tool as drifted, which the gateway enforces as
``schema_drift`` until an administrator re-pins (spec section 9). The hash is
computed here, from canonical JSON, so gateway and control plane never need
to agree on a hashing routine.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    Connector,
    ConnectorTool,
    DataSource,
    DataView,
    LlmModel,
)
from papaia_studio_core.catalog import (
    AuthMode,
    CatalogView,
    ConnectorEntry,
    DocumentClassification,
    IdentityMode,
    LlmLocation,
    LlmModelEntry,
    ToolEntry,
    ViewEntry,
)
from papaia_studio_core.classes import DataClass, parse_data_class, strict_data_class
from papaia_studio_core.manifest import Access

__all__ = [
    "llm_model_entry",
    "load_catalog",
    "report_drift",
    "schema_hash",
    "tool_entry",
]


def schema_hash(
    name: str,
    input_schema: dict[str, Any] | None,
    *,
    description: str | None = None,
    output_schema: dict[str, Any] | None = None,
) -> str:
    """Pin of a tool definition: ``sha256:<hex>`` (ADR-0016).

    Exactly the gateway's function: canonical JSON (sorted keys, no
    whitespace, literal UTF-8) of ``name``, ``description``, ``inputSchema``
    and ``outputSchema`` as an MCP server lists them. Any other member (icons,
    annotations) does not change behaviour and is ignored. Pins computed here
    and live hashes computed by the gateway must agree byte for byte, so the
    function is fixed and covered by a contract test.
    """
    document = {
        "name": name,
        "description": description,
        "inputSchema": input_schema,
        "outputSchema": output_schema,
    }
    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _input_properties(schema: dict[str, Any]) -> frozenset[str] | None:
    props = schema.get("properties")
    if not isinstance(props, dict):
        return None
    return frozenset(str(key) for key in props)


def tool_entry(tool: ConnectorTool) -> ToolEntry:
    """Core view of a pinned tool."""
    return ToolEntry(
        name=tool.name,
        data_class=parse_data_class(tool.data_class),
        max_access=Access(tool.access),
        required_groups=frozenset(str(g) for g in tool.required_groups),
        input_properties=_input_properties(tool.input_schema),
    )


def _classification(connector: Connector) -> DocumentClassification | None:
    raw = (connector.config or {}).get("document_classification")
    return DocumentClassification.model_validate(raw) if raw else None


async def load_catalog(session: AsyncSession, tenant: str) -> CatalogView:
    """Catalog view of a tenant (enabled entries only).

    Disabled connectors, views and models are omitted, which makes their
    scopes "unknown" and therefore the highest class: a disabled resource can
    never make a release look cheaper.
    """
    connectors = (
        (
            await session.execute(
                select(Connector).where(Connector.tenant_id == tenant, Connector.enabled.is_(True))
            )
        )
        .scalars()
        .all()
    )
    tools = (
        (await session.execute(select(ConnectorTool).where(ConnectorTool.tenant_id == tenant)))
        .scalars()
        .all()
    )
    by_connector: dict[uuid.UUID, list[ToolEntry]] = {}
    for tool in tools:
        by_connector.setdefault(tool.connector_id, []).append(tool_entry(tool))
    views = (
        (
            await session.execute(
                select(DataView).where(DataView.tenant_id == tenant, DataView.enabled.is_(True))
            )
        )
        .scalars()
        .all()
    )
    identities = {
        name: identity
        for name, identity in (
            await session.execute(
                select(DataSource.name, DataSource.identity).where(DataSource.tenant_id == tenant)
            )
        ).all()
    }
    models = (
        (
            await session.execute(
                select(LlmModel).where(LlmModel.tenant_id == tenant, LlmModel.enabled.is_(True))
            )
        )
        .scalars()
        .all()
    )
    return CatalogView.of(
        connectors=[
            ConnectorEntry.of(
                c.name,
                by_connector.get(c.id, []),
                AuthMode(c.auth_mode),
                context_assertion=(c.config or {}).get("context_assertion") or "send",
                knowledge_source=c.knowledge_source,
                document_classification=_classification(c),
            )
            for c in connectors
        ],
        views=[
            ViewEntry(
                name=v.name,
                data_class=parse_data_class(v.data_class),
                required_groups=frozenset(str(g) for g in v.required_groups),
                aggregating=v.aggregating,
                k_min=v.k_min,
                # S5: whose rights the view runs with comes from its source.
                identity_mode=IdentityMode(
                    identities.get(str((v.definition or {}).get("source") or ""), "service")
                ),
            )
            for v in views
        ],
        llm_models=[llm_model_entry(m) for m in models],
    )


def llm_model_entry(model: LlmModel) -> LlmModelEntry:
    """The core's view of a stored model alias (its first backend, mirrored in the row).

    The class is read strictly: a stored value that is not exactly a name of
    the scale (a row written before the typed check, or by hand) closes the
    alias instead of making it the highest class, the widest ceiling.
    """
    ceiling = strict_data_class(model.max_class)
    return LlmModelEntry(
        alias=model.alias,
        location=LlmLocation(model.location),
        max_class=DataClass.PUBLIC if ceiling is None else ceiling,
        required_groups=frozenset(str(g) for g in model.required_groups),
        closed=ceiling is None,
    )


def legacy_passthrough_allowed(data_class: DataClass) -> bool:
    """``legacy_passthrough`` is forbidden for classes >= personal (spec section 4)."""
    return data_class < DataClass.PERSONAL


async def report_drift(
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    connector: Connector,
    tool_name: str,
    pinned_hash: str,
    observed_hash: str | None,
    *,
    observed_definition: dict[str, Any] | None = None,
) -> bool:
    """Record a drift report from the gateway; returns True when newly drifted.

    Reports about an outdated pin (the administrator re-pinned meanwhile) are
    ignored, so a late report cannot mark a fresh pin as drifted. A missing
    tool (``observed_hash`` is ``None``) counts as drift.
    """
    tool = (
        await session.execute(
            select(ConnectorTool)
            .where(
                ConnectorTool.tenant_id == tenant,
                ConnectorTool.connector_id == connector.id,
                ConnectorTool.name == tool_name,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if tool is None or tool.schema_hash != pinned_hash or observed_hash == pinned_hash:
        return False
    now = ctx.clock()
    newly = not tool.drift
    tool.observed_schema_hash = observed_hash
    tool.observed_at = now
    tool.observed_definition = (
        dict(observed_definition)
        if observed_definition is not None
        and observed_hash is not None
        and schema_hash(
            tool.name,
            observed_definition.get("inputSchema"),
            description=observed_definition.get("description"),
            output_schema=observed_definition.get("outputSchema"),
        )
        == observed_hash
        else None
    )
    tool.missing = observed_hash is None
    tool.drift = True
    if newly:
        await ctx.trail.append(
            session,
            tenant=tenant,
            event_type=TrailEventType.SCHEMA_DRIFT,
            actor_sub=None,
            now=now,
            subject={"connector": connector.name, "tool": tool.name},
            data={"missing": tool.missing, "pinned_hash": pinned_hash},
        )
    await session.flush()
    return newly
