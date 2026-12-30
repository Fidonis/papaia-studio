"""``/internal/v1``: endpoints for the gateway and the app-host (ADR-0012, ADR-0016).

Authentication: ``Authorization: Bearer <PAPAIA_STUDIO_CP_INTERNAL_SECRET>`` or an
mTLS client-certificate fingerprint forwarded by the TLS terminator. Response
bodies follow the consumers' closed models exactly; adding a field here is a
contract change that needs both sides and the ADRs updated.

=====================================================  ===============================
``GET  /killswitch/version``                           ``{version, policy_version, …}``
``GET  /killswitch``                                   ``{version, switches}``
``GET  /killswitch/releases``                          app-host kill list
``GET  /policy-bundle?tenant=``                        gateway policy bundle
``GET  /releases/resolve?tenant=&slug=&release=``      release document
``GET  /assistant/apps?tenant=``                       apps offered to assistants (ADR-0072)
``POST /assistant/members?tenant=``                    members of a group room (ADR-0072)
``POST /apps/people?tenant=``                          people entries can be assigned to (ADR-0104)
``POST /drift-reports``                                tool schema drift
``GET  /tenants/{tenant}/apps/{app_id}/store-schema``  app store tables (ADR-0017)
``POST /tenants/{tenant}/usage``                       daily usage (ADR-0017)
``POST /tenants/{tenant}/security-events``             security events (ADR-0023)
``POST /tenants/{tenant}/flow-observations``           information flows (ADR-0023)
``POST /llm-model-tests?tenant=``                      allow and record a model test (ADR-0110)
``GET  /tenants/{tenant}/role-mappings``               IdP group mappings (ADR-0023)
``GET  /tenants/{tenant}/inventory``                   ``papaia.inventory/1`` (GV-17)
``GET  /tenants/{tenant}/builder-clients``             builder client registry (ADR-0023)
``GET  /tenants/{tenant}/previews/{preview_id}``       builder preview (ADR-0023)
``POST /launch-descriptors:verify``                    launch signature (ADR-0023)
=====================================================  ===============================
"""

from __future__ import annotations

import asyncio
import hmac
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import (
    PRINCIPAL_HEADER,
    TENANT_PATTERN,
    Actor,
    build_principal,
)
from papaia_studio_control_plane.context import AppContext, ContextDep, SessionDep, internal_caller
from papaia_studio_control_plane.errors import ProblemError, forbidden, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    AppStorageUsage,
    AppUsageDaily,
    Connector,
    ConnectorTool,
    DataSource,
    DataView,
    FileSafetyReport,
    KillSwitch,
    LlmModel,
    Preview,
    PrincipalRecord,
    Release,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import (
    approval_rules,
    configdocs,
    flow_requests,
    flows,
    inventory_records,
    killswitches,
    platform_sources,
    quotas,
    revocations,
    studio_notices,
)
from papaia_studio_control_plane.services import security_events as events
from papaia_studio_control_plane.services.apps import release_visible_to, visible_release
from papaia_studio_control_plane.services.catalog import report_drift
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.qualifications import load_valid_evidence
from papaia_studio_control_plane.services.runner import features, launch_signature
from papaia_studio_control_plane.services.subjects import ROW_KEY_COLUMN, store_schema_name
from papaia_studio_control_plane.services.tenant_settings import load_tenant_settings
from papaia_studio_core.classes import parse_data_class
from papaia_studio_core.handover import release_data_metrics
from papaia_studio_core.manifest import SLUG_PATTERN, manifest_from_mapping, may_assign, person_ref
from papaia_studio_core.policy import KillLevel
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.screens import SCREENS_FILE, release_labels

__all__ = ["KillListDocument", "build_kill_list", "requesting_actor", "router"]

router = APIRouter(
    prefix="/internal/v1", tags=["internal"], dependencies=[Depends(internal_caller)]
)

TenantPath = Annotated[str, Path(pattern=TENANT_PATTERN)]
TenantQuery = Annotated[str, Query(pattern=TENANT_PATTERN)]

#: App states in which a release resolves for the gateway. Frozen apps keep
#: running (spec 6.1: changes and publishing freeze, apps keep running);
#: killed apps answer 423 ``killed`` to callers who could otherwise see them,
#: archived apps never resolve.
_RESOLVABLE_STATES = frozenset({"released", "in_review", "frozen"})


# -- kill switches -----------------------------------------------------------------


class VersionInfo(BaseModel):
    """Change indicators polled every second."""

    version: int
    policy_version: int
    #: Highest revocation feed entry (M6); the gateway reads the feed when it grows.
    revocation_seq: int = 0


class KillSwitchEntry(BaseModel):
    """One active switch."""

    tenant: str
    level: str
    target: str


class KillSwitchDocument(BaseModel):
    """Active switches with the version they were read at (or later)."""

    version: int
    switches: list[KillSwitchEntry]


class KilledRelease(BaseModel):
    """A bundle the app-host must stop serving."""

    tenant: str
    digest: str


class KillListDocument(BaseModel):
    """App-host kill list (ADR-0012)."""

    version: int
    tenants: list[str]
    releases: list[KilledRelease]


@router.get("/killswitch/version", response_model=VersionInfo)
async def killswitch_version(session: SessionDep) -> VersionInfo:
    """Kill-switch and policy versions (sums over tenants; both only grow)."""
    return VersionInfo(
        version=await killswitches.total_version(session),
        policy_version=await killswitches.total_policy_version(session),
        revocation_seq=await revocations.last_seq(session),
    )


@router.get("/killswitch", response_model=KillSwitchDocument)
async def killswitch_set(session: SessionDep) -> KillSwitchDocument:
    """Active switches; the version is read before the set (safe for pollers)."""
    current = await killswitches.active_set(session)
    return KillSwitchDocument(
        version=current.version,
        switches=sorted(
            (
                KillSwitchEntry(tenant=s.tenant, level=s.level.value, target=s.target)
                for s in current.switches
            ),
            key=lambda e: (e.tenant, e.level, e.target),
        ),
    )


async def build_kill_list(session: AsyncSession) -> KillListDocument:
    """Resolve bundle-affecting switches (tenant, app, release, owner) to digests."""
    version = await killswitches.total_version(session)
    rows = (
        (await session.execute(select(KillSwitch).where(KillSwitch.active.is_(True))))
        .scalars()
        .all()
    )
    tenants: set[str] = set()
    app_ids: set[tuple[str, uuid.UUID]] = set()
    release_ids: set[tuple[str, uuid.UUID]] = set()
    for row in rows:
        level = KillLevel(row.level)
        if level is KillLevel.TENANT:
            tenants.add(row.tenant_id)
        elif level in {KillLevel.APP, KillLevel.RELEASE}:
            try:
                target = uuid.UUID(row.target)
            except ValueError:
                continue
            (app_ids if level is KillLevel.APP else release_ids).add((row.tenant_id, target))
        elif level is KillLevel.OWNER:
            owned = (
                await session.execute(
                    select(AppOwner.app_id).where(
                        AppOwner.tenant_id == row.tenant_id, AppOwner.sub == row.target
                    )
                )
            ).scalars()
            app_ids.update((row.tenant_id, app_id) for app_id in owned)
    digests: set[tuple[str, str]] = set()
    if app_ids or release_ids:
        candidates = (
            await session.execute(
                select(Release.tenant_id, Release.app_id, Release.id, Release.digest)
            )
        ).all()
        for tenant, app_id, release_id, digest in candidates:
            if (tenant, app_id) in app_ids or (tenant, release_id) in release_ids:
                digests.add((tenant, digest))
    return KillListDocument(
        version=version,
        tenants=sorted(tenants),
        releases=[KilledRelease(tenant=t, digest=d) for t, d in sorted(digests)],
    )


@router.get("/killswitch/releases", response_model=KillListDocument)
async def kill_list(session: SessionDep) -> KillListDocument:
    """Killed tenants and release digests for the app-host."""
    return await build_kill_list(session)


# -- policy bundle --------------------------------------------------------------------


def _input_properties(schema: dict[str, Any] | None) -> list[str] | None:
    props = schema.get("properties") if isinstance(schema, dict) else None
    return sorted(str(k) for k in props) if isinstance(props, dict) else None


def _connector_doc(
    connector: Connector, tools: list[ConnectorTool], missing: set[tuple[str, str]]
) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "id": connector.name,
        "url": connector.url,
        "auth_mode": connector.auth_mode,
        "audience": connector.audience,
        "tools": [
            {
                "name": t.name,
                "data_class": t.data_class,
                "max_access": t.access,
                "required_groups": sorted(str(g) for g in t.required_groups),
                "input_properties": _input_properties(t.input_schema),
            }
            for t in sorted(tools, key=lambda t: t.name)
        ],
    }
    config = connector.config or {}
    if config.get("token_exchange"):
        doc["token_exchange"] = config["token_exchange"]
    if config.get("timeout_seconds"):
        doc["timeout_seconds"] = config["timeout_seconds"]
    if connector.knowledge_source:
        doc["knowledge_source"] = connector.knowledge_source
    if connector.origin:
        # ADR-0070: the source kill level matches on the origin; a missing
        # source refuses every call to this connector.
        doc["origin"] = connector.origin
        if platform_sources.is_missing(connector.origin, missing):
            doc["source_missing"] = True
    if config.get("context_assertion"):
        doc["context_assertion"] = config["context_assertion"]
    if config.get("document_classification"):
        doc["document_classification"] = config["document_classification"]
    if config.get("write_actions"):
        doc["write_actions"] = config["write_actions"]
    return doc


def _view_doc(view: DataView, identity: str) -> dict[str, Any]:
    definition = view.definition or {}
    doc: dict[str, Any] = {
        "name": view.name,
        "data_class": view.data_class,
        "source": definition.get("source"),
        "query": definition.get("query") or "",
        "params": view.params or {},
        "columns": list(definition.get("columns") or []),
        "required_groups": sorted(str(g) for g in view.required_groups),
        "aggregating": view.aggregating,
        "k_min": view.k_min,
        "k_column": definition.get("k_column") or "n",
        "max_rows": definition.get("max_rows") or 1000,
    }
    for key in ("rows_path", "file_view", "stale_after_hours"):
        if definition.get(key):
            doc[key] = definition[key]
    doc["identity_mode"] = identity
    return doc


def _source_doc(source: DataSource) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "id": source.name,
        "kind": source.kind,
        "pool_max_size": source.pool_max_size,
        "statement_timeout_ms": source.statement_timeout_ms,
    }
    for key in ("dsn_ref", "base_url", "credential_ref"):
        value = getattr(source, key)
        if value:
            doc[key] = value
    doc["identity"] = source.identity
    options = dict(source.options or {})
    # The MS SQL connection string carries no secret; the gateway reads it from
    # ``dsn_ref`` (its DsnRef type accepts ``mssql://`` directly, M7).
    dsn = options.pop("dsn", None)
    if dsn and source.kind == "mssql":
        doc["dsn_ref"] = dsn
    doc.update(options)
    return doc


@router.get("/policy-bundle")
async def policy_bundle(
    tenant: TenantQuery, ctx: ContextDep, session: SessionDep
) -> dict[str, Any]:
    """Active preset and the enabled catalog of one tenant (disabled entries are omitted)."""
    preset = await active_preset(ctx, session, tenant)
    connectors = (
        (
            await session.execute(
                select(Connector).where(
                    Connector.tenant_id == tenant,
                    Connector.enabled.is_(True),
                    Connector.state == "active",
                )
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
    sources = (
        (
            await session.execute(
                select(DataSource).where(
                    DataSource.tenant_id == tenant,
                    DataSource.enabled.is_(True),
                    DataSource.state == "active",
                )
            )
        )
        .scalars()
        .all()
    )
    source_identity = {s.name: s.identity for s in sources}
    views = [
        v
        for v in (
            await session.execute(
                select(DataView).where(DataView.tenant_id == tenant, DataView.enabled.is_(True))
            )
        ).scalars()
        if (v.definition or {}).get("source") in source_identity
        and ((v.definition or {}).get("query") or (v.definition or {}).get("file_view"))
    ]
    models = [
        m
        for m in (
            await session.execute(
                select(LlmModel).where(
                    LlmModel.tenant_id == tenant,
                    LlmModel.enabled.is_(True),
                    LlmModel.state == "active",
                )
            )
        ).scalars()
        if m.backends
    ]
    missing = await platform_sources.missing_sources(session, tenant)
    return {
        "version": await killswitches.total_policy_version(session, tenant),
        "tenant": tenant,
        "preset": preset.model_dump(mode="json"),
        "connectors": [
            _connector_doc(c, [t for t in tools if t.connector_id == c.id], missing)
            for c in sorted(connectors, key=lambda c: c.name)
        ],
        "data_sources": [_source_doc(s) for s in sorted(sources, key=lambda s: s.name)],
        "views": [
            _view_doc(v, source_identity[str((v.definition or {})["source"])])
            for v in sorted(views, key=lambda v: v.name)
        ],
        "llm_models": [
            {
                "alias": m.alias,
                "backends": list(m.backends),
                "required_groups": sorted(str(g) for g in m.required_groups),
            }
            for m in sorted(models, key=lambda m: m.alias)
        ],
        "budgets": await quotas.budgets_document(session, tenant),
        "internal_mail_domains": (
            await load_tenant_settings(session, tenant)
        ).internal_mail_domains,
        "egress_targets": [
            {"channel": d.spec["channel"], "target": d.spec["target"], **_egress_extra(d.spec)}
            for d in await configdocs.list_documents(session, tenant, "egress-targets")
        ],
        # Only with a document: the build help tells who approves (ADR-0109).
        **(
            {
                "approval_rules": {
                    "version": rules.version,
                    "spec": rules.spec.model_dump(mode="json", exclude_none=True),
                }
            }
            if (rules := await approval_rules.load(session, tenant)).spec is not None
            else {}
        ),
        **(
            {"clearances": [dict(d.spec) for d in clearances]}
            if (clearances := await configdocs.list_documents(session, tenant, "clearances"))
            else {}
        ),
    }


def _egress_extra(spec: dict[str, Any]) -> dict[str, Any]:
    """Optional members of an egress target (omitted when unset)."""
    extra: dict[str, Any] = {}
    for key in ("url", "max_class", "max_per_hour", "connector", "workflow", "mode", "signal"):
        if spec.get(key):
            extra[key] = spec[key]
    for key in ("audience_groups", "recipients"):
        if spec.get(key):
            extra[key] = list(spec[key])
    return extra


# -- release resolution -----------------------------------------------------------------


async def _requesting_actor(
    request: Request, ctx: AppContext, session: AsyncSession, tenant: str
) -> Actor:
    claims = await ctx.verifier.verify(request.headers.get(PRINCIPAL_HEADER))
    if claims.tenant != tenant:
        raise forbidden("tenant_mismatch", "The principal belongs to another tenant.")
    active = (
        await session.execute(
            select(PrincipalRecord.active).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == claims.sub
            )
        )
    ).scalar_one_or_none()
    if active is False:
        raise forbidden("principal_deactivated", "This account is deactivated.")
    evidence = await load_valid_evidence(session, ctx.signer, tenant, claims.sub)
    return Actor(principal=ctx.groups.enrich(build_principal(claims, evidence)), claims=claims)


async def requesting_actor(
    request: Request, ctx: AppContext, session: AsyncSession, tenant: str
) -> Actor:
    """The person a gateway call is made for (verified assertion, active, same tenant)."""
    return await _requesting_actor(request, ctx, session, tenant)


def _release_status(release: Release, reach: str) -> str:
    if release.reviewed:
        return "reviewed"
    return "draft" if reach in {"private", "testgroup"} else "team"


#: ``release`` of a resolve that asks for the release in force (ADR-0113).
CURRENT_RELEASE = "current"


@router.get("/releases/resolve")
async def resolve_release(
    request: Request,
    tenant: TenantQuery,
    slug: Annotated[str, Query(pattern=SLUG_PATTERN)],
    release: Annotated[str, Query(min_length=1, max_length=128)],
    ctx: ContextDep,
    session: SessionDep,
) -> dict[str, Any]:
    """The current release of an app if the requesting user may see it.

    ``release`` is the release id the shell was started with, or ``current`` for
    a call of a workflow run that names only the app; only the app's
    current release resolves, so a promotion or rollback (which also bumps
    ``policy_version``) sends running shells to the new version. Owners always
    see their own app, also while it is private.
    """
    actor = await _requesting_actor(request, ctx, session, tenant)
    release_id: uuid.UUID | None = None
    if release != CURRENT_RELEASE:
        try:
            release_id = uuid.UUID(release)
        except ValueError as exc:
            raise not_found("release") from exc
    app = (
        await session.execute(select(App).where(App.tenant_id == tenant, App.slug == slug))
    ).scalar_one_or_none()
    if app is not None and release_id is None:
        # A call of a workflow run names the app, not a version (ADR-0113).
        release_id = app.current_release_id
    if (
        app is None
        or release_id is None
        or app.state not in {*_RESOLVABLE_STATES, "killed"}
        or app.current_release_id != release_id
    ):
        raise not_found("release")
    owners = sorted(
        set(
            (
                await session.execute(
                    select(AppOwner.sub).where(
                        AppOwner.tenant_id == tenant, AppOwner.app_id == app.id
                    )
                )
            ).scalars()
        )
    )
    row = await visible_release(session, actor, app)
    if row is None and actor.sub in owners:
        row = await session.get(Release, release_id)
    if row is None:
        raise not_found("release")
    if actor.sub not in owners and release != CURRENT_RELEASE:
        # Opening an app shared with them closes the person's task "App ansehen";
        # a workflow run working in it for them does not.
        await studio_notices.mark_opened(session, actor, app.id, ctx.clock())
    if app.state == "killed":
        # Only after the visibility check, so nobody learns that an app they
        # cannot see was switched off. The gateway answers ``killed``, which
        # the shell shows as "app paused" instead of a generic error.
        raise ProblemError(423, "killed", "The app is switched off by a kill switch.")
    manifest = manifest_from_mapping(row.manifest)
    files = await asyncio.to_thread(ctx.bundles.read, tenant, row.digest)
    prompts: list[str] = []
    for path in manifest.spec.llm.system_prompts:
        content = files.get(str(path))
        if content is None:  # pragma: no cover - blocked by the release checks
            raise ProblemError(500, "bundle_incomplete", "A declared system prompt is missing.")
        prompts.append(content.decode("utf-8"))
    return {
        "tenant": tenant,
        "app_id": str(app.id),
        "slug": app.slug,
        "name": app.name,
        "release_id": str(row.id),
        "number": row.number,
        "status": _release_status(row, manifest.spec.visibility.reach.value),
        "reviewed": row.reviewed,
        "manifest": row.manifest,
        "approved_scopes": sorted(str(s) for s in row.approved_scopes),
        "author": row.author_snapshot,
        "owners": owners,
        "tool_pins": dict(row.tool_pins),
        "system_prompts": prompts,
        # The Data selections the dashboard may read as the viewer (S-16).
        "data_metrics": release_data_metrics(files.get(SCREENS_FILE)),
        # What the shell's confirmations call tables and columns (ADR-0104).
        "labels": release_labels(files.get(SCREENS_FILE)),
    }


# -- assistants (ADR-0072) --------------------------------------------------------------

#: Most apps one listing returns; more is a sign of a misuse, not of a real catalog.
_ASSISTANT_APPS_LIMIT = 500


@router.get("/assistant/apps")
async def assistant_apps(
    request: Request, tenant: TenantQuery, ctx: ContextDep, session: SessionDep
) -> dict[str, Any]:
    """Apps the requesting person may open that offer queries to assistants.

    Only the app's *current* release counts, and only when it was reviewed:
    a query is offered from a reviewed release whose approved scopes contain
    ``assistant:<query>``. Killed apps are left out. The gateway enforces
    everything again per call; this list only decides what is shown.
    """
    actor = await _requesting_actor(request, ctx, session, tenant)
    rows = (
        await session.execute(
            select(App, Release)
            .join(Release, Release.id == App.current_release_id)
            .where(
                App.tenant_id == tenant,
                App.state.in_(_RESOLVABLE_STATES),
                Release.reviewed.is_(True),
            )
            .order_by(App.slug)
            .limit(_ASSISTANT_APPS_LIMIT)
        )
    ).all()
    apps: list[dict[str, Any]] = []
    for app, release in rows:
        manifest = manifest_from_mapping(release.manifest)
        approved = {str(s) for s in release.approved_scopes}
        offered = [q.name for q in manifest.assistant_queries if f"assistant:{q.name}" in approved]
        if not offered:
            continue
        visible = await visible_release(session, actor, app) is not None
        if not visible:
            owners = await session.execute(
                select(AppOwner.sub).where(AppOwner.tenant_id == tenant, AppOwner.app_id == app.id)
            )
            visible = actor.sub in set(owners.scalars())
        if not visible:
            continue
        apps.append(
            {
                "app_id": str(app.id),
                "slug": app.slug,
                "name": app.name,
                "team": app.team,
                "purpose": manifest.metadata.purpose or manifest.metadata.description or None,
                "tier": release.tier,
                "release_id": str(release.id),
                "queries": offered,
                "features": features(release),
            }
        )
    return {"apps": apps}


#: Most members a group room may name (owner decision, ADR-0072); the gateway
#: sends no more, a longer list is a contract violation.
_ASSISTANT_MEMBERS_LIMIT = 100


class AssistantMembersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: uuid.UUID
    #: Subjects of the other participants, from Assist's signed list (S-20).
    subs: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        min_length=1, max_length=_ASSISTANT_MEMBERS_LIMIT
    )


@router.post("/assistant/members")
async def assistant_members(
    request: Request,
    tenant: TenantQuery,
    body: AssistantMembersIn,
    ctx: ContextDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Directory facts of the members of an assistant's group room, for one app.

    The gateway evaluates an answer for every member of a group room before it
    shows the answer there (smallest common denominator, ADR-0072). Members
    are named by subject, as Assist's signed participant list names them
    (S-20). It needs, per member: groups, roles, the department and whether
    the member may open the app (the same reach rule as for the caller). Only
    active personal accounts are returned; unknown, deactivated or shared
    accounts are left out, and the gateway counts them as members without the
    right. The caller
    must be able to open the app; otherwise the answer is ``404``. Nothing of
    this is stored or logged per member.
    """
    actor = await _requesting_actor(request, ctx, session, tenant)
    app = await session.get(App, body.app_id)
    if app is None or app.tenant_id != tenant or app.state not in _RESOLVABLE_STATES:
        raise not_found("app")
    owners = set(
        (
            await session.execute(
                select(AppOwner.sub).where(AppOwner.tenant_id == tenant, AppOwner.app_id == app.id)
            )
        ).scalars()
    )
    if actor.sub not in owners and await visible_release(session, actor, app) is None:
        raise not_found("app")
    rows = (
        (
            await session.execute(
                select(PrincipalRecord)
                .where(
                    PrincipalRecord.tenant_id == tenant,
                    PrincipalRecord.sub.in_(sorted(set(body.subs))),
                    PrincipalRecord.active.is_(True),
                    PrincipalRecord.account_type == AccountType.PERSONAL.value,
                )
                .order_by(PrincipalRecord.sub)
                .limit(_ASSISTANT_MEMBERS_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    members: list[dict[str, Any]] = []
    for record in rows:
        attributes = {"department": record.department} if record.department else {}
        principal = Principal(
            sub=record.sub,
            tenant=tenant,
            groups=frozenset(str(g) for g in record.groups or []),
            roles=frozenset(str(r) for r in record.roles or []),
            attributes=attributes,
            person_id=record.person_id,
        )
        directory_principal = ctx.groups.enrich(principal)
        may_open = record.sub in owners or (
            await release_visible_to(session, directory_principal, app) is not None
        )
        members.append(
            {
                "person_id": record.person_id,
                "sub": record.sub,
                "groups": sorted(principal.groups),
                "roles": sorted(principal.roles),
                "attributes": attributes,
                "may_open": may_open,
            }
        )
    return {"members": members}


# -- people entries can be assigned to -------------------------------------------------


#: Accounts looked at per request; a longer directory is narrowed by the search.
_PEOPLE_LIMIT = 300


class AppPeopleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: uuid.UUID
    #: Part of the display name.
    search: Annotated[str, Field(max_length=100)] | None = None
    #: The one person an app knows by this reference, wherever they are in the listing.
    ref: uuid.UUID | None = None
    #: Names of these people instead of a listing, whether or not they may still open the app.
    subs: list[Annotated[str, Field(min_length=1, max_length=255)]] | None = Field(
        default=None, max_length=500
    )


@router.post("/apps/people")
async def app_people(
    request: Request,
    tenant: TenantQuery,
    body: AppPeopleIn,
    ctx: ContextDep,
    session: SessionDep,
) -> dict[str, Any]:
    """People who may open an app, for assigning its entries (ADR-0104).

    The gateway decides with the grants of the table who may assign and who can
    take an entry; it needs subject, name and groups of the accounts for that.
    Only active personal accounts that may open the app are listed. With
    ``subs`` the answer holds the names of exactly these accounts, so an entry
    still shows whom it was assigned to after that person has left. The caller
    must be able to open the app, otherwise the answer is ``404``, and a grant of
    the release in force must let them assign entries of some table, otherwise it
    is ``403``. Owners also try out versions that are not in force yet; for them
    the gateway alone decides about the right.
    """
    actor = await _requesting_actor(request, ctx, session, tenant)
    app = await session.get(App, body.app_id)
    if app is None or app.tenant_id != tenant or app.state not in _RESOLVABLE_STATES:
        raise not_found("app")
    owners = set(
        (
            await session.execute(
                select(AppOwner.sub).where(AppOwner.tenant_id == tenant, AppOwner.app_id == app.id)
            )
        ).scalars()
    )
    if actor.sub not in owners:
        release = await visible_release(session, actor, app)
        if release is None:
            raise not_found("app")
        tables = manifest_from_mapping(release.manifest).spec.store.tables
        groups = actor.principal.groups
        if not any(may_assign(t, is_owner=False, groups=groups, audience=True) for t in tables):
            raise forbidden("assign_not_allowed", "This person may not assign entries.")
    query = select(PrincipalRecord).where(PrincipalRecord.tenant_id == tenant)
    if body.subs is not None:
        query = query.where(PrincipalRecord.sub.in_(sorted(set(body.subs))))
    else:
        query = query.where(
            PrincipalRecord.active.is_(True),
            PrincipalRecord.account_type == AccountType.PERSONAL.value,
        )
        if body.ref is not None:
            known = (
                await session.execute(
                    select(PrincipalRecord.sub).where(
                        PrincipalRecord.tenant_id == tenant, PrincipalRecord.active.is_(True)
                    )
                )
            ).scalars()
            wanted = str(body.ref)
            matching = [sub for sub in known if person_ref(tenant, str(app.id), sub) == wanted]
            query = query.where(PrincipalRecord.sub.in_(matching))
        elif body.search and body.search.strip():
            query = query.where(
                PrincipalRecord.display_name.icontains(body.search.strip(), autoescape=True)
            )
    limit = _PEOPLE_LIMIT if body.subs is None else len(body.subs)
    rows = list(
        (
            await session.execute(
                query.order_by(PrincipalRecord.display_name, PrincipalRecord.sub).limit(limit + 1)
            )
        ).scalars()
    )
    people: list[dict[str, Any]] = []
    for record in rows[:limit]:
        name = record.display_name or record.user_name or ""
        if body.subs is not None:
            people.append({"sub": record.sub, "name": name, "groups": [], "may_open": False})
            continue
        attributes = {"department": record.department} if record.department else {}
        principal = Principal(
            sub=record.sub,
            tenant=tenant,
            groups=frozenset(str(g) for g in record.groups or []),
            roles=frozenset(str(r) for r in record.roles or []),
            attributes=attributes,
            person_id=record.person_id,
        )
        if record.sub in owners or (
            await release_visible_to(session, ctx.groups.enrich(principal), app) is not None
        ):
            people.append(
                {
                    "sub": record.sub,
                    "name": name,
                    "groups": sorted(principal.groups),
                    "may_open": True,
                }
            )
    return {"people": people, "more": len(rows) > limit}


# -- drift reports ---------------------------------------------------------------------


class DriftReportIn(BaseModel):
    """A pinned tool whose live definition no longer matches its pin."""

    model_config = ConfigDict(extra="forbid")

    tenant: Annotated[str, Field(pattern=TENANT_PATTERN)]
    connector: Annotated[str, Field(min_length=1, max_length=128)]
    tool: Annotated[str, Field(min_length=1, max_length=128)]
    pinned_hash: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    observed_hash: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")] | None
    #: The live definition (``description``, ``inputSchema``, ``outputSchema``)
    #: so an administrator can accept it with ``:pin`` (ADR-0023). Optional.
    observed_definition: dict[str, Any] | None = Field(default=None)


@router.post("/drift-reports")
async def drift_reports(
    body: DriftReportIn, ctx: ContextDep, session: SessionDep
) -> dict[str, bool]:
    """Mark the tool as drifted (reports about outdated pins are ignored)."""
    connector = (
        await session.execute(
            select(Connector).where(
                Connector.tenant_id == body.tenant, Connector.name == body.connector
            )
        )
    ).scalar_one_or_none()
    if connector is None:
        raise not_found("connector")
    newly = await report_drift(
        ctx,
        session,
        body.tenant,
        connector,
        body.tool,
        body.pinned_hash,
        body.observed_hash,
        observed_definition=body.observed_definition,
    )
    return {"newly_drifted": newly}


# -- app-host extensions (ADR-0017) ----------------------------------------------------------


@router.get("/tenants/{tenant}/apps/{app_id}/store-schema")
async def store_schema(
    tenant: TenantPath, app_id: uuid.UUID, session: SessionDep
) -> dict[str, Any]:
    """Store tables of the current release (schema per app, forward-only migrations)."""
    app = (
        await session.execute(select(App).where(App.tenant_id == tenant, App.id == app_id))
    ).scalar_one_or_none()
    if app is None or app.current_release_id is None:
        raise not_found("app")
    release = await session.get(Release, app.current_release_id)
    if release is None:  # pragma: no cover - foreign key
        raise not_found("app")
    manifest = manifest_from_mapping(release.manifest)
    return {
        "app_id": str(app.id),
        "release_id": str(release.id),
        "schema": store_schema_name(app.id),
        "row_key_column": ROW_KEY_COLUMN,
        "retention_days": manifest.metadata.retention_days,
        "tables": [
            {
                "name": table.name,
                "class": table.effective_class.value,
                "columns": [
                    {
                        "name": column.name,
                        "type": column.type.value,
                        "personal": column.personal,
                        "class": max(column.effective_class, table.class_).value,
                    }
                    for column in table.columns
                ],
            }
            for table in manifest.spec.store.tables
        ],
    }


class UsageEntry(BaseModel):
    """Aggregated usage of one app on one day."""

    model_config = ConfigDict(extra="forbid")

    app_id: uuid.UUID
    day: date
    calls: int = Field(ge=0)
    distinct_users: int = Field(ge=0)
    #: LLM tokens of the day (quota use, ADR-0023); optional for older gateways.
    llm_tokens: int | None = Field(default=None, ge=0)


class UsageReport(BaseModel):
    """Batch of usage entries."""

    model_config = ConfigDict(extra="forbid")

    entries: list[UsageEntry] = Field(max_length=10_000)


@router.post("/tenants/{tenant}/usage")
async def report_usage(
    tenant: TenantPath, body: UsageReport, ctx: ContextDep, session: SessionDep
) -> dict[str, int]:
    """Upsert daily aggregates (idempotent: the latest report for a day wins)."""
    known = set((await session.execute(select(App.id).where(App.tenant_id == tenant))).scalars())
    accepted = 0
    for entry in body.entries:
        if entry.app_id not in known:
            continue
        await session.execute(
            insert(AppUsageDaily)
            .values(
                tenant_id=tenant,
                app_id=entry.app_id,
                day=entry.day,
                calls=entry.calls,
                distinct_users=entry.distinct_users,
                llm_tokens=entry.llm_tokens or 0,
            )
            .on_conflict_do_update(
                index_elements=["tenant_id", "app_id", "day"],
                set_={
                    "calls": entry.calls,
                    "distinct_users": entry.distinct_users,
                    **({"llm_tokens": entry.llm_tokens} if entry.llm_tokens is not None else {}),
                },
            )
        )
        if entry.calls > 0:
            app = await session.get(App, entry.app_id)
            if app is not None:
                used = ctx.clock()
                if app.last_used_at is None or app.last_used_at < used:
                    app.last_used_at = used
                    app.inactivity_reminders = 0
                    app.inactivity_reminded_at = None
        accepted += 1
    return {"accepted": accepted}


# -- storage use (ADR-0118) -------------------------------------------------------------------


class StorageUseIn(BaseModel):
    """What one app keeps now; unknown fields of a newer gateway are ignored."""

    model_config = ConfigDict(extra="ignore")

    #: The control plane's app id; anything else is skipped, not refused.
    app_id: str = Field(max_length=64)
    store_rows: int = Field(ge=0, le=1 << 62)
    file_bytes: int = Field(ge=0, le=1 << 62)


class StorageUseReport(BaseModel):
    """Absolute numbers per app, as the gateway counted them."""

    model_config = ConfigDict(extra="ignore")

    apps: list[StorageUseIn] = Field(max_length=10_000)


@router.put("/tenants/{tenant}/storage-usage")
async def report_storage_usage(
    tenant: TenantPath, body: StorageUseReport, ctx: ContextDep, session: SessionDep
) -> dict[str, int]:
    """Keep the latest numbers per app; apps of other tenants are ignored."""
    known = set((await session.execute(select(App.id).where(App.tenant_id == tenant))).scalars())
    accepted = 0
    now = ctx.clock()
    for use in body.apps:
        try:
            app_id = uuid.UUID(use.app_id)
        except ValueError:
            continue
        if app_id not in known:
            continue
        values = {"store_rows": use.store_rows, "file_bytes": use.file_bytes, "reported_at": now}
        await session.execute(
            insert(AppStorageUsage)
            .values(tenant_id=tenant, app_id=app_id, **values)
            .on_conflict_do_update(index_elements=["app_id"], set_=values)
        )
        accepted += 1
    return {"accepted": accepted}


# -- picked files (ADR-0117) ------------------------------------------------------------------


class FileSafetyIn(BaseModel):
    """The gateway's handling of picked files; unknown fields of a newer gateway are ignored."""

    model_config = ConfigDict(extra="ignore")

    max_bytes: int = Field(ge=1, le=1 << 40)
    kinds: list[Annotated[str, Field(pattern=r"^[a-z]{1,16}$")]] = Field(max_length=16)
    scanner: Annotated[str, Field(pattern=r"^[a-z0-9-]{1,32}$")] | None = None
    scanner_required: bool = False


@router.put("/tenants/{tenant}/file-safety", status_code=204)
async def report_file_safety(
    tenant: TenantPath, body: FileSafetyIn, ctx: ContextDep, session: SessionDep
) -> None:
    """Keep the latest report; the app's security sheet names it."""
    await session.execute(
        insert(FileSafetyReport)
        .values(
            tenant_id=tenant,
            max_bytes=body.max_bytes,
            kinds=sorted(set(body.kinds)),
            scanner=body.scanner,
            scanner_required=body.scanner_required,
            reported_at=ctx.clock(),
        )
        .on_conflict_do_update(
            index_elements=["tenant_id"],
            set_={
                "max_bytes": body.max_bytes,
                "kinds": sorted(set(body.kinds)),
                "scanner": body.scanner,
                "scanner_required": body.scanner_required,
                "reported_at": ctx.clock(),
            },
        )
    )


# -- security events and information flows (ADR-0023) ----------------------------------------

SecurityKind = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{1,63}$")]


class SecurityEventIn(BaseModel):
    """One security event; never payloads, arguments or plain subject ids."""

    model_config = ConfigDict(extra="forbid")

    occurred_at: datetime
    kind: SecurityKind
    severity: Literal["info", "warn", "high", "critical"]
    reason_code: Annotated[str, Field(max_length=48)] | None = None
    app_id: uuid.UUID | None = None
    release_id: Annotated[str, Field(max_length=128)] | None = None
    scope: Annotated[str, Field(max_length=300)] | None = None
    data_class: Annotated[str, Field(max_length=32)] | None = None
    sink: Literal["store", "llm", "export", "egress", "share", "read"] | None = None
    actor_pseudonym: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    count: int = Field(default=1, ge=1, le=10_000_000)
    details: dict[str, str | int | bool | None] = Field(default_factory=dict, max_length=32)


class SecurityEventBatch(BaseModel):
    """Batch of security events."""

    model_config = ConfigDict(extra="forbid")

    events: list[SecurityEventIn] = Field(max_length=5_000)


class AcceptedOut(BaseModel):
    """Number of accepted entries."""

    accepted: int


@router.post("/tenants/{tenant}/security-events", response_model=AcceptedOut)
async def report_security_events(
    tenant: TenantPath, body: SecurityEventBatch, ctx: ContextDep, session: SessionDep
) -> AcceptedOut:
    """Store events; anomalies of severity high/critical trigger the tenant's response."""
    stored = await events.record_events(
        ctx,
        session,
        tenant,
        [
            events.EventIn(
                occurred_at=e.occurred_at,
                kind=e.kind,
                severity=e.severity,
                reason_code=e.reason_code,
                app_id=e.app_id,
                release_id=e.release_id,
                scope=e.scope,
                data_class=e.data_class,
                sink=e.sink,
                actor_pseudonym=e.actor_pseudonym,
                count=e.count,
                details=dict(e.details),
            )
            for e in body.events
        ],
    )
    return AcceptedOut(accepted=len(stored))


class ModelTestIn(BaseModel):
    """Which address of a model alias the gateway is about to test (ADR-0110)."""

    model_config = ConfigDict(extra="forbid")

    alias: Annotated[str, Field(min_length=1, max_length=64)]
    backend: Annotated[str, Field(min_length=1, max_length=64)]


@router.post("/llm-model-tests", status_code=204)
async def record_model_test(
    body: ModelTestIn, request: Request, tenant: TenantQuery, ctx: ContextDep, session: SessionDep
) -> None:
    """Allow and record a test request for the asserted person, before the gateway sends it.

    Only platform administrators, who also propose models, and only an address in
    force: a model that waits for approval or is switched off is not found.
    """
    actor = await _requesting_actor(request, ctx, session, tenant)
    actor.require_role(Role.PLATFORM_ADMIN)
    row = (
        await session.execute(
            select(LlmModel).where(
                LlmModel.tenant_id == tenant,
                LlmModel.alias == body.alias,
                LlmModel.enabled.is_(True),
                LlmModel.state == "active",
            )
        )
    ).scalar_one_or_none()
    if row is None or body.backend not in {b.get("id") for b in row.backends}:
        raise not_found("model")
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.LLM_MODEL_TESTED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"alias": body.alias},
        data={"backend": body.backend},
    )


class FlowObservationIn(BaseModel):
    """Daily counts of labelled data reaching one sink of one app."""

    model_config = ConfigDict(extra="forbid")

    app_id: uuid.UUID
    release_id: Annotated[str, Field(max_length=128)] | None = None
    day: date
    source_class: Annotated[str, Field(max_length=32)]
    sink: Literal["store", "llm", "export", "egress", "share"]
    target: Annotated[str, Field(max_length=300)] = ""
    allowed: int = Field(ge=0)
    denied: int = Field(ge=0)


class FlowObservationBatch(BaseModel):
    """Batch of flow observations."""

    model_config = ConfigDict(extra="forbid")

    observations: list[FlowObservationIn] = Field(max_length=10_000)


@router.post("/tenants/{tenant}/flow-observations", response_model=AcceptedOut)
async def report_flow_observations(
    tenant: TenantPath, body: FlowObservationBatch, ctx: ContextDep, session: SessionDep
) -> AcceptedOut:
    """Upsert daily flow counts (the latest report for a key wins)."""
    items: list[flows.ObservationIn] = []
    for o in body.observations:
        # An unknown class name counts as the highest class (spec 5.1): a newer
        # gateway reporting a class this version does not know shows up as a
        # violation instead of being dropped.
        label = parse_data_class(o.source_class)
        items.append(
            flows.ObservationIn(
                app_id=o.app_id,
                release_id=o.release_id,
                day=o.day,
                source_class=label,
                sink=o.sink,
                target=o.target,
                allowed=o.allowed,
                denied=o.denied,
            )
        )
    return AcceptedOut(
        accepted=await flows.record_observations(session, tenant, items, ctx.clock())
    )


# -- papaia Flow: started runs and enabling requests (ADR-0092) ------------------------------

FlowTarget = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_.-]{0,127}$")]


class FlowRunIn(BaseModel):
    """A run the asserted person started from an app."""

    model_config = ConfigDict(extra="forbid")

    app_id: uuid.UUID
    target: FlowTarget
    run_id: Annotated[str, Field(pattern=r"^[0-9]{1,18}$")]


class FlowRunOut(BaseModel):
    """One of the asserted person's runs; its state is only in Flow."""

    run_id: str
    started_at: datetime


class FlowRunsOut(BaseModel):
    """The person's runs of one app and target, newest first."""

    items: list[FlowRunOut]


@router.post("/flow-runs", status_code=204)
async def record_flow_run(
    body: FlowRunIn, request: Request, tenant: TenantQuery, ctx: ContextDep, session: SessionDep
) -> None:
    """Keep a started run for the person's list; who started it is the asserted person."""
    actor = await _requesting_actor(request, ctx, session, tenant)
    await flow_requests.record_run(
        ctx, session, actor, app_id=body.app_id, target=body.target, run_id=body.run_id
    )


@router.get("/flow-runs", response_model=FlowRunsOut)
async def own_flow_runs(  # noqa: PLR0913 - query and dependencies
    request: Request,
    tenant: TenantQuery,
    app_id: Annotated[uuid.UUID, Query()],
    target: Annotated[str, Query(pattern=r"^[a-z0-9][a-z0-9:_.-]{0,127}$")],
    ctx: ContextDep,
    session: SessionDep,
) -> FlowRunsOut:
    """The asserted person's own runs of one app and target (at most 20, 90 days)."""
    actor = await _requesting_actor(request, ctx, session, tenant)
    runs = await flow_requests.runs_for_app(ctx, session, actor, app_id=app_id, target=target)
    return FlowRunsOut(items=[FlowRunOut(run_id=r.run_id, started_at=r.started_at) for r in runs])


class FlowEnableIn(BaseModel):
    """A process to enable; the gateway takes the title from Flow, never from the client."""

    model_config = ConfigDict(extra="forbid")

    workflow: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
    title: Annotated[str, Field(min_length=1, max_length=300)]


class FlowEnableOut(BaseModel):
    """The request waits for the administration."""

    state: Literal["requested"] = "requested"


class FlowEnableRequestOut(BaseModel):
    """An open request as the administration sees it."""

    id: uuid.UUID
    workflow: str
    title: str
    requested_by: str | None
    created_at: datetime


class FlowEnableRequestsOut(BaseModel):
    """Open requests, newest first."""

    items: list[FlowEnableRequestOut]


class FlowDeclinedOut(BaseModel):
    """The last answer to the asserted person's own request was no."""

    workflow: str
    closed_at: datetime
    reason: str | None
    #: Nobody answered in time.
    expired: bool


class FlowRequestedOut(BaseModel):
    """Workflows with an open request, without who asked, and the person's own declined ones."""

    workflows: list[str]
    declined: list[FlowDeclinedOut]


class FlowDeclineIn(BaseModel):
    """What the person who asked reads; optional for a gateway of an older version."""

    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, Field(max_length=500)] | None = None


@router.post("/flow-enable-requests", status_code=202, response_model=FlowEnableOut)
async def request_flow_enabling(
    body: FlowEnableIn, request: Request, tenant: TenantQuery, ctx: ContextDep, session: SessionDep
) -> FlowEnableOut:
    """File the asserted person's request (idempotent while one is open for the workflow)."""
    actor = await _requesting_actor(request, ctx, session, tenant)
    await flow_requests.request_enabling(
        ctx, session, actor, workflow=body.workflow, title=body.title
    )
    return FlowEnableOut()


@router.get("/flow-enable-requests/open", response_model=FlowRequestedOut)
async def flow_requested(
    request: Request, tenant: TenantQuery, ctx: ContextDep, session: SessionDep
) -> FlowRequestedOut:
    """Which workflows have an open request (for the builder's list)."""
    actor = await _requesting_actor(request, ctx, session, tenant)
    return FlowRequestedOut(
        workflows=await flow_requests.requested_workflows(session, actor.tenant),
        declined=[
            FlowDeclinedOut(
                workflow=d.workflow, closed_at=d.closed_at, reason=d.reason, expired=d.expired
            )
            for d in await flow_requests.declined_for(ctx, session, actor)
        ],
    )


@router.get("/flow-enable-requests", response_model=FlowEnableRequestsOut)
async def flow_enable_requests(
    request: Request, tenant: TenantQuery, ctx: ContextDep, session: SessionDep
) -> FlowEnableRequestsOut:
    """Open requests for platform and connector administrators (403 for everyone else)."""
    actor = await _requesting_actor(request, ctx, session, tenant)
    actor.require_role(*flow_requests.VIEWERS)
    return FlowEnableRequestsOut(
        items=[
            FlowEnableRequestOut(
                id=r.id,
                workflow=r.workflow,
                title=r.title,
                requested_by=r.requested_by,
                created_at=r.created_at,
            )
            for r in await flow_requests.open_enable_requests(session, actor)
        ]
    )


@router.post("/flow-enable-requests/{request_id}/decline", status_code=204)
async def decline_flow_enabling(  # noqa: PLR0913 - path, body and dependencies
    request_id: uuid.UUID,
    request: Request,
    tenant: TenantQuery,
    ctx: ContextDep,
    session: SessionDep,
    body: FlowDeclineIn | None = None,
) -> None:
    """Close an open request without a target (administrators; 404 when it is not open)."""
    actor = await _requesting_actor(request, ctx, session, tenant)
    await flow_requests.decline(
        ctx, session, actor, request_id, None if body is None else body.reason
    )


class RoleMappingDocument(BaseModel):
    """One approved mapping of IdP groups to platform roles."""

    name: str
    idp_groups: list[str]
    roles: list[str]
    qualification: str | None


class RoleMappingsDocument(BaseModel):
    """All approved role mappings of a tenant."""

    tenant: str
    mappings: list[RoleMappingDocument]


@router.get("/tenants/{tenant}/role-mappings", response_model=RoleMappingsDocument)
async def role_mappings(tenant: TenantPath, session: SessionDep) -> RoleMappingsDocument:
    """Approved (four-eyes) mappings the gateway applies when it builds the principal."""
    return RoleMappingsDocument(
        tenant=tenant,
        mappings=[
            RoleMappingDocument(
                name=d.name,
                idp_groups=list(d.spec.get("idp_groups", [])),
                roles=list(d.spec.get("roles", [])),
                qualification=d.spec.get("qualification"),
            )
            for d in await configdocs.list_documents(session, tenant, "role-mappings")
        ],
    )


@router.get("/tenants/{tenant}/inventory")
async def inventory(tenant: TenantPath, ctx: ContextDep, session: SessionDep) -> dict[str, Any]:
    """Studio's apps as ``papaia.inventory/1`` for the manager's inventory (GV-17).

    Read from the registry on every call; no content, only the fields of the
    kit schema, against which the document is validated before it is sent.
    """
    return await inventory_records.inventory(session, tenant, ctx.clock().date())


class BuilderClientDocument(BaseModel):
    """A registered builder client (ADR-0008: its data ceiling never exceeds ``internal``)."""

    client_id: str
    name: str
    class_ceiling: Literal["public", "internal"]
    enabled: bool


class BuilderClientsDocument(BaseModel):
    """Builder client registrations of a tenant, also those switched off."""

    tenant: str
    clients: list[BuilderClientDocument]


@router.get("/tenants/{tenant}/builder-clients", response_model=BuilderClientsDocument)
async def builder_clients(tenant: TenantPath, session: SessionDep) -> BuilderClientsDocument:
    """Registered builder clients in force, those switched off included (ADR-0099).

    Every row says whether it is ``enabled``: the gateway must tell "switched off"
    from "not registered", because the built-in client works without a registration.

    A separate document rather than a policy-bundle member: the bundle model is
    closed (``extra=forbid``) on the gateway side, and this registry changes
    on a different rhythm than data policy.
    """
    return BuilderClientsDocument(
        tenant=tenant,
        clients=[
            BuilderClientDocument(
                client_id=d.name,
                name=str(d.spec.get("name", d.name)),
                # ADR-0008 caps the ceiling; anything else stored degrades to internal.
                class_ceiling="public" if d.spec.get("class_ceiling") == "public" else "internal",
                enabled=bool(d.spec.get("enabled", True)),
            )
            for d in await configdocs.list_documents(session, tenant, "builder-clients")
        ],
    )


class PreviewDocument(BaseModel):
    """A builder preview for the gateway (served against demo data only)."""

    tenant: str
    preview_id: uuid.UUID
    app_id: uuid.UUID
    draft: str
    commit: str
    digest: str
    manifest: dict[str, Any]
    created_by: str
    expires_at: datetime
    demo_data_only: Literal[True]


@router.get("/tenants/{tenant}/previews/{preview_id}", response_model=PreviewDocument)
async def preview_document(
    tenant: TenantPath, preview_id: uuid.UUID, ctx: ContextDep, session: SessionDep
) -> PreviewDocument:
    """An unexpired preview; only its creator may open it (the gateway checks ``created_by``)."""
    row = (
        await session.execute(
            select(Preview).where(Preview.tenant_id == tenant, Preview.id == preview_id)
        )
    ).scalar_one_or_none()
    if row is None or row.expires_at <= ctx.clock():
        raise not_found("preview")
    return PreviewDocument(
        tenant=tenant,
        preview_id=row.id,
        app_id=row.app_id,
        draft=row.draft,
        commit=row.commit_sha,
        digest=row.digest,
        manifest=dict(row.manifest),
        created_by=row.created_by,
        expires_at=row.expires_at,
        demo_data_only=True,
    )


class LaunchVerifyIn(BaseModel):
    """The signed fields of a launch descriptor."""

    model_config = ConfigDict(extra="forbid")

    tenant: Annotated[str, Field(pattern=TENANT_PATTERN)]
    sub: Annotated[str, Field(min_length=1, max_length=255)]
    app_id: uuid.UUID
    release_id: uuid.UUID
    digest: Annotated[str, Field(max_length=128)]
    granted_scopes: list[Annotated[str, Field(max_length=300)]] = Field(max_length=512)
    expires_at: datetime
    signature: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class LaunchVerifyOut(BaseModel):
    """Whether a descriptor is genuine and still valid."""

    valid: bool
    reason: Literal["ok", "bad_signature", "expired"]


@router.post("/launch-descriptors:verify", response_model=LaunchVerifyOut)
async def verify_launch(body: LaunchVerifyIn, ctx: ContextDep) -> LaunchVerifyOut:
    """Check a launch descriptor's signature and expiry (ADR-0023)."""
    expected = launch_signature(
        ctx,
        {
            "tenant": body.tenant,
            "sub": body.sub,
            "app_id": str(body.app_id),
            "release_id": str(body.release_id),
            "digest": body.digest,
            "granted_scopes": sorted(body.granted_scopes),
            "expires_at": body.expires_at.isoformat(),
        },
    )
    if not hmac.compare_digest(expected, body.signature):
        return LaunchVerifyOut(valid=False, reason="bad_signature")
    if body.expires_at <= ctx.clock():
        return LaunchVerifyOut(valid=False, reason="expired")
    return LaunchVerifyOut(valid=True, reason="ok")
