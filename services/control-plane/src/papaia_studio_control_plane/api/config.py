"""``/api/v1/config``: configuration as code with server-side dry run and diff (ADR-0023).

``PUT /config/{collection}/{name}[?dry_run=true]`` takes one document (the
``spec`` of an ``apiVersion``/``kind``/``metadata``/``spec`` envelope),
validates it with the same model as the typed route, compares its canonical
form with the canonical form of what is in force and answers with a unified
YAML diff:

* ``unchanged``: nothing written, no trail event (idempotent);
* ``dry_run``: the diff of what would change, nothing written;
* ``applied``: written through the typed route's own function (same checks,
  same trail event) or, for document collections, stored and trailed as
  ``config.applied``;
* ``pending_confirmation`` (HTTP 202): collections that grant power wait for
  an approval (``POST /config-changes/{id}:approve``); presets become a
  proposed policy version approved under ``/policies``. Whether the proposer
  may approve follows the platform four-eyes setting (ADR-0106).

``DELETE /config/clearances/{name}`` proposes removing a clearance: it stays
in force until the removal is approved (HTTP 202, ``pending_confirmation``).
Sources of app catalogs (``app-catalogs``) are removed the same way.

Collections and who may apply them:

====================  =====================  ===========================================
collection            stored in              approval
====================  =====================  ===========================================
connectors            connectors table       yes, for protection-relevant fields (ADR-0030)
data-sources          data_sources table     yes, for protection-relevant fields
views                 data_views table       yes, for protection-relevant fields
llm-models            llm_models table       yes, for protection-relevant fields
presets               policy versions        yes (policy approval)
role-mappings         config documents       yes
builder-clients       config documents       yes, when the client may do more afterwards;
                                             switching off, lowering and renaming apply
                                             at once (ADR-0099)
egress-targets        config documents       yes
clearances            config documents       yes
qualification-courses config documents       no
approval-rules        config documents       while four eyes are on, and always from the
                                             command line (ADR-0109; name ``default``)
tenant-settings       config documents       yes, when links, budgets or the anomaly
                                             response get weaker (name ``default``)
app-catalogs          config documents       yes (ADR-0116); removable like clearances
====================  =====================  ===========================================
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import yaml
from fastapi import APIRouter, Path, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.api import catalog as catalog_api
from papaia_studio_control_plane.api.schemas import (
    ConnectorIn,
    DataSourceIn,
    Input,
    LlmModelIn,
    ViewIn,
)
from papaia_studio_control_plane.api.schemas_admin import (
    ApplyResultOut,
    ConfigChangeOut,
    ConfigDecisionIn,
    ConfigDocumentOut,
)
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found, unprocessable
from papaia_studio_control_plane.models import (
    ConfigChange,
    Connector,
    DataSource,
    DataView,
    LlmModel,
)
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import (
    app_catalog,
    approval_rules,
    branding_changes,
    configdocs,
    flow_requests,
    four_eyes,
    platform_sources,
    policies,
)
from papaia_studio_control_plane.services.qualifications import COURSES_COLLECTION, QuizModule
from papaia_studio_control_plane.services.reporting import display_names
from papaia_studio_control_plane.services.tenant_settings import (
    SETTINGS_COLLECTION,
    SETTINGS_NAME,
    TenantSettings,
    load_tenant_settings,
    weakens_protection,
)
from papaia_studio_core.approvals import ApprovalRules
from papaia_studio_core.channels import RESERVED_BUILDER_CLIENTS
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.presets import PresetError, parse_preset

router = APIRouter(prefix="/config", tags=["config"])

Collection = Literal[
    "connectors",
    "data-sources",
    "views",
    "llm-models",
    "presets",
    "role-mappings",
    "builder-clients",
    "egress-targets",
    "clearances",
    "qualification-courses",
    "tenant-settings",
    "approval-rules",
    "app-catalogs",
]
DocName = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$")]


class ConfigDocumentIn(Input):
    """A configuration document; ``spec`` is required, the envelope fields are optional."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    api_version: str | None = Field(default=None, alias="apiVersion", max_length=64)
    kind: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] | None = None
    spec: dict[str, Any]


# -- document specs ----------------------------------------------------------------------------

_PLATFORM_ROLES = tuple(r.value for r in Role)


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RoleMappingSpec(_Spec):
    """IdP groups whose members receive platform roles (and optionally a qualification)."""

    idp_groups: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        min_length=1, max_length=64
    )
    roles: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=32
    )
    qualification: Annotated[str, Field(pattern=r"^Q[0-4]$")] | None = None


class BuilderClientSpec(_Spec):
    """An external builder client (ADR-0008, ADR-0099): never above ``internal``.

    The document's name is the OAuth client id the program signs in with.
    """

    name: Annotated[str, Field(min_length=1, max_length=120)]
    class_ceiling: Literal["public", "internal"] = "internal"
    enabled: bool = True


class EgressTargetSpec(_Spec):
    """An allowlisted egress target (gateway ``EgressTargetConfig``)."""

    channel: Literal["workflow", "mail", "web_search", "flow"]
    target: Annotated[str, Field(min_length=1, max_length=255)]
    #: ``https`` for webhooks; a ``flow`` target may name the internal Flow API over ``http``.
    url: Annotated[str, Field(pattern=r"^https?://\S+$", max_length=2000)] | None = None
    max_class: Annotated[str, Field(max_length=32)] | None = None
    audience_groups: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        default_factory=list, max_length=64
    )
    #: Fixed recipients of a mail target (S12); apps never choose addresses.
    recipients: list[
        Annotated[str, Field(pattern=r"^[^@\s<>,;\"]{1,64}@[A-Za-z0-9.-]{1,253}$")]
    ] = Field(default_factory=list, max_length=50)
    max_per_hour: Annotated[int, Field(ge=1, le=500)] | None = None
    #: ``flow`` targets (ADR-0071): the connector whose token exchange reaches Flow as the
    #: person, the Flow workflow, and whether apps start runs or send one named signal.
    connector: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")] | None = None
    workflow: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")] | None = None
    mode: Literal["start", "signal"] | None = None
    signal: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")] | None = None


_FLOW_ONLY = ("connector", "workflow", "mode", "signal")


def _check_flow_target(spec: dict[str, Any]) -> None:
    """A Flow target names workflow and mode, and address and connector together or neither."""
    if spec["channel"] != "flow":
        if any(spec.get(k) for k in _FLOW_ONLY):
            raise unprocessable("egress_flow_fields", "Only flow targets name a workflow.")
        if spec.get("url") and not str(spec["url"]).startswith("https://"):
            raise unprocessable("egress_url_https", "Webhook targets need an https URL.")
        return
    # Without address and connector the gateway uses the platform's Flow (ADR-0092);
    # one of the two alone would leave open where the person's token goes.
    own = ("url", "connector") if spec.get("url") or spec.get("connector") else ()
    missing = [k for k in (*own, "workflow", "mode") if not spec.get(k)]
    if missing:
        raise unprocessable("egress_flow_incomplete", "A flow target needs " + ", ".join(missing))
    if (spec["mode"] == "signal") != bool(spec.get("signal")):
        raise unprocessable(
            "egress_flow_signal", "Signal targets name exactly one signal; start targets none."
        )


async def _check_egress_target(
    ctx: AppContext, session: AsyncSession, tenant: str, spec: dict[str, Any]
) -> None:
    """Mail floors of S12: fixed recipients, no special data, external recipients capped."""
    _check_flow_target(spec)
    if spec["channel"] != "mail":
        if spec.get("recipients"):
            raise unprocessable(
                "egress_recipients_not_allowed", "Only mail targets have recipients."
            )
        return
    if not spec.get("recipients"):
        raise unprocessable("egress_recipients_required", "Mail targets need fixed recipients.")
    if spec.get("url"):
        raise unprocessable("egress_url_not_allowed", "Mail targets have no URL.")
    preset = await policies.active_preset(ctx, session, tenant)
    wanted = parse_data_class(spec.get("max_class") or preset.egress_max_class.value)
    if wanted >= DataClass.SPECIAL:
        raise unprocessable("egress_class_exceeds_mail_max", "Special categories never go to mail.")
    domains = set((await load_tenant_settings(session, tenant)).internal_mail_domains)
    external = [r for r in spec["recipients"] if r.rsplit("@", 1)[1].lower() not in domains]
    if external and wanted > preset.mail_external_max_class:
        raise unprocessable(
            "egress_class_exceeds_mail_max",
            "Recipients outside the organisation's mail domains may receive at most "
            f"{preset.mail_external_max_class.value} data.",
        )


class ClearanceSpec(_Spec):
    """Members of ``groups`` may see data up to ``max_class`` (IFC clearance)."""

    groups: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        min_length=1, max_length=64
    )
    max_class: Annotated[str, Field(min_length=1, max_length=32)]

    @field_validator("max_class")
    @classmethod
    def _known_class(cls, value: str) -> str:
        # An unknown class would be read by the gateway in a way nobody chose.
        if value not in {member.value for member in DataClass}:
            raise ValueError(f"unknown data class: {value}")
        return value


class PresetSpec(_Spec):
    """A preset as YAML text (proposed as a policy version)."""

    content: Annotated[str, Field(min_length=1, max_length=200_000)]


# -- collection adapters -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Typed:
    """A collection backed by its own table and typed route."""

    model: type[Input]
    key: str
    current: Callable[[AsyncSession, str, str], Awaitable[dict[str, Any] | None]]
    apply: Callable[..., Awaitable[Any]]
    readers: tuple[Role, ...]


_CATALOG_ADMINS = (Role.CONNECTOR_ADMIN, Role.PLATFORM_ADMIN)
_TYPED: dict[str, _Typed] = {
    "connectors": _Typed(
        ConnectorIn,
        "name",
        catalog_api.current_connector,
        catalog_api.apply_connector,
        _CATALOG_ADMINS,
    ),
    "data-sources": _Typed(
        DataSourceIn,
        "name",
        catalog_api.current_source,
        catalog_api.apply_source,
        _CATALOG_ADMINS,
    ),
    "views": _Typed(
        ViewIn, "name", catalog_api.current_view, catalog_api.apply_view, _CATALOG_ADMINS
    ),
    "llm-models": _Typed(
        LlmModelIn,
        "alias",
        catalog_api.current_model,
        catalog_api.apply_model,
        (Role.PLATFORM_ADMIN,),
    ),
}

BUILDER_CLIENTS = "builder-clients"

#: Document collections: spec model and whether a change must be approved.
_DOCUMENTS: dict[str, tuple[type[BaseModel], bool]] = {
    "role-mappings": (RoleMappingSpec, True),
    BUILDER_CLIENTS: (BuilderClientSpec, True),
    "egress-targets": (EgressTargetSpec, True),
    "clearances": (ClearanceSpec, True),
    COURSES_COLLECTION: (QuizModule, False),
    SETTINGS_COLLECTION: (TenantSettings, False),
    approval_rules.COLLECTION: (ApprovalRules, True),
    # A catalog source decides which code people can take over (ADR-0116).
    app_catalog.COLLECTION: (app_catalog.AppCatalogSourceSpec, True),
}


def _normalize(model: type[BaseModel], spec: Mapping[str, Any]) -> dict[str, Any]:
    try:
        return model.model_validate(dict(spec)).model_dump(mode="json", exclude_none=True)
    except ValidationError as exc:
        raise unprocessable(
            "invalid_document",
            "The document does not match the collection schema.",
            errors=[
                {"loc": [str(p) for p in e["loc"]], "msg": e["msg"]}
                for e in exc.errors(include_url=False, include_context=False)
            ],
        ) from exc


def _check_name(body: ConfigDocumentIn, name: str) -> None:
    meta_name = (body.metadata or {}).get("name")
    if meta_name is not None and meta_name != name:
        raise unprocessable("name_mismatch", "metadata.name must match the path.")


def _result(
    response: Response,
    collection: str,
    name: str,
    result: Literal["applied", "unchanged", "dry_run", "pending_confirmation"],
    diff: str,
    change_id: uuid.UUID | None = None,
) -> ApplyResultOut:
    if result == "pending_confirmation":
        response.status_code = status.HTTP_202_ACCEPTED
    return ApplyResultOut(
        collection=collection,
        name=name,
        status=result,
        changed=bool(diff),
        diff=diff,
        change_id=change_id,
    )


def _validate_roles(spec: dict[str, Any]) -> None:
    unknown = sorted(set(spec.get("roles", [])) - set(_PLATFORM_ROLES))
    if unknown:
        raise unprocessable("unknown_role", f"Unknown platform roles: {', '.join(unknown)}.")


def _check_document_name(collection: str, name: str) -> None:
    if collection == SETTINGS_COLLECTION and name != SETTINGS_NAME:
        raise unprocessable("invalid_name", "Tenant settings have the single name 'default'.")
    if collection == approval_rules.COLLECTION and name != approval_rules.NAME:
        raise unprocessable("invalid_name", "Approval rules have the single name 'default'.")
    if collection == BUILDER_CLIENTS and name in RESERVED_BUILDER_CLIENTS:
        raise unprocessable(
            "builder_client_reserved", "This name belongs to a program of the platform itself."
        )


def _needs_second_person(  # noqa: PLR0913 - what is changed, and from where
    ctx: AppContext,
    actor: Actor,
    collection: str,
    name: str,
    stored: Mapping[str, Any] | None,
    new: Mapping[str, Any],
) -> bool:
    """Whether this change of a document waits for an approval."""
    if collection == approval_rules.COLLECTION:
        # The command line has no step-up sign-in: there a change is always
        # proposed, and approved in the console (by the same person, if she may).
        return actor.claims.channel == "cli" or four_eyes.current(ctx.settings).required
    if collection == SETTINGS_COLLECTION:
        return weakens_protection(
            TenantSettings.model_validate(stored or {}), TenantSettings.model_validate(new)
        )
    if collection == BUILDER_CLIENTS:
        return configdocs.widens_builder_client(name, stored, new)
    return _DOCUMENTS[collection][1]


@router.put(
    "/{collection}/{name}",
    response_model=ApplyResultOut,
    responses={202: {"model": ApplyResultOut, "description": "The change waits for an approval."}},
)
async def apply_document(  # noqa: PLR0911, PLR0912, PLR0913, PLR0915 - one outcome per branch; path, query, body
    collection: Collection,
    name: DocName,
    body: ConfigDocumentIn,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    dry_run: Annotated[bool, Query()] = False,
) -> ApplyResultOut:
    """Apply one document (see the module documentation for the outcomes)."""
    _check_name(body, name)
    if "$remove" in body.spec:
        # The removal marker is written only by DELETE, never by a document.
        raise unprocessable("reserved_key", "The key $remove is reserved for removals.")
    if collection in _TYPED:
        typed = _TYPED[collection]
        actor.require_role(*typed.readers)
        spec = {**body.spec, typed.key: name}
        new = _normalize(typed.model, spec)
        current_raw = await typed.current(session, actor.tenant, name)
        current = (
            catalog_api.canonical_spec(typed.model, current_raw)
            if current_raw is not None
            else None
        )
        diff = configdocs.unified_diff(collection, name, current, new)
        if not diff:
            return _result(response, collection, name, "unchanged", "")
        if dry_run:
            return _result(response, collection, name, "dry_run", diff)
        applied = await typed.apply(name, typed.model.model_validate(spec), ctx, session, actor)
        pending = getattr(applied, "pending_change_id", None)
        if pending is not None:
            # Protection-relevant change: waits for an approval (ADR-0030).
            return _result(response, collection, name, "pending_confirmation", diff, pending)
        return _result(response, collection, name, "applied", diff)
    if collection == "presets":
        actor.require_role(Role.PLATFORM_ADMIN)
        content = _normalize(PresetSpec, body.spec)["content"]
        try:
            proposed = parse_preset(content)
        except PresetError as exc:
            raise unprocessable("invalid_preset", str(exc)[:2000]) from exc
        if proposed.name != name:
            raise unprocessable("name_mismatch", "The preset name must match the path.")
        active = await policies.active_preset(ctx, session, actor.tenant)
        diff = configdocs.unified_diff(
            collection, name, active.model_dump(mode="json"), proposed.model_dump(mode="json")
        )
        if not diff:
            return _result(response, collection, name, "unchanged", "")
        if dry_run:
            return _result(response, collection, name, "dry_run", diff)
        row = await policies.propose(ctx, session, actor, content)
        return _result(response, collection, name, "pending_confirmation", diff, row.id)
    model = _DOCUMENTS[collection][0]
    actor.require_role(Role.PLATFORM_ADMIN)
    _check_document_name(collection, name)
    spec = body.spec
    if collection == COURSES_COLLECTION:
        spec = {**spec, "id": name}
    new = _normalize(model, spec)
    if collection == "role-mappings":
        _validate_roles(new)
    if collection == "egress-targets":
        await _check_egress_target(ctx, session, actor.tenant, new)
    stored = await configdocs.get_document(session, actor.tenant, collection, name)
    if collection == approval_rules.COLLECTION:
        new = await approval_rules.prepare(
            ctx, session, actor.tenant, new, stored.spec if stored else None
        )
    diff = configdocs.unified_diff(collection, name, stored.spec if stored else None, new)
    if not diff:
        return _result(response, collection, name, "unchanged", "")
    if dry_run:
        return _result(response, collection, name, "dry_run", diff)
    if _needs_second_person(ctx, actor, collection, name, stored.spec if stored else None, new):
        change = await configdocs.propose_change(ctx, session, actor, collection, name, new, diff)
        return _result(response, collection, name, "pending_confirmation", diff, change.id)
    if collection in {BUILDER_CLIENTS, approval_rules.COLLECTION}:
        # A change still waiting would undo this one when someone approves it later.
        await configdocs.supersede_pending(ctx, session, actor.tenant, collection, name)
    await configdocs.store_document(ctx, session, actor.tenant, collection, name, new, actor.sub)
    return _result(response, collection, name, "applied", diff)


#: Document collections whose documents can be removed through the API (always with an
#: approval: removing the last clearance switches the gateways to clearances derived
#: from the catalog, which can let more people see more).
_REMOVABLE: frozenset[str] = configdocs.REMOVABLE


@router.delete(
    "/{collection}/{name}",
    response_model=ApplyResultOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={202: {"model": ApplyResultOut, "description": "The removal waits for an approval."}},
)
async def remove_document(
    collection: Collection,
    name: DocName,
    response: Response,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ApplyResultOut:
    """Propose removing one document; it stays in force until another administrator approves.

    Only collections in :data:`_REMOVABLE` (``clearances``); the change is decided under
    ``/config-changes`` like any other and follows the platform four-eyes setting.
    """
    actor.require_role(Role.PLATFORM_ADMIN)
    if collection not in _REMOVABLE:
        raise unprocessable(
            "removal_not_supported", "Documents of this collection cannot be removed here."
        )
    stored = await configdocs.get_document(session, actor.tenant, collection, name)
    if stored is None:
        raise not_found("configuration document")
    change = await configdocs.propose_removal(ctx, session, actor, stored)
    return _result(response, collection, name, "pending_confirmation", change.diff, change.id)


@router.get("/{collection}", response_model=list[ConfigDocumentOut])
async def export_collection(
    collection: Collection, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[ConfigDocumentOut]:
    """Documents of a collection as they are in force (canonical specs, for export)."""
    if collection in _TYPED:
        typed = _TYPED[collection]
        actor.require_role(*typed.readers)
        table = {
            "connectors": (Connector.tenant_id, Connector.name, Connector.state),
            "data-sources": (DataSource.tenant_id, DataSource.name, DataSource.state),
            "views": (DataView.tenant_id, DataView.name, None),
            "llm-models": (LlmModel.tenant_id, LlmModel.alias, LlmModel.state),
        }[collection]
        query = select(table[1]).where(table[0] == actor.tenant).order_by(table[1])
        if table[2] is not None:
            # Export what is in force: creations waiting for approval are not.
            query = query.where(table[2] == "active")
        names = (await session.execute(query)).scalars()
        items: list[ConfigDocumentOut] = []
        for item in names:
            raw = await typed.current(session, actor.tenant, str(item))
            if raw is None:  # pragma: no cover - read in the same transaction
                continue
            spec = catalog_api.canonical_spec(typed.model, raw)
            items.append(
                ConfigDocumentOut(
                    collection=collection,
                    name=str(item),
                    spec=spec,
                    version=None,
                    content_hash=configdocs.canonical_hash(spec),
                    updated_at=None,
                )
            )
        return items
    actor.require_role(Role.PLATFORM_ADMIN)
    if collection == "presets":
        active = await policies.active_preset(ctx, session, actor.tenant)
        version = await policies.active_preset_version(session, actor.tenant)
        content = yaml.safe_dump(active.model_dump(mode="json"), sort_keys=True)
        return [
            ConfigDocumentOut(
                collection=collection,
                name=active.name,
                spec={"content": content},
                version=version.version if version is not None else None,
                content_hash=configdocs.canonical_hash({"content": content}),
                updated_at=version.decided_at if version is not None else None,
            )
        ]
    return [
        ConfigDocumentOut(
            collection=collection,
            name=d.name,
            spec=dict(d.spec),
            version=d.version,
            content_hash=d.content_hash,
            updated_at=d.updated_at,
        )
        for d in await configdocs.list_documents(session, actor.tenant, collection)
    ]


changes_router = APIRouter(prefix="/config-changes", tags=["config"])


def _change_out(
    row: ConfigChange, actor: Actor, names: Mapping[str, str] | None = None
) -> ConfigChangeOut:
    names = names or {}
    return ConfigChangeOut(
        proposed_by_name=names.get(row.proposed_by),
        decided_by_name=None if row.decided_by is None else names.get(row.decided_by),
        decision_reason=row.decision_reason,
        id=row.id,
        collection=row.collection,
        name=row.name,
        diff=row.diff,
        status=row.status,
        proposed_at=row.created_at,
        decided_at=row.decided_at,
        is_own=row.proposed_by == actor.sub,
        removal=configdocs.is_removal(row.spec),
        waiting_for=platform_sources.approval_state(row)
        if row.status == "pending" and row.approvals
        else [],
    )


#: Who sees pending changes: platform administrators, plus data owners and
#: connector administrators for the catalog changes they approve or propose.
_CHANGE_READERS = (Role.PLATFORM_ADMIN, *catalog_api.CATALOG_APPROVERS, Role.CONNECTOR_ADMIN)


@changes_router.get("", response_model=Page[ConfigChangeOut])
async def list_changes(
    session: SessionDep,
    actor: ActorDep,
    page: PageDep,
    pending: bool = Query(True, description="Only changes waiting for a decision"),
    collection: Annotated[
        Collection | None, Query(description="Only changes of this collection")
    ] = None,
) -> Page[ConfigChangeOut]:
    """Configuration changes that wait for (or received) a decision."""
    actor.require_role(*_CHANGE_READERS)
    query = select(ConfigChange).where(ConfigChange.tenant_id == actor.tenant)
    if collection is not None:
        query = query.where(ConfigChange.collection == collection)
    if not actor.has_role(Role.PLATFORM_ADMIN):
        query = query.where(ConfigChange.collection.in_(list(catalog_api.APPLIERS)))
    if pending:
        query = query.where(ConfigChange.status == "pending")
    rows, token = await paginate(session, query, ConfigChange.created_at, ConfigChange.id, page)
    names = await display_names(
        session, actor.tenant, [s for r in rows for s in (r.proposed_by, r.decided_by) if s]
    )
    return Page[ConfigChangeOut](
        items=[_change_out(r, actor, names) for r in rows], next_page_token=token
    )


async def _require_decider(session: SessionDep, actor: Actor, change_id: uuid.UUID) -> None:
    """Catalog changes may be decided by data owners too; everything else by platform admins."""
    collection = (
        await session.execute(
            select(ConfigChange.collection).where(
                ConfigChange.tenant_id == actor.tenant, ConfigChange.id == change_id
            )
        )
    ).scalar_one_or_none()
    if collection in catalog_api.APPLIERS:
        actor.require_role(*catalog_api.CATALOG_APPROVERS)
    else:
        actor.require_role(Role.PLATFORM_ADMIN)


async def _data_owner_of(session: SessionDep, actor: Actor, change_id: uuid.UUID) -> str | None:
    """Data owner a pending connector change needs (ADR-0070), if any."""
    change = (
        await session.execute(
            select(ConfigChange).where(
                ConfigChange.tenant_id == actor.tenant, ConfigChange.id == change_id
            )
        )
    ).scalar_one_or_none()
    if change is None or change.status != "pending":
        return None
    return await platform_sources.required_owner(session, actor.tenant, change)


def _typed_applier(ctx: AppContext, session: SessionDep, actor: Actor) -> Any:
    async def apply(row: ConfigChange) -> None:
        applier = catalog_api.APPLIERS.get(row.collection)
        if applier is None:  # pragma: no cover - only called for catalog collections
            raise unprocessable("invalid_document", "Not a catalog collection.")
        typed = _TYPED[row.collection]
        await applier(
            row.name, typed.model.model_validate(dict(row.spec)), ctx, session, actor, approved=True
        )

    return apply


def _applier(ctx: AppContext, session: SessionDep, actor: Actor, collection: str | None) -> Any:
    """Typed collections apply through their route; documents are stored by configdocs."""
    if collection in catalog_api.APPLIERS:
        return _typed_applier(ctx, session, actor)
    if collection == branding_changes.COLLECTION:

        async def apply(row: ConfigChange) -> None:
            await branding_changes.apply_change(ctx, session, actor, row)

        return apply
    return None


@changes_router.post("/{change_id}:approve", response_model=ConfigChangeOut)
async def approve_change(
    change_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    response: Response,
    body: ConfigDecisionIn | None = None,
) -> ConfigChangeOut:
    """Apply the change (catalog changes: platform admin or data owner).

    A connector change that names a data owner needs two approvals (ADR-0070):
    a catalog approver and that data owner. The first one is recorded (HTTP
    202); the second applies the change.

    Every change follows the platform four-eyes setting (Fidonis/papaia#808):
    while it is on (always in ``kritis``) the approvers are people other than
    the proposer and two approvals come from two people; while it is off the
    proposer may approve her own change and one person may give both
    approvals; the trail flags it ``selbstfreigabe``.
    """
    reason = body.reason if body is not None else None
    waiting = (
        await session.execute(
            select(ConfigChange.collection, ConfigChange.name).where(
                ConfigChange.tenant_id == actor.tenant, ConfigChange.id == change_id
            )
        )
    ).one_or_none()
    collection = waiting.collection if waiting is not None else None
    if waiting is not None and collection == BUILDER_CLIENTS:
        # Release 0.2 took proposals under names that are reserved now (ADR-0099).
        _check_document_name(collection, waiting.name)
    owner = await _data_owner_of(session, actor, change_id)
    if owner is not None:
        change, complete = await platform_sources.record_approval(
            ctx, session, actor, change_id, owner
        )
        if not complete:
            response.status_code = 202
            return _change_out(change, actor)
    else:
        await _require_decider(session, actor, change_id)
    row = await configdocs.decide_change(
        ctx,
        session,
        actor,
        change_id,
        approve=True,
        reason=reason,
        apply=_applier(ctx, session, actor, collection),
    )
    if row.collection == "egress-targets":
        # The target is in force now: requests to enable its workflow are answered.
        await flow_requests.close_fulfilled(ctx, session, actor.tenant, actor.sub, ctx.clock())
    return _change_out(row, actor)


@changes_router.post("/{change_id}:reject", response_model=ConfigChangeOut)
async def reject_change(
    change_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    body: ConfigDecisionIn | None = None,
) -> ConfigChangeOut:
    """Reject the change; a rejected creation removes its placeholder.

    The data owner a connector change waits for may reject it too. Same
    person rule as the approval (platform four-eyes setting).
    """
    owner = await _data_owner_of(session, actor, change_id)
    if owner is None or not platform_sources.owner_matches(owner, actor):
        await _require_decider(session, actor, change_id)
    reason = body.reason if body is not None else None
    row = await configdocs.decide_change(
        ctx, session, actor, change_id, approve=False, reason=reason
    )
    await catalog_api.discard_pending_creation(ctx, session, actor, row.collection, row.name)
    await branding_changes.discard_change(session, actor.tenant, row)
    return _change_out(row, actor)
