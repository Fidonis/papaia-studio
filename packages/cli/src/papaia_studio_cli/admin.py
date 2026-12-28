"""``papaia-studio admin apply`` / ``export``: configuration documents against the control plane.

A configuration document (``apiVersion``, ``kind``, ``metadata.name``,
``spec``) is turned into the request body of the matching control-plane
collection. Before anything is written, the CLI reads the current state and
computes a plan: for every document ``create``, ``update`` or ``unchanged``,
with a unified YAML diff of the fields it sets. ``--dry-run`` prints the plan
and sends no write at all. The control plane offers no server-side dry run,
so the diff is computed here against what the caller can read; the server
still validates every write.

Rules that keep the plan honest:

* Only fields the document sets (plus the schema defaults the server would
  apply) are compared, so a server-only field such as ``created_at`` never
  shows up as a change.
* Unchanged documents are not sent, so no governance-trail entry is written
  for a no-op apply.
* Presets are never written directly: the CLI proposes a policy version,
  which must be approved (platform four-eyes setting, spec section 6).
  Tool pins that weaken protection are stored as pending changes by the
  server and need a data owner's approval (ADR-0019).
* ``RoleMapping`` is a gateway setting, and a ``BuilderClient`` is registered
  in the console or with its own route (ADR-0099); applying either is refused
  with an explanation (ADR-0022).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Final

import yaml

from papaia_studio_cli.api import ApiClient
from papaia_studio_cli.configdocs import APPLY_ORDER, ConfigDocument, ConfigKind
from papaia_studio_cli.errors import EXIT_NEGATIVE, ApiError, CliError
from papaia_studio_core.approvals import ApprovalRules
from papaia_studio_core.manifest import API_VERSION
from papaia_studio_core.presets import Preset, PresetError

__all__ = [
    "Action",
    "Operation",
    "apply_plan",
    "build_plan",
    "documents_from_server",
    "render_operation",
]

_HTTP_FORBIDDEN: Final = 403
#: ``state`` of an entry whose creation still needs an approval.
_PENDING_CREATION: Final = "pending_creation"


class Action(StrEnum):
    """What applying a document does (or did)."""

    CREATE = "create"
    UPDATE = "update"
    UNCHANGED = "unchanged"
    PROPOSE = "propose"
    APPLIED = "applied"
    PENDING_CONFIRMATION = "pending_confirmation"
    FAILED = "failed"


#: Request fields per collection (``ConnectorIn``, ``ViewIn``, ...), with the
#: defaults the server applies when a field is omitted.
_CONNECTOR_FIELDS: Final[dict[str, Any]] = {
    "url": None,
    "transport": "streamable_http",
    "auth_mode": None,
    "audience": None,
    "location": "local",
    "processor_agreement": False,
    "enabled": True,
    "timeout_seconds": None,
    "token_exchange": None,
}
_VIEW_FIELDS: Final[dict[str, Any]] = {
    "source": None,
    "query": None,
    "params": {},
    "columns": [],
    "rows_path": None,
    "data_class": None,
    "owner": None,
    "purpose": None,
    "aggregating": False,
    "k_min": None,
    "k_column": "n",
    "max_rows": 1000,
    "required_groups": [],
    "enabled": True,
}
_VIEW_PARAM_DEFAULTS: Final[dict[str, Any]] = {"required": False, "max_length": 256}
_MODEL_FIELDS: Final[dict[str, Any]] = {"backends": [], "required_groups": [], "enabled": True}
_SOURCE_FIELDS: Final[dict[str, Any]] = {
    "kind": None,
    "dsn_ref": None,
    "base_url": None,
    "credential_ref": None,
    "pool_max_size": 4,
    "statement_timeout_ms": 15000,
    "enabled": True,
}
#: Fields the server takes that have no default to compare with: sent when a document sets them.
_OPTIONAL: Final[dict[ConfigKind, tuple[str, ...]]] = {
    ConfigKind.CONNECTOR: (
        "knowledge_source",
        "context_assertion",
        "document_classification",
        "write_actions",
        "data_owner",
    ),
    ConfigKind.VIEW: ("file_view", "stale_after_hours"),
    ConfigKind.DATA_SOURCE: (
        "dsn",
        "identity",
        "user_context",
        "token_exchange",
        "dialect",
        "odata_version",
        "path",
        "format",
        "encoding",
        "delimiter",
        "decimal",
        "dataset_id",
        "workspace_id",
    ),
}
_TOOL_FIELDS: Final[dict[str, Any]] = {"access": "read", "data_class": None, "required_groups": []}
#: Collection of the approval rules, a document without a table of its own.
_RULES: Final = "approval-rules"
_TOOL_EXTRA: Final = ("description", "input_schema", "output_schema")

_FIELDS: Final[dict[ConfigKind, dict[str, Any]]] = {
    ConfigKind.CONNECTOR: _CONNECTOR_FIELDS,
    ConfigKind.VIEW: _VIEW_FIELDS,
    ConfigKind.LLM_MODEL: _MODEL_FIELDS,
    ConfigKind.DATA_SOURCE: _SOURCE_FIELDS,
}

#: Older field names accepted in documents (documentation examples).
_ALIASES: Final[dict[ConfigKind, dict[str, str]]] = {
    ConfigKind.VIEW: {"class": "data_class", "min_group_size": "k_min", "connector": "source"},
}


@dataclass(frozen=True, slots=True)
class Operation:
    """One planned write: ``desired`` is the request body, ``current`` the server state."""

    kind: ConfigKind
    name: str
    action: Action
    desired: Mapping[str, Any]
    current: Mapping[str, Any] | None
    tools: Sequence[Mapping[str, Any]] | None = None
    current_tools: Sequence[Mapping[str, Any]] | None = None
    tools_changed: bool = False
    source: str = ""
    #: The entry exists only as a proposal that has to be approved.
    waiting: bool = False
    #: Why applying it failed, for a person (``failed`` only).
    problem: str = ""

    @property
    def diff(self) -> str:
        """Unified YAML diff from the current to the desired state."""
        import difflib  # noqa: PLC0415 - only needed for rendering

        before = _yaml(self._view(self.current, self.current_tools)) if self.current else ""
        after = _yaml(self._view(self.desired, self.tools))
        lines = difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"server/{self.kind.value}/{self.name}",
            tofile=f"file/{self.kind.value}/{self.name}",
        )
        return "".join(lines)

    @staticmethod
    def _view(
        body: Mapping[str, Any] | None, tools: Sequence[Mapping[str, Any]] | None
    ) -> dict[str, Any]:
        view = dict(body or {})
        if tools is not None:
            view["tools"] = [dict(t) for t in tools]
        return view

    def to_dict(self) -> dict[str, Any]:
        """JSON form for ``--json`` output."""
        return {
            "kind": self.kind.value,
            "name": self.name,
            "action": self.action.value,
            "diff": self.diff if self.action is not Action.UNCHANGED else "",
            **({"problem": self.problem} if self.problem else {}),
        }


def _yaml(data: Mapping[str, Any]) -> str:
    return yaml.safe_dump(dict(data), sort_keys=True, allow_unicode=True)


def _spec(doc: ConfigDocument) -> dict[str, Any]:
    spec = doc.body.get("spec")
    data = dict(spec) if isinstance(spec, Mapping) else {}
    for old, new in _ALIASES.get(doc.kind, {}).items():
        if old in data and new not in data:
            data[new] = data.pop(old)
    return data


def _body(kind: ConfigKind, name: str, spec: Mapping[str, Any]) -> dict[str, Any]:
    """Request body: known fields only (unknown ones would be refused), with defaults."""
    fields = _FIELDS[kind]
    key = "alias" if kind is ConfigKind.LLM_MODEL else "name"
    body = {field: spec.get(field, default) for field, default in fields.items()}
    body.update({f: spec[f] for f in _OPTIONAL.get(kind, ()) if spec.get(f) is not None})
    if kind is ConfigKind.LLM_MODEL and isinstance(body["backends"], list):
        # The server keeps ``images`` only where it is true (ADR-0103).
        body["backends"] = [
            {k: v for k, v in b.items() if k != "images" or v} if isinstance(b, Mapping) else b
            for b in body["backends"]
        ]
    if kind is ConfigKind.VIEW:
        if spec.get("k_min") is not None and "aggregating" not in spec:
            body["aggregating"] = True
        params = body.get("params")
        if isinstance(params, Mapping):
            # The server stores parameters with their schema defaults filled in.
            body["params"] = {
                k: {**_VIEW_PARAM_DEFAULTS, **v} if isinstance(v, Mapping) else v
                for k, v in params.items()
            }
    return {key: name, **body}


def _tool_pins(spec: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    tools = spec.get("tools")
    if not isinstance(tools, list):
        return None
    pins: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, Mapping):
            continue
        pin: dict[str, Any] = {"name": tool.get("name")}
        pin["access"] = tool.get("access", "read")
        pin["data_class"] = tool.get("data_class", tool.get("class"))
        pin["required_groups"] = list(tool.get("required_groups", tool.get("groups", [])) or [])
        pin.update({extra: tool[extra] for extra in _TOOL_EXTRA if extra in tool})
        pins.append(pin)
    return sorted(pins, key=lambda p: str(p["name"]))


def _project(current: Mapping[str, Any], fields: Iterable[str]) -> dict[str, Any]:
    """Server object reduced to the request fields (nested ``config``/``definition`` too)."""
    nested: dict[str, Any] = {}
    for container in ("config", "definition", "options"):
        value = current.get(container)
        if isinstance(value, Mapping):
            nested.update(value)
    if "owner_sub" in current:
        nested["owner"] = current["owner_sub"]
    return {f: current[f] if f in current else nested.get(f) for f in fields}


def _project_tools(tools: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        (
            {
                "name": t.get("name"),
                "access": t.get("access"),
                "data_class": t.get("data_class"),
                "required_groups": list(t.get("required_groups") or []),
            }
            for t in tools
        ),
        key=lambda t: str(t["name"]),
    )


def _comparable_tools(pins: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{k: p.get(k) for k in ("name", *_TOOL_FIELDS)} for p in pins]


def _llm_models_from_backends(docs: Sequence[ConfigDocument]) -> list[ConfigDocument]:
    """Convert ``LlmBackend`` documents into one ``LlmModel`` per alias."""
    aliases: dict[str, list[dict[str, Any]]] = {}
    groups: dict[str, list[str]] = {}
    sources: dict[str, str] = {}
    for doc in docs:
        spec = _spec(doc)
        models = spec.get("models")
        for alias, model in (models if isinstance(models, Mapping) else {}).items():
            backend = {
                "id": doc.name,
                "base_url": spec.get("base_url"),
                "model": model,
                "location": spec.get("location"),
                "max_class": spec.get("max_class"),
            }
            # ``credential_ref`` is the name the documents of the other kinds use.
            key_ref = spec.get("api_key_ref") or spec.get("credential_ref")
            if key_ref is not None:
                backend["api_key_ref"] = key_ref
            if spec.get("images"):
                backend["images"] = True
            aliases.setdefault(str(alias), []).append(backend)
            groups.setdefault(str(alias), []).extend(spec.get("required_groups") or [])
            sources[str(alias)] = doc.source
    return [
        ConfigDocument(
            ConfigKind.LLM_MODEL,
            alias,
            {
                "apiVersion": API_VERSION,
                "kind": ConfigKind.LLM_MODEL.value,
                "metadata": {"name": alias},
                "spec": {"backends": backends, "required_groups": sorted(set(groups[alias]))},
            },
            sources[alias],
        )
        for alias, backends in sorted(aliases.items())
    ]


def _preset_content(name: str, spec: Mapping[str, Any]) -> str:
    return yaml.safe_dump({**dict(spec), "name": name}, sort_keys=True, allow_unicode=True)


def _normalized_preset(data: Mapping[str, Any]) -> dict[str, Any] | None:
    try:
        return Preset.model_validate(dict(data)).model_dump(mode="json")
    except (ValueError, PresetError):
        return None


def _rules(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Approval rules in one form, without the names the server adds to ids."""
    data = ApprovalRules.model_validate(dict(spec)).model_dump(mode="json", exclude_none=True)
    entries = [e for row in data["tiers"].values() for e in row["entries"]]
    entries += [rule["entry"] for rule in data["additional"]]
    for entry in entries:
        for alternative in entry["alternatives"]:
            alternative.pop("label", None)
    return data


def _plan_rules(doc: ConfigDocument, current: Any) -> Operation:
    desired = _rules(doc.body["spec"])
    before = _rules(current["spec"]) if current is not None else None
    action = Action.CREATE
    if before is not None:
        action = Action.UNCHANGED if before == desired else Action.UPDATE
    return Operation(doc.kind, doc.name, action, desired, before, source=doc.source)


async def _current(api: ApiClient, collection: str) -> dict[str, Mapping[str, Any]]:
    key = "alias" if collection == "llm-models" else "name"
    try:
        if collection == _RULES:
            items = await api.config_documents(collection)
        else:
            items = await api.list_collection(collection)
    except ApiError as exc:
        if exc.status == _HTTP_FORBIDDEN:
            raise CliError(
                "You may not read this configuration, so no plan can be made. Applying "
                "configuration needs an administrator role.",
                EXIT_NEGATIVE,
                code="role_required",
            ) from exc
        raise
    return {str(item.get(key)): item for item in items}


async def build_plan(api: ApiClient, documents: Sequence[ConfigDocument]) -> list[Operation]:
    """Compare documents with the server state; reads only, never writes."""
    unsupported = [d for d in documents if d.kind.collection is None]
    if unsupported:
        first = unsupported[0]
        where = (
            "is registered in the console (Administration > Settings > External programs) or "
            f"with PUT /api/v1/config/builder-clients/{first.name}"
            if first.kind is ConfigKind.BUILDER_CLIENT
            else "is configured in the gateway settings, not through the API"
        )
        raise CliError(
            f"{first.source}: {first.kind.value} {where}. "
            "See docs/operations/configuration.md. Remove the document from this apply.",
            EXIT_NEGATIVE,
            code="kind_not_api_managed",
        )
    backends = [d for d in documents if d.kind is ConfigKind.LLM_BACKEND]
    docs = [d for d in documents if d.kind is not ConfigKind.LLM_BACKEND]
    docs.extend(_llm_models_from_backends(backends))
    names = [(d.kind, d.name) for d in docs]
    duplicate = next((n for n in names if names.count(n) > 1), None)
    if duplicate is not None:
        raise CliError(
            f"{duplicate[0].value} {duplicate[1]} is defined twice (an LlmModel and an LlmBackend "
            "alias of the same name). Keep one.",
            EXIT_NEGATIVE,
            code="duplicate_document",
        )
    order = {kind: index for index, kind in enumerate(APPLY_ORDER)}
    docs.sort(key=lambda d: (order[d.kind], d.name))
    state: dict[str, dict[str, Mapping[str, Any]]] = {}
    plan: list[Operation] = []
    for doc in docs:
        spec = _spec(doc)
        if doc.kind is ConfigKind.PRESET:
            plan.append(await _plan_preset(api, doc, spec))
            continue
        collection = doc.kind.collection
        assert collection is not None  # noqa: S101 - unsupported kinds were refused above
        if collection not in state:
            state[collection] = await _current(api, collection)
        if doc.kind is ConfigKind.APPROVAL_RULES:
            plan.append(_plan_rules(doc, state[collection].get(doc.name)))
            continue
        desired = _body(doc.kind, doc.name, spec)
        existing = state[collection].get(doc.name)
        current = _project(existing, desired) if existing is not None else None
        waiting = existing is not None and existing.get("state") == _PENDING_CREATION
        if waiting and current is not None and "enabled" in desired:
            # The proposal is stored switched off, whatever the document says.
            current["enabled"] = desired["enabled"]
        tools = _tool_pins(spec) if doc.kind is ConfigKind.CONNECTOR else None
        current_tools: list[dict[str, Any]] | None = None
        if tools is not None and existing is not None:
            current_tools = _project_tools(await api.list_tools(doc.name))
        tools_changed = tools is not None and _comparable_tools(tools) != (current_tools or [])
        if current is None:
            action = Action.CREATE
        elif current != desired or tools_changed:
            action = Action.UPDATE
        else:
            action = Action.UNCHANGED
        plan.append(
            Operation(
                doc.kind,
                doc.name,
                action,
                desired,
                current,
                tools,
                current_tools,
                tools_changed,
                doc.source,
                waiting,
            )
        )
    return plan


async def _plan_preset(api: ApiClient, doc: ConfigDocument, spec: Mapping[str, Any]) -> Operation:
    desired = _normalized_preset({**spec, "name": doc.name}) or {**spec, "name": doc.name}
    data = await api.presets()
    active = data.get("active")
    current = _normalized_preset(active) if isinstance(active, Mapping) else None
    action = Action.UNCHANGED if current == desired else Action.PROPOSE
    return Operation(doc.kind, doc.name, action, desired, current, source=doc.source)


async def apply_plan(api: ApiClient, plan: Sequence[Operation]) -> list[Operation]:
    """Send every changed operation in order and say what each one really did.

    The server answers a change that needs an approval with the id
    of the pending change: it is not in force, and the functions of a new
    connector can be pinned only after its approval. A refusal concerns its
    own document; the others are still sent.
    """
    done: list[Operation] = []
    for op in plan:
        try:
            done.append(replace(op, action=await _apply(api, op)))
        except ApiError as exc:
            done.append(replace(op, action=Action.FAILED, problem=str(exc)))
    return done


async def _apply(api: ApiClient, op: Operation) -> Action:
    """Send one document; ``pending_confirmation`` when any part of it is not in force yet."""
    # Proposed by an earlier run: a new proposal would only replace that one.
    proposed = op.waiting and op.current == op.desired
    if op.action is Action.UNCHANGED and not proposed:
        return op.action
    pending = op.waiting
    if op.kind is ConfigKind.PRESET:
        spec = {k: v for k, v in op.desired.items() if k != "name"}
        await api.propose_policy(_preset_content(op.name, spec))
        pending = True
    elif not proposed:
        pending = await _write(api, op)
    return Action.PENDING_CONFIRMATION if pending else Action.APPLIED


async def _write(api: ApiClient, op: Operation) -> bool:
    """Write the entry and its functions; True while an approval is missing."""
    collection = op.kind.collection
    assert collection is not None  # noqa: S101 - checked while planning
    pending = op.waiting
    if op.kind is ConfigKind.APPROVAL_RULES:
        stored = await api.put_config(collection, op.name, op.desired)
        return stored.get("status") == "pending_confirmation"
    if op.current is None or op.current != op.desired:
        answer = await api.put_document(collection, op.name, op.desired)
        pending = answer.get("pending_change_id") is not None or (
            answer.get("state") == _PENDING_CREATION
        )
    # The functions of a connector that is only proposed cannot be pinned yet.
    exists = op.current is not None and not op.waiting
    if op.tools and op.tools_changed and (exists or not pending):
        pins = await api.put_tools(op.name, op.tools)
        pending = pending or any(isinstance(p, Mapping) and p.get("pending_change") for p in pins)
    return pending


def render_operation(op: Operation) -> str:
    """One-line label of an operation for terminal output."""
    return f"{op.kind.value}/{op.name}: {op.action.value.replace('_', ' ')}"


# ---------------------------------------------------------------------------
# export: server state -> documents
# ---------------------------------------------------------------------------
def _doc(kind: ConfigKind, name: str, spec: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": kind.value,
        "metadata": {"name": name},
        "spec": dict(spec),
    }


def _spec_from(kind: ConfigKind, item: Mapping[str, Any]) -> dict[str, Any]:
    projected = _project(item, _FIELDS[kind])
    return {k: v for k, v in projected.items() if v is not None}


async def documents_from_server(
    api: ApiClient, kinds: Sequence[ConfigKind]
) -> list[dict[str, Any]]:
    """Configuration documents describing the current server state.

    Used by ``admin export`` and, with the connector/view/model kinds, by the
    builder server to build its catalog view. A caller without admin rights
    sees only what the server shows them (redacted URLs, tools filtered by
    group); resources they cannot see are simply absent, which the core then
    treats as the highest class.
    """
    docs: list[dict[str, Any]] = []
    for kind in kinds:
        if kind is ConfigKind.PRESET:
            data = await api.presets()
            active = data.get("active")
            name = data.get("active_name")
            if isinstance(active, Mapping) and isinstance(name, str):
                docs.append(_doc(kind, name, {k: v for k, v in active.items() if k != "name"}))
            continue
        collection = kind.collection
        if collection is None or kind is ConfigKind.LLM_BACKEND:
            continue
        if kind is ConfigKind.APPROVAL_RULES:
            # Ids only: names of people do not belong into files.
            for item in await api.config_documents(collection):
                docs.append(_doc(kind, str(item["name"]), _rules(item["spec"])))
            continue
        key = "alias" if kind is ConfigKind.LLM_MODEL else "name"
        for item in sorted(await api.list_collection(collection), key=lambda i: str(i.get(key))):
            name = item.get(key)
            if not isinstance(name, str):
                continue
            spec = _spec_from(kind, item)
            if kind is ConfigKind.CONNECTOR:
                spec["tools"] = _project_tools(await api.list_tools(name))
            docs.append(_doc(kind, name, spec))
    return docs
