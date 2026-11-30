"""Block apps: validate ``app.screens.json`` and derive the manifest from it (ADR-0058).

A block app is described by one file whose format is the JSON Schema
``schema/screens.v1.json``. Two functions live here:

* :func:`validate_screens` checks a document against the schema and then
  against the rules the schema cannot express (unique ids, references between
  blocks, sources and tables, the shape of checklist tables). Every problem
  is an :class:`ScreenIssue` with a stable code and a JSON pointer.
* :func:`derive_manifest_spec` turns a valid document into the parts of the
  manifest ``spec`` that follow from the blocks. It is deterministic and pure,
  so the console, the builder and the check pipeline derive the same thing:

  - every view source a block reads -> ``{kind: view, view, params}``;
  - every tool source a block reads -> one ``{kind: tool, connector, tools}``
    per connector (read access only; blocks never write through tools);
  - workflow blocks -> one ``{kind: egress, channel: flow, targets}``;
  - every table -> ``spec.store.tables`` with the type mapping
    ``choice``/``longtext`` -> ``text``, ``photo`` -> ``attachment``; a
    personal column raises the table class to at least ``personal``; all
    tables -> one ``{kind: store, tables}`` permission;
  - a table block with ``export: true`` -> ``{kind: export, formats: [csv]}``;
  - a photo column shown in a form -> ``{kind: media, capture: [photo],
    class}`` with the highest class of those tables.

A TypeScript implementation (``@papaia-studio/blocks``) follows the same
rules; both are tested against the shared cases in
``packages/core/tests/fixtures/screens/``.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import resources
from typing import Any, Final, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from papaia_studio_core.classes import DataClass, parse_data_class

__all__ = [
    "DERIVED_KINDS",
    "SCREENS_FILE",
    "SCREENS_VERSION",
    "ScreenIssue",
    "apply_manifest_spec",
    "action_tools",
    "derive_manifest_spec",
    "is_valid",
    "referenced_tools",
    "referenced_views",
    "screens_json_schema",
    "validate_screens",
]

SCREENS_FILE: Final = "app.screens.json"
SCREENS_VERSION: Final = 1

#: Column types of the screens format mapped to manifest store column types.
_COLUMN_TYPES: Final[dict[str, str]] = {
    "text": "text",
    "longtext": "text",
    "choice": "text",
    "integer": "integer",
    "decimal": "decimal",
    "boolean": "boolean",
    "date": "date",
    "datetime": "datetime",
    "photo": "attachment",
}
#: Columns a checklist table needs (``note`` only when notes are on).
_CHECKLIST_COLUMNS: Final[dict[str, frozenset[str]]] = {
    "item": frozenset({"text", "longtext", "choice"}),
    "done": frozenset({"boolean"}),
    "period": frozenset({"text", "choice"}),
}
_NUMERIC: Final = frozenset({"integer", "decimal"})
_MAX_ISSUES: Final = 50

Severity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class ScreenIssue:
    """One problem in an ``app.screens.json`` document."""

    code: str
    #: JSON pointer into the document (``/screens/0/blocks/2/source``).
    path: str
    message: str
    severity: Severity = "error"

    def to_dict(self) -> dict[str, str]:
        """Wire form."""
        return {
            "code": self.code,
            "path": self.path,
            "message": self.message,
            "severity": self.severity,
        }


@functools.cache
def screens_json_schema() -> dict[str, Any]:
    """The JSON Schema of ``app.screens.json`` version 1 (package data)."""
    text = (
        resources.files("papaia_studio_core")
        .joinpath("schema", "screens.v1.json")
        .read_text(encoding="utf-8")
    )
    schema: dict[str, Any] = json.loads(text)
    return schema


@functools.cache
def _validator() -> Draft202012Validator:
    schema = screens_json_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _pointer(parts: Iterable[Any]) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _best_errors(error: ValidationError) -> Iterable[ValidationError]:
    """For ``oneOf`` failures, the errors of the branch that matched the ``type`` const.

    A block with ``"type": "kpi"`` that lacks ``label`` fails all eight
    branches of ``Block``; the useful message is the one of ``KpiBlock``.
    """
    if error.validator != "oneOf" or not error.context:
        return [error]
    instance = error.instance
    kind = instance.get("type") or instance.get("kind") if isinstance(instance, dict) else None
    by_branch: dict[int, list[ValidationError]] = {}
    for sub in error.context:
        by_branch.setdefault(int(sub.schema_path[0]), []).append(sub)
    for subs in by_branch.values():
        const_failed = any(
            s.validator == "const" and list(s.path) in (["type"], ["kind"]) for s in subs
        )
        if kind is not None and not const_failed:
            return [e for s in subs for e in _best_errors(s)]
    return [error]


def _schema_issues(document: Any) -> list[ScreenIssue]:
    issues: list[ScreenIssue] = []
    errors = sorted(_validator().iter_errors(document), key=lambda e: list(e.absolute_path))
    for error in errors:
        for best in _best_errors(error):
            message = best.message
            if best is error and best.validator == "oneOf" and isinstance(best.instance, dict):
                kind = best.instance.get("type", best.instance.get("kind"))
                message = (
                    f"Unknown or incomplete {'block' if 'type' in best.instance else 'source'}"
                )
                message += f" of type {kind!r}." if kind is not None else "."
            issues.append(ScreenIssue("schema", _pointer(best.absolute_path), message[:300]))
    return issues[:_MAX_ISSUES]


class _Checker:
    """Rules beyond the schema; runs only on schema-valid documents."""

    def __init__(self, document: Mapping[str, Any]) -> None:
        self.doc = document
        self.issues: list[ScreenIssue] = []
        self.sources: dict[str, Mapping[str, Any]] = dict(document.get("sources") or {})
        self.tables: dict[str, Mapping[str, Any]] = {}
        self.used_tables: set[str] = set()

    def add(self, code: str, path: list[Any], message: str, severity: Severity = "error") -> None:
        self.issues.append(ScreenIssue(code, _pointer(path), message, severity))

    def columns(self, table: str) -> dict[str, Mapping[str, Any]]:
        return {str(c["name"]): c for c in self.tables.get(table, {}).get("columns", [])}

    def run(self) -> list[ScreenIssue]:
        self.check_tables()
        self.check_sources()
        self.check_screens()
        for index, table in enumerate(self.doc.get("tables") or []):
            if table["name"] not in self.used_tables:
                self.add(
                    "table_unused",
                    ["tables", index],
                    f"Table {table['name']!r} is not used by any block.",
                    "warning",
                )
        return self.issues[:_MAX_ISSUES]

    def check_tables(self) -> None:
        for t_index, table in enumerate(self.doc.get("tables") or []):
            name = str(table["name"])
            if name in self.tables:
                self.add("duplicate_table", ["tables", t_index, "name"], f"Table {name!r} twice.")
                continue
            self.tables[name] = table
            seen: set[str] = set()
            for c_index, column in enumerate(table["columns"]):
                path = ["tables", t_index, "columns", c_index]
                if column["name"] in seen:
                    self.add(
                        "duplicate_column", [*path, "name"], f"Column {column['name']!r} twice."
                    )
                seen.add(column["name"])
                if column["type"] == "choice" and not column.get("options"):
                    self.add("choice_without_options", path, "A choice column needs options.")
                if column["type"] != "choice" and "options" in column:
                    self.add(
                        "options_on_non_choice",
                        [*path, "options"],
                        "Only choice columns have options.",
                    )

    def check_sources(self) -> None:
        views: dict[str, tuple[str, Any]] = {}
        for key, source in self.sources.items():
            if source["kind"] in {"tool", "data"}:
                continue
            if source["kind"] == "table":
                if source["table"] not in self.tables:
                    self.add(
                        "unknown_table",
                        ["sources", key, "table"],
                        f"Source {key!r} names the unknown table {source['table']!r}.",
                    )
                continue
            params = source.get("params") or {}
            previous = views.get(source["view"])
            if previous is not None and previous[1] != params:
                self.add(
                    "view_params_conflict",
                    ["sources", key, "params"],
                    f"Sources {previous[0]!r} and {key!r} read view {source['view']!r} "
                    "with different parameters.",
                )
            views.setdefault(source["view"], (key, params))

    def source(self, name: str, path: list[Any]) -> Mapping[str, Any] | None:
        source = self.sources.get(name)
        if source is None:
            self.add("unknown_source", path, f"Unknown source {name!r}.")
            return None
        if source["kind"] == "table":
            self.used_tables.add(str(source["table"]))
        return source

    def table_field(self, source: Mapping[str, Any] | None, field: str, path: list[Any]) -> None:
        """Fields of table sources must be columns; view fields are checked with the catalog."""
        if source is None or source["kind"] != "table":
            return
        if field not in self.columns(str(source["table"])):
            self.add(
                "unknown_column",
                path,
                f"Table {source['table']!r} has no column {field!r}.",
            )

    def table_ref(self, name: str, path: list[Any]) -> bool:
        self.used_tables.add(name)
        if name not in self.tables:
            self.add("unknown_table", path, f"Unknown table {name!r}.")
            return False
        return True

    def check_screens(self) -> None:
        screen_ids: set[str] = set()
        block_ids: set[str] = set()
        for s_index, screen in enumerate(self.doc["screens"]):
            if screen["id"] in screen_ids:
                self.add(
                    "duplicate_screen_id",
                    ["screens", s_index, "id"],
                    f"Screen id {screen['id']!r} twice.",
                )
            screen_ids.add(screen["id"])
            for b_index, block in enumerate(screen["blocks"]):
                path: list[Any] = ["screens", s_index, "blocks", b_index]
                if block["id"] in block_ids:
                    self.add(
                        "duplicate_block_id", [*path, "id"], f"Block id {block['id']!r} twice."
                    )
                block_ids.add(block["id"])
                getattr(self, f"block_{block['type']}", lambda _b, _p: None)(block, path)

    def block_kpi(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        aggregate = block.get("aggregate", "count")
        if aggregate != "count" and "field" not in block:
            self.add("field_required", path, f"Aggregate {aggregate!r} needs a field.")
        if "field" in block:
            self.table_field(source, str(block["field"]), [*path, "field"])
            self.numeric(source, str(block["field"]), aggregate, [*path, "field"])

    def block_chart(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        self.table_field(source, str(block["x"]), [*path, "x"])
        aggregate = block.get("aggregate", "count")
        if aggregate != "count" and "y" not in block:
            self.add("field_required", path, f"Aggregate {aggregate!r} needs y.")
        if "y" in block:
            self.table_field(source, str(block["y"]), [*path, "y"])
            self.numeric(source, str(block["y"]), aggregate, [*path, "y"])

    def numeric(
        self, source: Mapping[str, Any] | None, field: str, aggregate: str, path: list[Any]
    ) -> None:
        if source is None or source["kind"] != "table" or aggregate == "count":
            return
        column = self.columns(str(source["table"])).get(field)
        if column is not None and column["type"] not in _NUMERIC:
            self.add(
                "field_not_numeric",
                path,
                f"Aggregate {aggregate!r} needs a number column; {field!r} is {column['type']}.",
            )

    def block_table(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        for c_index, column in enumerate(block.get("columns") or []):
            self.table_field(source, str(column["field"]), [*path, "columns", c_index, "field"])
        if block.get("editable") and source is not None and source["kind"] != "table":
            self.add(
                "editable_view",
                [*path, "editable"],
                "Only app tables can be edited; data views are read-only.",
            )

    def block_form(self, block: Mapping[str, Any], path: list[Any]) -> None:
        table = str(block["table"])
        if not self.table_ref(table, [*path, "table"]):
            return
        columns = self.columns(table)
        shown: set[str] = set()
        for f_index, field in enumerate(block["fields"]):
            name = str(field["column"])
            if name not in columns:
                self.add(
                    "unknown_column",
                    [*path, "fields", f_index, "column"],
                    f"Table {table!r} has no column {name!r}.",
                )
            shown.add(name)
        for name, column in columns.items():
            if column.get("required") and name not in shown:
                self.add(
                    "required_column_missing",
                    [*path, "fields"],
                    f"Required column {name!r} is not in the form.",
                    "warning",
                )

    def block_checklist(self, block: Mapping[str, Any], path: list[Any]) -> None:
        table = str(block["table"])
        if not self.table_ref(table, [*path, "table"]):
            return
        columns = self.columns(table)
        needed = dict(_CHECKLIST_COLUMNS)
        if block.get("notes", True):
            needed["note"] = frozenset({"longtext", "text"})
        for name, types in needed.items():
            column = columns.get(name)
            if column is None or column["type"] not in types:
                self.add(
                    "checklist_table_shape",
                    [*path, "table"],
                    f"Checklist table {table!r} needs a column {name!r} of type "
                    f"{' or '.join(sorted(types))}.",
                )

    def block_custom(self, block: Mapping[str, Any], path: list[Any]) -> None:
        for index, name in enumerate(block.get("sources") or []):
            self.source(str(name), [*path, "sources", index])
        for index, name in enumerate(block.get("tables") or []):
            self.table_ref(str(name), [*path, "tables", index])

    def tool_source(
        self, source: Mapping[str, Any] | None, code: str, what: str, path: list[Any]
    ) -> None:
        if source is not None and source["kind"] != "tool":
            self.add(
                code, path, f"{what} needs a tool source; data views and tables take no input."
            )

    def block_documents(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        for name in ("titleField", "textField", "dateField", "linkField"):
            if name in block:
                self.table_field(source, str(block[name]), [*path, name])
        if "searchArg" in block:
            self.tool_source(source, "search_needs_tool", "Searching", [*path, "searchArg"])

    def block_page(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        for name in ("field", "titleField"):
            if name in block:
                self.table_field(source, str(block[name]), [*path, name])

    def block_ask(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        self.tool_source(source, "ask_needs_tool", "A question box", [*path, "source"])


def validate_screens(document: Any) -> list[ScreenIssue]:
    """Problems of ``document``; empty means valid. Warnings do not make it invalid.

    Schema errors are reported first; the rules beyond the schema only run on
    a schema-valid document (they rely on its shape).
    """
    issues = _schema_issues(document)
    if issues:
        return issues
    return _Checker(document).run()


def is_valid(issues: Iterable[ScreenIssue]) -> bool:
    """True when no issue is an error."""
    return all(issue.severity != "error" for issue in issues)


def _blocks(document: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    for screen in document.get("screens") or []:
        yield from screen.get("blocks") or []


def _block_sources(block: Mapping[str, Any]) -> list[str]:
    if block.get("type") == "custom":
        return [str(s) for s in block.get("sources") or []]
    return [str(block["source"])] if "source" in block else []


def referenced_views(document: Mapping[str, Any]) -> dict[str, list[str]]:
    """``{view: [source ids]}`` of the view sources blocks actually read."""
    sources: Mapping[str, Any] = document.get("sources") or {}
    result: dict[str, list[str]] = {}
    for block in _blocks(document):
        for key in _block_sources(block):
            source = sources.get(key)
            if isinstance(source, Mapping) and source.get("kind") == "view":
                ids = result.setdefault(str(source["view"]), [])
                if key not in ids:
                    ids.append(key)
    return result


def referenced_tools(document: Mapping[str, Any]) -> dict[str, list[str]]:
    """``{connector: [tools]}`` (sorted) of the tool sources blocks actually read."""
    sources: Mapping[str, Any] = document.get("sources") or {}
    result: dict[str, set[str]] = {}
    for block in _blocks(document):
        for key in _block_sources(block):
            source = sources.get(key)
            if isinstance(source, Mapping) and source.get("kind") == "tool":
                result.setdefault(str(source["connector"]), set()).add(str(source["tool"]))
    return {connector: sorted(tools) for connector, tools in sorted(result.items())}


def action_tools(document: Mapping[str, Any]) -> dict[tuple[str, str], list[str]]:
    """``{(connector, access): [tools]}`` of the row actions of table blocks (S-04).

    An action counts only when its block reads a declared source; its undo
    function is declared with it, with the same access.
    """
    sources: Mapping[str, Any] = document.get("sources") or {}
    result: dict[tuple[str, str], set[str]] = {}
    for block in _blocks(document):
        action = block.get("action")
        if block.get("type") != "table" or not isinstance(action, Mapping):
            continue
        if block.get("source") not in sources:
            continue
        key = (str(action["connector"]), str(action.get("access", "write")))
        tools = result.setdefault(key, set())
        tools.add(str(action["tool"]))
        if action.get("undo"):
            tools.add(str(action["undo"]))
    return {key: sorted(tools) for key, tools in result.items()}


def _table_class(table: Mapping[str, Any]) -> DataClass:
    declared = parse_data_class(table.get("class", DataClass.INTERNAL.value))
    if any(c.get("personal") for c in table["columns"]) and declared < DataClass.PERSONAL:
        return DataClass.PERSONAL
    return declared


def _store_table(table: Mapping[str, Any]) -> dict[str, Any]:
    columns: list[dict[str, Any]] = []
    for column in table["columns"]:
        out: dict[str, Any] = {"name": column["name"], "type": _COLUMN_TYPES[column["type"]]}
        if column.get("personal"):
            out["personal"] = True
        columns.append(out)
    return {"name": table["name"], "class": _table_class(table).value, "columns": columns}


def derive_manifest_spec(document: Mapping[str, Any]) -> dict[str, Any]:
    """``{"permissions": [...], "store": {"tables": [...]}}`` derived from a valid document.

    Order is fixed (views by name, tools by connector, flow targets, then store,
    export, media) so that the same screens always yield byte-identical manifests.
    """
    sources: Mapping[str, Any] = document.get("sources") or {}
    tables = list(document.get("tables") or [])
    by_name = {str(t["name"]): t for t in tables}
    permissions: list[dict[str, Any]] = []
    for view, keys in sorted(referenced_views(document).items()):
        params = dict(sources[keys[0]].get("params") or {})
        entry: dict[str, Any] = {"kind": "view", "view": view}
        if params:
            entry["params"] = {k: dict(v) for k, v in sorted(params.items())}
        permissions.append(entry)
    for connector, tools in referenced_tools(document).items():
        permissions.append({"kind": "tool", "connector": connector, "tools": tools})
    for (connector, access), tools in sorted(action_tools(document).items()):
        permissions.append(
            {"kind": "tool", "connector": connector, "tools": tools, "access": access}
        )
    flows = sorted({str(b["target"]) for b in _blocks(document) if b.get("type") == "workflow"})
    if flows:
        permissions.append({"kind": "egress", "channel": "flow", "targets": flows})
    if tables:
        permissions.append({"kind": "store", "tables": [str(t["name"]) for t in tables]})
    if any(b.get("type") == "table" and b.get("export") for b in _blocks(document)):
        permissions.append({"kind": "export", "formats": ["csv"]})
    photo_classes: list[DataClass] = []
    for block in _blocks(document):
        if block.get("type") != "form" or block.get("table") not in by_name:
            continue
        table = by_name[str(block["table"])]
        types = {str(c["name"]): c["type"] for c in table["columns"]}
        if any(types.get(str(f["column"])) == "photo" for f in block.get("fields") or []):
            photo_classes.append(_table_class(table))
    if photo_classes:
        permissions.append(
            {"kind": "media", "capture": ["photo"], "class": max(photo_classes).value}
        )
    return {"permissions": permissions, "store": {"tables": [_store_table(t) for t in tables]}}


#: Permission kinds that follow from the blocks; others (LLM, egress) stay as written.
DERIVED_KINDS: Final = frozenset({"view", "store", "export", "media"})


def _derived(permission: Mapping[str, Any]) -> bool:
    """Read tools and flow targets follow from the blocks; other tools and egress stay."""
    if permission.get("kind") in DERIVED_KINDS:
        return True
    if permission.get("kind") == "egress":
        return permission.get("channel") == "flow"
    return permission.get("kind") == "tool" and permission.get("access", "read") == "read"


def apply_manifest_spec(manifest: Mapping[str, Any], derived: Mapping[str, Any]) -> dict[str, Any]:
    """``manifest`` (a parsed ``papaia-studio.yaml``) with the derived spec parts merged in.

    Permissions of the derived kinds, read tool permissions and ``spec.store``
    are replaced (a custom block reads tools through tool sources); any other
    permission (a tool with write access, an LLM alias) is kept in its place
    before the derived ones. Metadata is never touched.
    """
    result: dict[str, Any] = json.loads(json.dumps(manifest))
    spec = result.setdefault("spec", {})
    # A write the blocks declare replaces the same declaration written by hand.
    kept = [
        p
        for p in spec.get("permissions") or []
        if not _derived(p) and p not in derived["permissions"]
    ]
    spec["permissions"] = kept + list(derived["permissions"])
    spec["store"] = dict(derived["store"])
    if not spec["store"]["tables"]:
        spec.pop("store")
    offline = spec.get("offline")
    if isinstance(offline, dict):
        names = {t["name"] for t in derived["store"]["tables"]}
        remaining = [t for t in offline.get("tables") or [] if t in names]
        if remaining:
            offline["tables"] = remaining
        else:
            spec.pop("offline")
    return result
