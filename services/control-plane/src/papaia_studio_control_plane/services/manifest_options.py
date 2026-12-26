"""What the signed-in author may choose from when editing a manifest (builder form).

The console's manifest form offers selects instead of free text for every
reference into the catalog: data views, connector tools, LLM aliases, egress
targets, export formats and teams. This module computes those lists for one
author. It writes nothing and decides nothing new: every entry carries the
result of the checks a release request runs anyway, so the form can say in
advance what the publish step would answer.

* **Disclosure.** Only entries whose ``required_groups`` the author holds are
  listed, exactly as the catalog listing shows them to non-administrators
  (QUA-06: never reveal resources the person cannot use). Administrators get
  the same, author-scoped list here: the form is about what *this* person may
  put into an app, not about the catalog.
* **Author ceiling.** For every listed scope the decision of
  :func:`papaia_studio_core.qualification.authorize_author_action` for
  ``request_scope`` is reported (the same check :func:`apps._authorize_publish`
  raises on), together with the qualification level it needs. Flow scopes
  (LLM, export, egress) carry no class of their own; the release request uses
  the class of the app's data, so the decision here is for the lowest class
  and the publish check with the app's real class stays authoritative.
* **Review tier.** :func:`papaia_studio_core.risk.scope_tier` gives the tier a
  scope implies on its own, which is what the form explains next to a choice
  ("this raises the review to tier H").
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import (
    Connector,
    ConnectorTool,
    DataView,
    LlmModel,
    Team,
    TeamMember,
)
from papaia_studio_control_plane.services import approval_rules, configdocs
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.approvals import ApprovalMode, ApprovalRules, tier_requirement
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import NAME_PATTERN, Access, EgressChannel, ExportFormat
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.qualification import (
    AuthorAction,
    authorize_author_action,
    qualification_status,
    required_level,
)
from papaia_studio_core.risk import RiskTier, scope_tier
from papaia_studio_core.scopes import Scope
from papaia_studio_core.write_actions import WriteAction, parse_write_actions

__all__ = ["ManifestOptions", "manifest_options", "technical_groups"]

_NAME = re.compile(NAME_PATTERN)
_EGRESS_CHANNELS = frozenset(c.value for c in EgressChannel)
_ACCESS_ORDER = tuple(Access)


@dataclass(slots=True)
class ManifestOptions:
    """Everything the manifest form offers to one author (wire shape in the API module)."""

    author: dict[str, Any] = field(default_factory=dict)
    teams: list[dict[str, Any]] = field(default_factory=list)
    views: list[dict[str, Any]] = field(default_factory=list)
    connectors: list[dict[str, Any]] = field(default_factory=list)
    llm_models: list[dict[str, Any]] = field(default_factory=list)
    export_formats: list[dict[str, Any]] = field(default_factory=list)
    egress_targets: list[dict[str, Any]] = field(default_factory=list)
    preset: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Author:
    """The facts every decision of one request uses."""

    principal: Principal
    catalog: CatalogView
    preset: Preset
    now: datetime

    def visible(self, required_groups: list[Any]) -> bool:
        """The catalog's disclosure rule for non-administrators (every required group held)."""
        return {str(g) for g in required_groups} <= set(self.principal.groups)

    def decide(self, scope: Scope, data_class: DataClass) -> dict[str, Any]:
        """Author ceiling for ``scope`` (as the release request checks it) and its tier."""
        action = AuthorAction.request_scope(scope, data_class)
        decision = authorize_author_action(
            self.principal, action, self.preset.author_context(self.now)
        )
        tier: RiskTier = scope_tier(scope, self.catalog, None)
        return {
            "allowed": decision.allow,
            "reason_code": decision.reason_code.value,
            "required_level": required_level(action).name,
            "tier": tier.value,
        }


def _argument_names(schema: dict[str, Any] | None) -> list[str]:
    props = (schema or {}).get("properties")
    return sorted(str(k) for k in props) if isinstance(props, dict) else []


_SCHEMA_TYPES = frozenset({"string", "integer", "number", "boolean", "array", "object"})
_MAX_ARGUMENTS = 64
_MAX_ENUM = 50
_MAX_TEXT = 300


def _compact_input_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Top-level arguments of a pinned input schema: type, enum, description,
    largest value, required.

    Only what a builder needs to call the tool correctly; nested schemas,
    defaults and examples are dropped (examples may hold real values).
    """
    props = (schema or {}).get("properties")
    if not isinstance(props, dict):
        return {"properties": {}, "required": []}
    out: dict[str, Any] = {}
    for name in sorted(props)[:_MAX_ARGUMENTS]:
        spec = props[name] if isinstance(props[name], dict) else {}
        kind = spec.get("type")
        entry: dict[str, Any] = {
            "type": kind if isinstance(kind, str) and kind in _SCHEMA_TYPES else None
        }
        enum = spec.get("enum")
        if isinstance(enum, list):
            entry["enum"] = [v for v in enum if isinstance(v, str | int | float)][:_MAX_ENUM]
        description = spec.get("description")
        if isinstance(description, str) and description:
            entry["description"] = description[:_MAX_TEXT]
        maximum = spec.get("maximum")
        if isinstance(maximum, int | float) and not isinstance(maximum, bool):
            entry["maximum"] = maximum
        out[str(name)] = entry
    required = (schema or {}).get("required")
    names = [str(r) for r in required if str(r) in out] if isinstance(required, list) else []
    return {"properties": out, "required": names}


def _view_columns(row: DataView) -> list[dict[str, Any]]:
    """Columns of a view with their type (``result_schema``) and class, when known."""
    definition = row.definition or {}
    raw_classes = definition.get("column_classes")
    column_classes = (
        {str(k): parse_data_class(v) for k, v in raw_classes.items()}
        if isinstance(raw_classes, dict)
        else {}
    )
    types: dict[str, str] = {}
    schema: Any = row.result_schema  # a column list in config-as-code, a mapping otherwise
    items = schema.get("columns") if isinstance(schema, dict) else schema
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and item.get("name"):
                types[str(item["name"])] = str(item.get("type") or "")
    elif isinstance(schema, dict):
        types = {str(k): str(v) for k, v in schema.items() if isinstance(v, str)}
    names = [str(c) for c in definition.get("columns") or []] or list(types)
    file_view = definition.get("file_view")
    if not names and isinstance(file_view, dict):
        names = [str(c) for c in file_view.get("columns") or []]
    return [
        {
            "name": name,
            "type": types.get(name) or None,
            "data_class": column_classes[name].value if name in column_classes else None,
        }
        for name in names
    ]


async def technical_groups(
    ctx: AppContext, session: AsyncSession, tenant: str
) -> tuple[re.Pattern[str] | None, frozenset[str]]:
    """Groups that are not teams: the qualification pattern and role-mapping groups.

    A qualification group (``papaia-studio-q3``) or a group that only grants a
    platform role (``tooling-reviewers``) is an access mechanism, not an
    organisational unit; offering it as an app's team would make the app
    visible to everyone at that level or with that role.
    """
    raw = ctx.settings.qualification_group_pattern
    pattern = re.compile(raw) if raw else None
    mapped = {
        str(group)
        for document in await configdocs.list_documents(session, tenant, "role-mappings")
        for group in (document.spec or {}).get("idp_groups", [])
    }
    return pattern, frozenset(mapped)


async def _teams(
    ctx: AppContext, session: AsyncSession, principal: Principal
) -> list[dict[str, Any]]:
    """Teams the author belongs to: by IdP group of the same name or by SCIM membership.

    Mirrors :func:`papaia_studio_control_plane.services.principals.is_team_member`,
    which decides whether the author may share with a team. Qualification and
    role groups are left out (:func:`technical_groups`), as are the ids and the
    technical groups of the platform's group list: a team is named by its name.
    SCIM teams carry their display name.
    """
    pattern, mapped = await technical_groups(ctx, session, principal.tenant)
    listed = ctx.groups.current()
    if listed is not None:
        ids = {group.id for group in listed.groups}
        bundles = {g.path.rpartition("/")[2] for g in listed.groups if g.technical}
        mapped |= ids | bundles

    def technical(name: str) -> bool:
        return name in mapped or (pattern is not None and pattern.fullmatch(name) is not None)

    member_of = select(TeamMember.team_id).where(
        TeamMember.tenant_id == principal.tenant, TeamMember.sub == principal.sub
    )
    rows = (
        await session.execute(
            select(Team.name, Team.display_name)
            .where(
                Team.tenant_id == principal.tenant,
                or_(Team.name.in_(sorted(principal.groups)), Team.id.in_(member_of)),
            )
            .order_by(Team.name)
        )
    ).all()
    teams = {name: display or name for name, display in rows if not technical(name)}
    for group in principal.groups:
        if _NAME.match(group) and group not in teams and not technical(group):
            teams[group] = group
    return [{"name": name, "display_name": teams[name]} for name in sorted(teams)]


async def _views(session: AsyncSession, who: _Author) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(DataView)
            .where(DataView.tenant_id == who.principal.tenant, DataView.enabled.is_(True))
            .order_by(DataView.name)
        )
    ).scalars()
    result: list[dict[str, Any]] = []
    for row in rows:
        entry = who.catalog.views.get(row.name)
        if entry is None or not who.visible(row.required_groups):
            continue
        if not entry.permits(who.principal.groups):
            continue
        params = row.params or {}
        result.append(
            {
                "name": row.name,
                "purpose": row.purpose,
                "data_class": entry.data_class.value,
                "aggregating": entry.aggregating,
                "identity_mode": entry.identity_mode.value,
                "columns": _view_columns(row),
                "params": [
                    {
                        "name": str(name),
                        "type": str((spec or {}).get("type") or "string"),
                        "required": bool((spec or {}).get("required", False)),
                        "enum": list((spec or {}).get("enum") or []),
                    }
                    for name, spec in sorted(params.items())
                ],
                "works_council": entry.data_class is DataClass.EMPLOYEE
                and who.preset.works_council_enabled,
                "decision": who.decide(Scope.view(row.name), entry.data_class),
            }
        )
    return result


def _write_actions(config: dict[str, Any] | None) -> dict[str, WriteAction]:
    """Declarations stored with the connector (validated when it was written)."""
    return parse_write_actions((config or {}).get("write_actions"))


_MAX_LISTS = 8
_MAX_PATH_DEPTH = 2
_FORMATS = {"date": "date", "date-time": "datetime"}


def _resolved(schema: Any, root: dict[str, Any]) -> dict[str, Any]:
    """``schema`` with a reference into ``$defs`` followed; anything else is an empty schema."""
    for _ in range(4):
        reference = schema.get("$ref") if isinstance(schema, dict) else None
        if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
            break
        defs = root.get("$defs")
        schema = defs.get(reference[len("#/$defs/") :]) if isinstance(defs, dict) else None
    return schema if isinstance(schema, dict) else {}


def _field_type(spec: dict[str, Any], root: dict[str, Any]) -> str | None:
    branches = [
        branch
        for branch in (_resolved(b, root) for b in spec.get("anyOf") or [spec])
        if branch.get("type") != "null"
    ]
    kinds = {branch.get("type") for branch in branches}
    # Decimals travel as text next to numbers to keep their precision.
    if kinds and kinds <= {"number", "integer", "string"} and kinds & {"number", "integer"}:
        return "number"
    if kinds == {"boolean"}:
        return "boolean"
    if kinds == {"string"}:
        formats = {branch.get("format") for branch in branches}
        return _FORMATS.get(str(next(iter(formats))), "text") if len(formats) == 1 else "text"
    return None


def _output_lists(schema: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Where a pinned output schema holds lists of entries, and the fields of an entry.

    The builder offers these fields to choose from and finds the list by the
    path, so nobody has to know the names a connector uses.
    """
    root = schema or {}
    found: list[dict[str, Any]] = []

    def walk(node: Any, path: tuple[str, ...]) -> None:
        spec = _resolved(node, root)
        entry = _resolved(spec.get("items"), root)
        properties = entry.get("properties")
        if spec.get("type") == "array" and isinstance(properties, dict):
            fields = []
            for name, raw in sorted(properties.items())[:_MAX_ARGUMENTS]:
                resolved = _resolved(raw, root)
                field_out: dict[str, Any] = {"name": name, "type": _field_type(resolved, root)}
                enum = resolved.get("enum")
                if isinstance(enum, list) and 0 < len(enum) <= _MAX_ENUM:
                    field_out["options"] = [str(value) for value in enum]
                fields.append(field_out)
            found.append({"path": ".".join(path), "fields": fields})
            return
        inner = spec.get("properties")
        if isinstance(inner, dict) and len(path) < _MAX_PATH_DEPTH:
            for name, child in sorted(inner.items()):
                walk(child, (*path, str(name)))

    walk(root, ())
    return found[:_MAX_LISTS]


async def _connectors(session: AsyncSession, who: _Author) -> list[dict[str, Any]]:
    tenant = who.principal.tenant
    rows = (
        await session.execute(
            select(Connector.id, Connector.name, Connector.config)
            .where(Connector.tenant_id == tenant, Connector.enabled.is_(True))
            .order_by(Connector.name)
        )
    ).all()
    result: list[dict[str, Any]] = []
    for connector_id, name, config in rows:
        known = who.catalog.connectors.get(name)
        if known is None:
            continue
        actions = _write_actions(config)
        tool_rows = (
            await session.execute(
                select(ConnectorTool)
                .where(
                    ConnectorTool.tenant_id == tenant, ConnectorTool.connector_id == connector_id
                )
                .order_by(ConnectorTool.name)
            )
        ).scalars()
        tools: list[dict[str, Any]] = []
        for tool in tool_rows:
            entry = known.tools.get(tool.name)
            if entry is None or not who.visible(tool.required_groups):
                continue
            if not entry.permits(who.principal.groups):
                continue
            modes = _ACCESS_ORDER[: _ACCESS_ORDER.index(entry.max_access) + 1]
            action = actions.get(tool.name)
            if action is not None:
                # A writing function is offered only once the administration
                # pinned it with the access its effect needs, and only in that
                # mode: deletes stay locked by default (STU-03-A5).
                if action.access not in modes:
                    continue
                modes = (action.access,)
            tools.append(
                {
                    "name": tool.name,
                    "description": tool.description or "",
                    "data_class": entry.data_class.value,
                    "max_access": entry.max_access.value,
                    "arguments": _argument_names(tool.input_schema),
                    "input_schema": _compact_input_schema(tool.input_schema),
                    "output_lists": _output_lists(tool.output_schema),
                    "access": [
                        {
                            "access": mode.value,
                            **who.decide(Scope.tool(name, tool.name, mode), entry.data_class),
                        }
                        for mode in modes
                    ],
                }
            )
        if tools:
            result.append({"name": name, "auth_mode": known.auth_mode.value, "tools": tools})
    return result


async def _models(session: AsyncSession, who: _Author) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(LlmModel.alias, LlmModel.required_groups, LlmModel.backends)
            .where(LlmModel.tenant_id == who.principal.tenant, LlmModel.enabled.is_(True))
            .order_by(LlmModel.alias)
        )
    ).all()
    result: list[dict[str, Any]] = []
    for alias, required_groups, backends in rows:
        entry = who.catalog.llm_models.get(alias)
        if entry is None or not who.visible(required_groups):
            continue
        if not entry.permits(who.principal.groups):
            continue
        result.append(
            {
                "alias": alias,
                "location": entry.location.value,
                "max_class": entry.max_class.value,
                # Document blocks can use only these (ADR-0103).
                "images": any(b.get("images") is True for b in backends),
                # LLM, export and egress scopes carry the class of the app's
                # data; the lowest class here, the publish check uses the real one.
                "decision": who.decide(Scope.llm(alias), DataClass.PUBLIC),
                "with_data": who.decide(Scope.llm(alias, with_data=True), DataClass.PUBLIC),
            }
        )
    return result


async def _egress_targets(session: AsyncSession, who: _Author) -> list[dict[str, Any]]:
    preset = who.preset
    result: list[dict[str, Any]] = []
    for document in await configdocs.list_documents(
        session, who.principal.tenant, "egress-targets"
    ):
        spec = document.spec or {}
        channel = str(spec.get("channel") or "")
        target = str(spec.get("target") or "")
        if channel not in _EGRESS_CHANNELS or not target:
            continue
        try:
            scope = Scope.egress(channel, target)
        except ValueError:
            continue
        cap = spec.get("max_class")
        max_class = parse_data_class(str(cap)) if cap else preset.egress_max_class
        # URLs and recipients stay with the administrator; only the name is needed.
        result.append(
            {
                "channel": channel,
                "target": target,
                "max_class": min(max_class, preset.egress_max_class).value,
                **who.decide(scope, DataClass.PUBLIC),
            }
        )
    return result


def _preset_facts(preset: Preset, rules: ApprovalRules | None) -> dict[str, Any]:
    wc = preset.works_council
    needed = {tier: tier_requirement(tier, preset, rules) for tier in RiskTier}
    return {
        "name": preset.name,
        "testgroup_max": preset.testgroup_max,
        "reach_review_threshold": preset.reach_review_threshold,
        "offline_max_class": preset.offline_max_class.value,
        "assistant_max_class": preset.assistant_max_class.value,
        "egress_max_class": preset.egress_max_class.value,
        "works_council_enabled": wc.enabled,
        "purpose_categories": {
            "allowed": list(wc.allowed),
            "case_by_case": list(wc.case_by_case),
            "forbidden": list(wc.forbidden),
        },
        "export_rules": {cls.value: preset.export_rule(cls).value for cls in DataClass.ordered()},
        "review": [
            {
                "tier": tier.value,
                "approver_roles": list(needed[tier].keys),
                "entries": approval_rules.entries_out(e.to_dict() for e in needed[tier].entries),
                "sla_working_days": preset.review_requirement(tier).sla_working_days,
                "post_review": needed[tier].mode is ApprovalMode.LIVE_FIRST,
                "blocked": preset.tier_blocked(tier),
            }
            for tier in RiskTier
        ],
    }


async def manifest_options(ctx: AppContext, session: AsyncSession, actor: Actor) -> ManifestOptions:
    """Choices for the manifest form of ``actor`` (read-only)."""
    principal = actor.principal
    now = ctx.clock()
    preset = await active_preset(ctx, session, actor.tenant)
    who = _Author(principal, await load_catalog(session, actor.tenant), preset, now)
    status = qualification_status(
        principal.qualifications,
        now,
        baseline=preset.baseline_level,
        grace_days=preset.qualification.grace_days,
    )
    return ManifestOptions(
        author={
            "level": status.level.name,
            "state": status.state.value,
            "attribute_names": sorted(principal.attributes),
        },
        teams=await _teams(ctx, session, principal),
        views=await _views(session, who),
        connectors=await _connectors(session, who),
        llm_models=await _models(session, who),
        export_formats=[
            {"format": fmt.value, **who.decide(Scope.export(fmt), DataClass.PUBLIC)}
            for fmt in ExportFormat
        ],
        egress_targets=await _egress_targets(session, who),
        preset=_preset_facts(preset, (await approval_rules.load(session, actor.tenant)).spec),
    )
