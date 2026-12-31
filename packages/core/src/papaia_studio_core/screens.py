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
  - workflow and requests blocks, forms and documents with a process -> one
    ``{kind: egress, channel: flow, targets}``;
  - every table -> ``spec.store.tables`` with the type mapping
    ``choice``/``longtext`` -> ``text``, ``photo`` and ``file`` -> ``attachment``; a
    personal column raises the table class to at least ``personal``; a
    declaration ``notPersonal`` of a column or table that holds no personal
    data goes on as ``not_personal`` (ADR-0061); all tables -> one
    ``{kind: store, tables}`` permission;
  - a table block with ``export: true`` -> ``{kind: export, formats: [csv]}``;
  - a photo column shown in a form or a list of entries -> ``{kind: media,
    capture: [photo], class}`` with the highest class of those tables; a file
    column likewise -> ``{kind: media, capture: [file], class}``, an entry of
    its own after the photo one (ADR-0117);
  - a form with ``offline: true`` -> its table in ``spec.offline`` (new entries
    may wait on a device);
  - a document block -> the photo entry like a photo column and, last,
    ``{kind: llm, models, with_data: true}`` with every model such blocks name;
  - ``voice`` -> ``{kind: media, capture: [speech], class}`` with the class the
    voice section names, as an entry of its own after the photo one.

A document with ``display`` (ADR-0089) only shows data: every block and option
that writes, asks or exports is an error, so none of the entries above that go
beyond reading can be derived from it.

A TypeScript implementation (``@papaia-studio/blocks``) follows the same
rules; both are tested against the shared cases in
``packages/core/tests/fixtures/screens/``.
"""

from __future__ import annotations

import functools
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from importlib import resources
from typing import Any, Final, Literal

from jsonschema import Draft202012Validator, validators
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
    "fold_phrase",
    "is_valid",
    "release_labels",
    "reviewed_screen_facts",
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
    "file": "attachment",
}
#: Columns a checklist table needs (``note`` only when notes are on).
_CHECKLIST_COLUMNS: Final[dict[str, frozenset[str]]] = {
    "item": frozenset({"text", "longtext", "choice"}),
    "done": frozenset({"boolean"}),
    "period": frozenset({"text"}),
}
#: Columns the store adds itself; app tables must not declare them.
_RESERVED_COLUMNS: Final = frozenset({"id"})
_NUMERIC: Final = frozenset({"integer", "decimal"})
_DATES: Final = frozenset({"date", "datetime"})
#: Operators of a status rule that compare sizes.
_ORDERED: Final = frozenset({"gte", "lte", "gt", "lt"})
#: Named ranges of a ``daterange`` filter; they move with the calendar.
_DATE_RANGES: Final = frozenset(
    {"today", "last_7_days", "last_30_days", "this_month", "this_quarter", "this_year"}
)
#: Blocks a display app cannot hold: they write, ask, or run code of the author.
_DISPLAY_BLOCKS: Final = frozenset(
    {
        "form",
        "checklist",
        "workflow",
        "requests",
        "assignments",
        "ask",
        "custom",
        "filter",
        "document",
    }
)
#: Blocks that name a flow egress target.
_FLOW_BLOCKS: Final = frozenset({"workflow", "requests"})
#: Results of the dangerous goods check as they are stored (ADR-0103).
_CHECK_STATES: Final = ("found", "possible", "none", "unreadable")
_LIMIT_STATES: Final = ("good", "warn", "bad", "undecided")
_NUMBERS: Final = frozenset({"integer", "decimal"})
#: Options a display app cannot use, per block type.
_DISPLAY_OPTIONS: Final[dict[str, tuple[str, ...]]] = {
    "table": ("editable", "action", "export", "file"),
    "chart": ("drill",),
    "documents": ("searchArg",),
}
#: Form columns a spoken text cannot fill.
_NOT_SPOKEN: Final = frozenset({"photo", "file", "boolean"})
# Columns a document cannot fill, with the reason (ADR-0103, ADR-0117).
_NOT_READ: Final = {
    "photo": "A photo cannot be read from a document; name {name!r} in pageColumn "
    "to keep the first page.",
    "file": "A file cannot be read from a document; {name!r} is a file column.",
}
#: Kinds of a value format that take no unit, and those that take no decimals (ADR-0097).
_FORMATS_WITHOUT_UNIT: Final = frozenset({"percent", "text"})
_FORMATS_WITHOUT_DECIMALS: Final = frozenset({"integer", "text"})
_CURRENCY: Final = re.compile(r"[A-Z]{3}")
_UMLAUTS: Final = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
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


def fold_phrase(text: str) -> str:
    """``text`` as voice commands are compared: case, umlauts, accents, punctuation folded.

    ``"Öffne: Übersicht!"`` and ``"oeffne uebersicht"`` are the same phrase.
    ``foldPhrase`` of ``@papaia-studio/blocks`` gives the same result.
    """
    lowered = unicodedata.normalize("NFC", text).lower().translate(_UMLAUTS)
    kept = [
        ch if unicodedata.category(ch)[0] in "LN" else " "
        for ch in unicodedata.normalize("NFKD", lowered)
        if unicodedata.category(ch)[0] != "M"
    ]
    return " ".join("".join(kept).split())


def _is_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_date_range(value: object) -> bool:
    """A named range, or ``{from?, to?}`` with real dates in order."""
    if isinstance(value, str):
        return value in _DATE_RANGES
    if not isinstance(value, Mapping):
        return False
    bounds = [str(value[key]) for key in ("from", "to") if key in value]
    return all(_is_date(b) for b in bounds) and bounds == sorted(bounds)


def _fits_control(control: str, value: object) -> bool:
    """Whether ``value`` can be the start value of a filter control."""
    if control == "daterange":
        return _is_date_range(value)
    if control == "multi":
        return isinstance(value, list)
    if control == "search":
        return isinstance(value, str)
    return not isinstance(value, list | dict)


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


def _whole_pattern(
    validator: Any, pattern: str, instance: Any, _schema: Any
) -> Iterator[ValidationError]:
    """``pattern`` as ECMAScript reads it: ``$`` is the end, not the place before a line break."""
    if not validator.is_type(instance, "string"):
        return
    exact = f"{pattern[:-1]}\\Z" if pattern.endswith("$") else pattern
    if not re.search(exact, instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


@functools.cache
def _validator() -> Any:
    schema = screens_json_schema()
    Draft202012Validator.check_schema(schema)
    extend: Any = validators.extend
    return extend(Draft202012Validator, {"pattern": _whole_pattern})(schema)


def _canonical(value: Any) -> Any:
    """``value`` for a comparison by type and value: 1 is 1.0 but not ``True``."""
    if isinstance(value, Mapping):
        return {str(k): _canonical(v) for k, v in sorted(value.items())}
    return type(value) is bool, value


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
        self.blocks: dict[str, Mapping[str, Any]] = {}
        #: Filter fields of the screen being checked.
        self.filter_fields: set[str] = set()
        #: Sources the screen being checked reads.
        self.screen_sources: list[Mapping[str, Any]] = []

    def add(self, code: str, path: list[Any], message: str, severity: Severity = "error") -> None:
        self.issues.append(ScreenIssue(code, _pointer(path), message, severity))

    def columns(self, table: str) -> dict[str, Mapping[str, Any]]:
        return {str(c["name"]): c for c in self.tables.get(table, {}).get("columns", [])}

    def run(self) -> list[ScreenIssue]:
        self.check_tables()
        self.check_sources()
        self.check_screens()
        self.check_formats()
        self.check_voice()
        self.check_display()
        for index, table in enumerate(self.doc.get("tables") or []):
            if table["name"] not in self.used_tables:
                self.add(
                    "table_unused",
                    ["tables", index],
                    f"Table {table['name']!r} is not used by any block.",
                    "warning",
                )
        # Errors first: however many warnings there are, none of them hides an error.
        self.issues.sort(key=lambda issue: issue.severity != "error")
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
                if column["name"] in _RESERVED_COLUMNS:
                    self.add(
                        "reserved_column",
                        [*path, "name"],
                        f"{column['name']!r} is added by the platform; choose another name.",
                    )
                if column["type"] == "choice" and not column.get("options"):
                    self.add("choice_without_options", path, "A choice column needs options.")
                if column["type"] != "choice" and "options" in column:
                    self.add(
                        "options_on_non_choice",
                        [*path, "options"],
                        "Only choice columns have options.",
                    )
            self.check_assignment(table, ["tables", t_index, "assignment", "steps"])

    def check_assignment(self, table: Mapping[str, Any], path: list[Any]) -> None:
        """Every step has a time of its own, and a photo of its own if it takes one."""
        columns = self.columns(str(table["name"]))
        seen: set[str] = set()
        for index, step in enumerate(_steps(table)):
            for key, kind in (("column", "datetime"), ("photo", "photo")):
                if key not in step:
                    continue
                name = str(step[key])
                if name in seen:
                    self.add("duplicate_column", [*path, index, key], f"Column {name!r} twice.")
                seen.add(name)
                if columns.get(name, {}).get("type") != kind:
                    self.add(
                        "assignment_step_column",
                        [*path, index, key],
                        f"Table {table['name']!r} needs a column {name!r} of type {kind}.",
                    )
            # A confirmation that goes on to a process names columns like a form (ADR-0113).
            self.form_process(
                {"process": step.get("process"), "table": table["name"]}, columns, [*path, index]
            )
            process = step.get("process")
            if (
                isinstance(process, Mapping)
                and process.get("link")
                and _entry_screen(self.doc, str(table["name"])) is None
            ):
                self.add(
                    "process_link_screen",
                    [*path, index, "process", "link"],
                    f"The link needs a list of the entries of {table['name']!r} to open.",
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
            if previous is not None and _canonical(previous[1]) != _canonical(params):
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
        # Every row carries the platform's own ``id``.
        if field != "id" and field not in self.columns(str(source["table"])):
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
            self.check_only_for(screen, ["screens", s_index, "onlyFor"])
            self.filter_fields = set()
            self.screen_sources = [
                self.sources[key]
                for block in screen["blocks"]
                for key in _block_sources(block)
                if key in self.sources
            ]
            for b_index, block in enumerate(screen["blocks"]):
                path: list[Any] = ["screens", s_index, "blocks", b_index]
                if block["id"] in block_ids:
                    self.add(
                        "duplicate_block_id", [*path, "id"], f"Block id {block['id']!r} twice."
                    )
                block_ids.add(block["id"])
                self.blocks.setdefault(str(block["id"]), block)
                getattr(self, f"block_{block['type']}", lambda _b, _p: None)(block, path)

        if self.doc["screens"] and all("onlyFor" in screen for screen in self.doc["screens"]):
            self.add(
                "screens_all_limited",
                ["screens", 0, "onlyFor"],
                "One screen has to be there for everybody.",
            )

    def check_only_for(self, screen: Mapping[str, Any], path: list[Any]) -> None:
        only = screen.get("onlyFor")
        if only is None or not self.table_ref(str(only["table"]), [*path, "table"]):
            return
        if only["right"] == "assign" and not _steps(self.tables[str(only["table"])]):
            self.add(
                "table_without_assignment",
                [*path, "right"],
                f"The entries of table {only['table']!r} are not assigned to anybody.",
            )
        if "display" in self.doc:
            self.add("display_only_for", path, "A display shows the same to everybody.")

    def block_kpi(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        aggregate = block.get("aggregate", "count")
        if aggregate != "count" and "field" not in block:
            self.add("field_required", path, f"Aggregate {aggregate!r} needs a field.")
        if "field" in block:
            self.table_field(source, str(block["field"]), [*path, "field"])
            self.numeric(source, str(block["field"]), aggregate, [*path, "field"])
        for name in ("compare", "spark"):
            if name in block:
                self.date_field(source, str(block[name]["field"]), [*path, name, "field"])

    def date_field(self, source: Mapping[str, Any] | None, field: str, path: list[Any]) -> None:
        """Periods need a date; the type is only known for the app's own tables."""
        self.table_field(source, field, path)
        column = self.column_type(source, field)
        if column is not None and column not in _DATES:
            self.add("field_not_date", path, f"{field!r} is {column}, not a date.")

    def column_type(self, source: Mapping[str, Any] | None, field: str) -> str | None:
        """Type of a column of a table source; ``None`` when it is not known here."""
        if source is None or source["kind"] != "table":
            return None
        column = self.columns(str(source["table"])).get(field)
        return None if column is None else str(column["type"])

    def block_chart(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        self.table_field(source, str(block["x"]), [*path, "x"])
        aggregate = block.get("aggregate", "count")
        if aggregate != "count" and "y" not in block:
            self.add("field_required", path, f"Aggregate {aggregate!r} needs y.")
        if "y" in block:
            self.table_field(source, str(block["y"]), [*path, "y"])
            self.numeric(source, str(block["y"]), aggregate, [*path, "y"])
        if "plan" in block:
            self.table_field(source, str(block["plan"]), [*path, "plan"])
            self.numeric(source, str(block["plan"]), aggregate, [*path, "plan"])
            if (
                "series" in block
                or "y" not in block
                or aggregate == "count"
                or block.get("chart") in {"pie", "donut", "stacked_bar"}
            ):
                self.add(
                    "plan_not_allowed",
                    [*path, "plan"],
                    "A plan stands beside a sum or average of y, without series, "
                    "in a bar, line or area chart.",
                )
        if aggregate == "avg" and block.get("chart") == "stacked_bar":
            self.add(
                "stacked_average",
                [*path, "aggregate"],
                "Stacked bars add up, and averages cannot be added; choose another chart.",
            )
        if "series" in block:
            self.table_field(source, str(block["series"]), [*path, "series"])
            if block.get("chart") in {"pie", "donut"}:
                self.add(
                    "series_not_allowed",
                    [*path, "series"],
                    "Pie and donut charts show one data set; leave out the series.",
                )
        x_type = self.column_type(source, str(block["x"]))
        if "dateGroup" in block and x_type is not None and x_type not in _DATES:
            self.add(
                "date_group_needs_date",
                [*path, "dateGroup"],
                f"Grouping by period needs a date; {block['x']!r} is {x_type}.",
            )

    def block_filter(self, block: Mapping[str, Any], path: list[Any]) -> None:
        for index, entry in enumerate(block["fields"]):
            field, control = str(entry["field"]), str(entry["control"])
            where = [*path, "fields", index]
            if field in self.filter_fields:
                self.add(
                    "duplicate_filter_field",
                    [*where, "field"],
                    f"The screen already filters by {field!r}.",
                )
            self.filter_fields.add(field)
            types = {self.column_type(s, field) for s in self.screen_sources} - {None}
            # A view or tool may return the field too; its type is not known here.
            only_tables = all(s["kind"] == "table" for s in self.screen_sources)
            if only_tables and not types:
                self.add(
                    "filter_field_unknown",
                    [*where, "field"],
                    f"No block of this screen shows rows with the field {field!r}.",
                    "warning",
                )
            if only_tables and control == "daterange" and types and not types & _DATES:
                self.add("field_not_date", [*where, "control"], f"{field!r} is not a date.")
            if "default" in entry and not _fits_control(control, entry["default"]):
                self.add(
                    "filter_value_mismatch",
                    [*where, "default"],
                    f"This start value does not fit the control {control!r}.",
                )

    def block_status(self, block: Mapping[str, Any], path: list[Any]) -> None:
        source = self.source(str(block["source"]), [*path, "source"])
        for name in ("labelField", "valueField"):
            self.table_field(source, str(block[name]), [*path, name])
        ordered = False
        for index, rule in enumerate(block["rules"]):
            if rule["op"] not in _ORDERED:
                continue
            ordered = True
            if isinstance(rule["value"], bool | str):
                self.add(
                    "status_rule_needs_number",
                    [*path, "rules", index, "value"],
                    f"The comparison {rule['op']!r} needs a number.",
                )
        value_type = self.column_type(source, str(block["valueField"]))
        if ordered and value_type is not None and value_type not in _NUMERIC:
            self.add(
                "field_not_numeric",
                [*path, "valueField"],
                f"The rules compare sizes; {block['valueField']!r} is {value_type}.",
            )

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
        if "file" in block:
            self.table_file(block, source, [*path, "file"])

    def table_file(
        self, block: Mapping[str, Any], source: Mapping[str, Any] | None, path: list[Any]
    ) -> None:
        """An import file for another system is made from an app table (ADR-0114)."""
        file = block["file"]
        if not block.get("export"):
            self.add("file_export", path, "An import file is an export; set export.")
        if source is not None and source["kind"] != "table":
            self.add("file_source", path, "An import file is made from a table of the app.")
            return
        table = str(source["table"]) if source is not None else None
        columns = self.columns(table) if table is not None else {}
        lookup = file.get("lookup")

        def column(name: Any, where: list[Any]) -> None:
            if table is None:
                return
            found = columns.get(str(name))
            if found is None:
                self.add("unknown_column", where, f"Table {table!r} has no column {name!r}.")
            elif found["type"] == "photo":
                self.add("file_column", where, "A photo cannot go into an import file.")
            elif found["type"] == "file":
                self.add("file_column", where, "A file cannot go into an import file.")

        for index, condition in enumerate(file.get("only") or []):
            column(condition["column"], [*path, "only", index, "column"])
        if lookup is not None:
            found = self.source(str(lookup["source"]), [*path, "lookup", "source"])
            self.table_field(found, str(lookup["field"]), [*path, "lookup", "field"])
            column(lookup["column"], [*path, "lookup", "column"])
        for index, entry in enumerate(file["columns"]):
            where = [*path, "columns", index]
            given = [key for key in ("field", "lookup", "value") if key in entry]
            if len(given) != 1:
                self.add(
                    "file_column",
                    where,
                    "A column of the file takes exactly one of field, lookup and value.",
                )
            if "field" in entry:
                column(entry["field"], [*where, "field"])
            if "lookup" in entry and lookup is None:
                self.add("file_column", [*where, "lookup"], "The file looks nothing up (lookup).")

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
            elif name in shown:
                self.add(
                    "duplicate_form_column",
                    [*path, "fields", f_index, "column"],
                    f"The column {name!r} appears twice in the form.",
                )
            elif name in _confirm_columns(self.tables[table]):
                self.add(
                    "confirmation_in_form",
                    [*path, "fields", f_index, "column"],
                    f"The person the entry is assigned to fills {name!r}, not the form.",
                )
            shown.add(name)
        self.form_process(block, columns, path)
        if block.get("offline") is True and _table_class(self.tables[table]) > DataClass.INTERNAL:
            self.add(
                "offline_class",
                [*path, "offline"],
                "Only entries up to the class internal may wait on a device.",
            )
        for name, column in columns.items():
            if column.get("required") and name not in shown:
                self.add(
                    "required_column_missing",
                    [*path, "fields"],
                    f"Required column {name!r} is not in the form.",
                    "warning",
                )

    def form_process(
        self, block: Mapping[str, Any], columns: Mapping[str, Mapping[str, Any]], path: list[Any]
    ) -> None:
        """The hand-over names columns of the table, each process field once (ADR-0104)."""
        process = block.get("process")
        if process is None:
            return
        names: set[str] = set()
        for index, field in enumerate(process["fields"]):
            where = [*path, "process", "fields", index]
            if field["name"] in names:
                self.add(
                    "duplicate_process_field",
                    [*where, "name"],
                    f"The process field {field['name']!r} is filled twice.",
                )
            names.add(field["name"])
            column = columns.get(field["column"])
            if column is None:
                self.add(
                    "unknown_column",
                    [*where, "column"],
                    f"Table {block['table']!r} has no column {field['column']!r}.",
                )
            elif column["type"] == "photo":
                self.add(
                    "process_photo",
                    [*where, "column"],
                    "A photo cannot be handed over to a process; use the link to the entry.",
                )
            elif column["type"] == "file":
                self.add(
                    "process_file",
                    [*where, "column"],
                    "A file cannot be handed over to a process; use the link to the entry.",
                )
        if process.get("link") in names:
            self.add(
                "duplicate_process_field",
                [*path, "process", "link"],
                f"The process field {process['link']!r} is filled twice.",
            )

    def block_requests(self, block: Mapping[str, Any], path: list[Any]) -> None:
        if "table" not in block:
            for key in ("labelColumn", "columns"):
                if key in block:
                    self.add("columns_without_table", [*path, key], "Columns need a table.")
            return
        table = str(block["table"])
        if not self.table_ref(table, [*path, "table"]):
            return
        named: list[tuple[list[Any], str]] = [
            ([*path, "columns", i], str(c)) for i, c in enumerate(block.get("columns") or [])
        ]
        if "labelColumn" in block:
            named.append(([*path, "labelColumn"], str(block["labelColumn"])))
        for where, name in named:
            if name not in self.columns(table):
                self.add("unknown_column", where, f"Table {table!r} has no column {name!r}.")

    def block_assignments(self, block: Mapping[str, Any], path: list[Any]) -> None:
        table = str(block["table"])
        if not self.table_ref(table, [*path, "table"]):
            return
        if not _steps(self.tables[table]):
            self.add(
                "table_without_assignment",
                [*path, "table"],
                f"The entries of table {table!r} are not assigned to anybody.",
            )
        columns = self.columns(table)
        named: list[tuple[list[Any], str]] = [
            ([*path, "columns", i], str(c)) for i, c in enumerate(block.get("columns") or [])
        ]
        named += [
            ([*path, key], str(block[key])) for key in ("labelColumn", "dateColumn") if key in block
        ]
        for where, name in named:
            if name not in columns:
                self.add("unknown_column", where, f"Table {table!r} has no column {name!r}.")
        date = columns.get(str(block.get("dateColumn")))
        if date is not None and date["type"] not in _DATES:
            self.add("assignment_date", [*path, "dateColumn"], "The due date needs a date column.")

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
        unanswered = block.get("unanswered")
        if not isinstance(unanswered, Mapping):
            return
        # A question nobody could answer goes into a text column (ADR-0115).
        table = str(unanswered["table"])
        if not self.table_ref(table, [*path, "unanswered", "table"]):
            return
        name = str(unanswered["column"])
        where = [*path, "unanswered", "column"]
        column = self.columns(table).get(name)
        if column is None:
            self.add("unknown_column", where, f"Table {table!r} has no column {name!r}.")
        elif column["type"] not in {"text", "longtext"}:
            # Steps of an assignment are times, so a question never fills one.
            self.add(
                "question_column_type", where, f"A question needs a text column, not {name!r}."
            )

    def block_workflow(self, block: Mapping[str, Any], path: list[Any]) -> None:
        for index, field in enumerate(block.get("fields") or []):
            where = [*path, "fields", index, "options"]
            if field["type"] == "choice" and not field.get("options"):
                self.add("choice_without_options", where, "A choice field needs options.")
            if field["type"] != "choice" and "options" in field:
                self.add("options_on_non_choice", where, "Only choice fields have options.")

    def document_column(
        self,
        table: str,
        name: Any,
        types: tuple[str, ...],
        taken: set[str],
        path: list[Any],
    ) -> Mapping[str, Any] | None:
        """A setting of a document block that names a column with a fixed purpose."""
        if name is None:
            return None
        if name in taken:
            self.add("duplicate_form_column", path, f"The column {name!r} is used twice.")
        taken.add(str(name))
        column = self.columns(table).get(str(name))
        if column is None:
            self.add("unknown_column", path, f"Table {table!r} has no column {name!r}.")
        elif column["type"] not in types:
            self.add(
                "document_column_type",
                path,
                f"{name!r} is {column['type']}; needed is {' or '.join(types)}.",
            )
        return column

    def document_result(
        self, table: str, name: Any, states: tuple[str, ...], taken: set[str], path: list[Any]
    ) -> None:
        """A column for a result: a text, or a choice that offers every state."""
        result = self.document_column(table, name, ("choice", "text"), taken, path)
        if (
            result is not None
            and result["type"] == "choice"
            and not set(states) <= set(result.get("options") or [])
        ):
            self.add(
                "document_result_options",
                path,
                f"The result needs the options {', '.join(states)}.",
            )

    def document_checks(self, block: Mapping[str, Any], path: list[Any]) -> None:
        """Each check is there once; only the one for dangerous goods has a list of articles."""
        kinds: set[str] = set()
        for index, check in enumerate(block.get("checks") or []):
            where = [*path, "checks", index]
            if check["kind"] in kinds:
                self.add(
                    "document_check_twice",
                    [*where, "kind"],
                    f"The check {check['kind']!r} is there twice.",
                )
            kinds.add(check["kind"])
            articles = check.get("articles")
            if articles is None:
                continue
            if check["kind"] != "dangerous_goods":
                self.add(
                    "document_check_articles",
                    [*where, "articles"],
                    "A list of articles belongs to the check for dangerous goods.",
                )
            name = str(articles["table"])
            if self.table_ref(name, [*where, "articles", "table"]):
                listed: set[str] = set()
                for key in ("articleColumn", "unColumn"):
                    self.document_column(
                        name, articles[key], ("text", "integer"), listed, [*where, "articles", key]
                    )

    def document_unit(
        self, block: Mapping[str, Any], columns: Mapping[str, Any], index: int, path: list[Any]
    ) -> None:
        """The unit of a number stands in another field of the block."""
        field = block["fields"][index]
        name = field.get("unitColumn")
        if name is None:
            return
        where = [*path, "fields", index, "unitColumn"]
        column = columns.get(str(field["column"]))
        unit = columns.get(str(name))
        if column is not None and column["type"] not in _NUMBERS:
            self.add("document_unit", where, f"Only a number has a unit, not {field['column']!r}.")
        elif (
            all(f["column"] != name for f in block["fields"])
            or unit is None
            or unit["type"] not in {"text", "choice"}
        ):
            self.add(
                "document_unit",
                where,
                f"{name!r} has to be a field of this block of the type text or choice.",
            )

    def document_limits(
        self, block: Mapping[str, Any], columns: Mapping[str, Any], path: list[Any]
    ) -> None:
        """The customer's limits fit their fields, and every unit can be compared."""
        fields = {str(f["column"]): f for f in block["fields"]}
        units: dict[str, str] = {}
        for index, rule in enumerate((block.get("limits") or {}).get("rules") or []):
            where = [*path, "limits", "rules", index]
            name = str(rule["field"])
            if name not in fields or name not in columns:
                self.add("limit_field", [*where, "field"], f"{name!r} is no field of this block.")
                continue
            self.limit_value(rule, str(columns[name]["type"]), where)
            unit = rule.get("unit")
            if (unit is None) != (fields[name].get("unitColumn") is None):
                self.add(
                    "limit_unit",
                    [*where, "unit"],
                    f"{name!r} has a field for its unit; name the unit of this limit."
                    if unit is None
                    else f"No field holds the unit of {name!r} (unitColumn), "
                    "so it cannot be compared.",
                )
            elif unit is not None and units.setdefault(name, unit) != unit:
                self.add(
                    "limit_unit",
                    [*where, "unit"],
                    f"The limits of {name!r} need one and the same unit.",
                )

    def document_routes(
        self,
        block: Mapping[str, Any],
        columns: Mapping[str, Any],
        taken: set[str],
        path: list[Any],
    ) -> None:
        """Acceptance routes compare numbers in units that can be compared (ADR-0112)."""
        routes = block.get("routes")
        if routes is None:
            return
        table = str(block["table"])
        where = [*path, "routes"]
        self.document_result(
            table, routes.get("resultColumn"), _LIMIT_STATES, taken, [*where, "resultColumn"]
        )
        for key, kind in (("routeColumn", "text"), ("reasonColumn", "longtext")):
            self.document_column(table, routes.get(key), (kind,), taken, [*where, key])
        if "limits" in block:
            self.add(
                "routes_with_limits",
                [*path, "routes"],
                "A block checks either limits or acceptance routes, not both.",
            )
        fields = {str(f["column"]): f for f in block["fields"]}
        units: dict[str, str] = {}
        names: set[str] = set()
        for index, route in enumerate(routes.get("routes") or []):
            where = [*path, "routes", "routes", index]
            name = str(route["name"]).strip().lower()
            if name in names:
                self.add(
                    "route_twice", [*where, "name"], f"The route {route['name']!r} is there twice."
                )
            names.add(name)
            if not route["limits"]:
                self.add(
                    "route_empty",
                    [*where, "limits"],
                    f"The route {route['name']!r} has no limits and would take everything.",
                )
            seen: set[str] = set()
            for number, limit in enumerate(route["limits"]):
                self.route_limit(
                    limit, fields, columns, seen=seen, units=units, where=[*where, "limits", number]
                )

    def route_limit(
        self,
        limit: Mapping[str, Any],
        fields: Mapping[str, Any],
        columns: Mapping[str, Any],
        *,
        seen: set[str],
        units: dict[str, str],
        where: list[Any],
    ) -> None:
        """One limit of a route: a number field once, a bound, and the unit its field reads."""
        name = str(limit["field"])
        if name not in fields or name not in columns:
            self.add("route_field", [*where, "field"], f"{name!r} is no field of this block.")
            return
        if name in seen:
            self.add("route_field", [*where, "field"], f"The route names {name!r} twice.")
        seen.add(name)
        if columns[name]["type"] not in _NUMBERS:
            self.add(
                "route_field",
                [*where, "field"],
                f"A route compares numbers, not {columns[name]['type']}.",
            )
        low, high = limit.get("min"), limit.get("max")
        if low is None and high is None:
            self.add(
                "route_bound", where, f"The limit of {name!r} needs a highest or lowest value."
            )
        elif low is not None and high is not None and low > high:
            self.add(
                "route_bound",
                [*where, "min"],
                f"The lowest value of {name!r} is above its highest.",
            )
        unit = limit.get("unit")
        if (unit is None) != (fields[name].get("unitColumn") is None):
            self.add(
                "route_unit",
                [*where, "unit"],
                f"{name!r} has a field for its unit; name the unit of this limit."
                if unit is None
                else f"No field holds the unit of {name!r} (unitColumn), so it cannot be compared.",
            )
        elif unit is not None and units.setdefault(name, unit) != unit:
            self.add(
                "route_unit",
                [*where, "unit"],
                f"The limits of {name!r} need one and the same unit.",
            )

    def limit_value(self, rule: Mapping[str, Any], kind: str, where: list[Any]) -> None:
        """Sizes are compared for numbers only, and a value has the type of its field."""
        value = rule["value"]
        expected = (int, float) if kind in _NUMBERS else bool if kind == "boolean" else str
        if rule["op"] != "eq" and kind not in _NUMBERS:
            self.add("limit_op", [*where, "op"], f"{rule['op']!r} compares numbers, not {kind}.")
        elif not isinstance(value, expected) or (kind in _NUMBERS and isinstance(value, bool)):
            self.add("limit_value", [*where, "value"], f"This value does not fit {kind}.")

    def document_lookups(
        self, block: Mapping[str, Any], table: str, taken: set[str], path: list[Any]
    ) -> None:
        """A field matched against a source keeps its words and, once chosen, a key (ADR-0114)."""
        columns = self.columns(table)
        keys = {
            str(f["lookup"]["keyColumn"]): str(f["column"])
            for f in block["fields"]
            if "keyColumn" in f.get("lookup", {})
        }
        for index, field in enumerate(block["fields"]):
            lookup = field.get("lookup")
            if lookup is None:
                continue
            where = [*path, "fields", index, "lookup"]
            name = str(field["column"])
            if name in columns and columns[name]["type"] not in {"text", "longtext"}:
                self.add(
                    "document_lookup",
                    [*path, "fields", index, "column"],
                    f"A field that is looked up keeps the words; {name!r} has to be text.",
                )
            source = self.source(str(lookup["source"]), [*where, "source"])
            for key in ("labelField", "keyField"):
                if key in lookup:
                    self.table_field(source, str(lookup[key]), [*where, key])
            if "keyColumn" in lookup:
                if "keyField" not in lookup:
                    self.add(
                        "document_lookup",
                        [*where, "keyColumn"],
                        "The key column needs the field that holds the key (keyField).",
                    )
                self.document_column(
                    table, lookup["keyColumn"], ("text", "integer"), taken, [*where, "keyColumn"]
                )
            within = lookup.get("within")
            if within is not None:
                self.table_field(source, str(within["field"]), [*where, "within", "field"])
                if keys.get(str(within["column"]), name) == name:
                    self.add(
                        "document_lookup",
                        [*where, "within", "column"],
                        "This has to be the key column of another field of this block.",
                    )

    def block_document(self, block: Mapping[str, Any], path: list[Any]) -> None:
        """Fields, extra columns, checks and limits of a document block (ADR-0103)."""
        self.document_checks(block, path)
        if block.get("input") == "text" and "pageColumn" in block:
            self.add("document_text_page", [*path, "pageColumn"], "A text has no page to keep.")
        table = str(block["table"])
        if not self.table_ref(table, [*path, "table"]):
            return
        columns = self.columns(table)
        taken: set[str] = set()
        for index, field in enumerate(block["fields"]):
            name = str(field["column"])
            where = [*path, "fields", index, "column"]
            if name in taken:
                self.add("duplicate_form_column", where, f"The column {name!r} appears twice.")
            taken.add(name)
            if name not in columns:
                self.add("unknown_column", where, f"Table {table!r} has no column {name!r}.")
            elif columns[name]["type"] in _NOT_READ:
                kind = str(columns[name]["type"])
                self.add(f"document_field_{kind}", where, _NOT_READ[kind].format(name=name))
            self.document_unit(block, columns, index, path)
        self.document_lookups(block, table, taken, path)
        for key, kind in (("pageColumn", "photo"), ("textColumn", "longtext")):
            self.document_column(table, block.get(key), (kind,), taken, [*path, key])
        more = block.get("morePageColumns") or []
        if more and "pageColumn" not in block:
            self.add(
                "document_more_pages",
                [*path, "morePageColumns"],
                "The first page has no column (pageColumn).",
            )
        for index, name in enumerate(more):
            where = [*path, "morePageColumns", index]
            self.document_column(table, name, ("photo",), taken, where)
        self.form_process(block, columns, path)
        for index, check in enumerate(block.get("checks") or []):
            where = [*path, "checks", index]
            self.document_result(
                table, check.get("resultColumn"), _CHECK_STATES, taken, [*where, "resultColumn"]
            )
            self.document_column(
                table, check.get("signsColumn"), ("longtext",), taken, [*where, "signsColumn"]
            )
        self.document_limits(block, columns, path)
        limits = block.get("limits") or {}
        where = [*path, "limits"]
        self.document_result(
            table, limits.get("resultColumn"), _LIMIT_STATES, taken, [*where, "resultColumn"]
        )
        self.document_column(
            table, limits.get("reasonColumn"), ("longtext",), taken, [*where, "reasonColumn"]
        )
        self.document_routes(block, columns, taken, path)
        for name, column in columns.items():
            if column.get("required") and name not in taken:
                self.add(
                    "required_column_missing",
                    [*path, "fields"],
                    f"Required column {name!r} is not filled by this block.",
                    "warning",
                )

    def check_formats(self) -> None:
        """The parts of a value format fit its kind (ADR-0097)."""
        for field, entry in (self.doc.get("formats") or {}).items():
            kind = str(entry["kind"])
            unit = entry.get("unit")
            if unit is not None and kind in _FORMATS_WITHOUT_UNIT:
                self.add(
                    "format_unit_not_allowed",
                    ["formats", field, "unit"],
                    f"The format {kind!r} takes no unit.",
                )
            if unit is not None and kind == "currency" and not _CURRENCY.fullmatch(unit):
                self.add(
                    "format_currency_code",
                    ["formats", field, "unit"],
                    "A currency is a code of three capital letters, for example EUR.",
                )
            if "decimals" in entry and kind in _FORMATS_WITHOUT_DECIMALS:
                self.add(
                    "format_decimals_not_allowed",
                    ["formats", field, "decimals"],
                    f"The format {kind!r} takes no decimals.",
                )

    def check_display(self) -> None:
        """A display app only shows data (ADR-0089)."""
        if "display" not in self.doc:
            return
        for key, source in self.sources.items():
            if source["kind"] == "table" and source["table"] in self.used_tables:
                self.add(
                    "display_table_unfilled",
                    ["sources", key, "table"],
                    f"Nothing in a display app can fill its own table {source['table']!r}, and no "
                    "other app can write into it; read company data instead.",
                    "warning",
                )
        if "voice" in self.doc:
            self.add("display_read_only", ["voice"], "A display app takes no voice commands.")
        for s_index, screen in enumerate(self.doc["screens"]):
            for b_index, block in enumerate(screen["blocks"]):
                path: list[Any] = ["screens", s_index, "blocks", b_index]
                kind = str(block["type"])
                if kind in _DISPLAY_BLOCKS:
                    self.add(
                        "display_read_only",
                        [*path, "type"],
                        f"A display app only shows data; it cannot hold a {kind} block.",
                    )
                for option in _DISPLAY_OPTIONS.get(kind, ()):
                    if block.get(option):
                        self.add(
                            "display_read_only",
                            [*path, option],
                            f"A display app only shows data; {option!r} is not possible.",
                        )

    def check_voice(self) -> None:
        """Voice commands point at existing screens, blocks and fields (ADR-0090)."""
        ids: set[str] = set()
        phrases: set[str] = set()
        for index, command in enumerate((self.doc.get("voice") or {}).get("commands") or []):
            path: list[Any] = ["voice", "commands", index]
            if command["id"] in ids:
                self.add(
                    "duplicate_command_id", [*path, "id"], f"Command id {command['id']!r} twice."
                )
            ids.add(command["id"])
            for p_index, phrase in enumerate(command["phrases"]):
                folded = fold_phrase(phrase)
                where = [*path, "phrases", p_index]
                if not folded:
                    self.add("phrase_empty", where, "The phrase holds no letter or digit.")
                elif folded in phrases:
                    self.add("duplicate_phrase", where, f"The phrase {phrase!r} is used twice.")
                phrases.add(folded)
            self.voice_action(command["action"], [*path, "action"])

    def target(self, name: str, types: tuple[str, ...], path: list[Any]) -> Mapping[str, Any]:
        """The block a command names, or an empty mapping after reporting the problem."""
        block = self.blocks.get(name)
        if block is None or block["type"] not in types:
            self.add("unknown_block", path, f"There is no {' or '.join(types)} block {name!r}.")
            return {}
        return block

    def voice_action(self, action: Mapping[str, Any], path: list[Any]) -> None:
        kind = action["kind"]
        if kind == "screen":
            if action["screen"] not in {s["id"] for s in self.doc["screens"]}:
                self.add(
                    "unknown_screen", [*path, "screen"], f"Unknown screen {action['screen']!r}."
                )
        elif kind == "read":
            self.target(str(action["block"]), ("kpi", "status"), [*path, "block"])
        elif kind == "filter":
            block = self.target(str(action["filter"]), ("filter",), [*path, "filter"])
            entry = next(
                (f for f in block.get("fields", ()) if f["field"] == action["field"]), None
            )
            if block and entry is None:
                self.add(
                    "unknown_filter_field",
                    [*path, "field"],
                    f"The filter {action['filter']!r} has no field {action['field']!r}.",
                )
            # A command names one value, also for a control that takes several.
            if (
                entry is not None
                and entry["control"] in {"daterange", "search"}
                and "value" in action
                and not _fits_control(str(entry["control"]), action["value"])
            ):
                self.add(
                    "filter_value_mismatch",
                    [*path, "value"],
                    f"This value does not fit the control {entry['control']!r}.",
                )
        elif kind == "fill":
            block = self.target(str(action["block"]), ("form",), [*path, "block"])
            if not block:
                return
            column = str(action["column"])
            if column not in {f["column"] for f in block["fields"]}:
                self.add(
                    "unknown_form_field",
                    [*path, "column"],
                    f"The form {action['block']!r} has no field {column!r}.",
                )
                return
            spec = self.columns(str(block["table"])).get(column)
            if spec is not None and spec["type"] in _NOT_SPOKEN:
                self.add(
                    "fill_needs_text",
                    [*path, "column"],
                    f"Spoken words cannot fill {column!r} ({spec['type']}).",
                )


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


def _lookup_sources(block: Mapping[str, Any]) -> list[str]:
    """Sources a block reads to look values up (ADR-0114)."""
    if block.get("type") == "document":
        return [str(f["lookup"]["source"]) for f in block.get("fields") or [] if "lookup" in f]
    lookup = (block.get("file") or {}).get("lookup") if block.get("type") == "table" else None
    return [str(lookup["source"])] if lookup else []


def _read_sources(block: Mapping[str, Any]) -> list[str]:
    """Every source a block reads: what it shows and what it looks values up in."""
    return [*_block_sources(block), *_lookup_sources(block)]


def referenced_views(document: Mapping[str, Any]) -> dict[str, list[str]]:
    """``{view: [source ids]}`` of the view sources blocks actually read."""
    sources: Mapping[str, Any] = document.get("sources") or {}
    result: dict[str, list[str]] = {}
    for block in _blocks(document):
        for key in _read_sources(block):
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
        for key in _read_sources(block):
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


def _steps(table: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    """What the person an entry is assigned to confirms (ADR-0104)."""
    return (table.get("assignment") or {}).get("steps") or ()


def _confirm_columns(table: Mapping[str, Any]) -> list[str]:
    return [str(step[key]) for step in _steps(table) for key in ("column", "photo") if key in step]


def _table_class(table: Mapping[str, Any]) -> DataClass:
    declared = parse_data_class(table.get("class", DataClass.INTERNAL.value))
    if any(c.get("personal") for c in table["columns"]) and declared < DataClass.PERSONAL:
        return DataClass.PERSONAL
    return declared


def _own_list(document: Mapping[str, Any], table: str) -> str | None:
    """The first screen that lists a person's own entries of ``table``."""
    for screen in document["screens"]:
        for block in screen["blocks"]:
            if (block["type"], block.get("table"), block.get("view")) == (
                "assignments",
                table,
                "mine",
            ):
                return str(screen["id"])
    return None


def _entry_screen(document: Mapping[str, Any], table: str) -> str | None:
    """The screen a link to an assigned entry opens: the list of all entries, else the own."""
    found: dict[str, str] = {}
    for screen in document["screens"]:
        for block in screen["blocks"]:
            if block["type"] == "assignments" and block.get("table") == table:
                found.setdefault(str(block.get("view", "mine")), str(screen["id"]))
    return found.get("all", found.get("mine"))


def _step_handovers(table: Mapping[str, Any], screen: str | None) -> list[dict[str, Any]]:
    """Confirmations that hand the entry over to a process (ADR-0113), in manifest form."""
    result: list[dict[str, Any]] = []
    for step in _steps(table):
        process = step.get("process")
        if not isinstance(process, Mapping):
            continue
        item: dict[str, Any] = {
            "step": str(step["column"]),
            "target": str(process["target"]),
            "fields": {str(f["name"]): str(f["column"]) for f in process["fields"]},
        }
        if process.get("link") and screen is not None:
            item["link"] = {"field": str(process["link"]), "screen": screen}
        result.append(item)
    return result


def _store_table(
    table: Mapping[str, Any], own_list: str | None = None, entry_screen: str | None = None
) -> dict[str, Any]:
    columns: list[dict[str, Any]] = []
    for column in table["columns"]:
        out: dict[str, Any] = {"name": column["name"], "type": _COLUMN_TYPES[column["type"]]}
        if column.get("personal"):
            out["personal"] = True
        elif column.get("notPersonal"):
            # The author's declaration goes on to reviewers and the trail (ADR-0061).
            out["not_personal"] = str(column["notPersonal"])
        columns.append(out)
    table_class = _table_class(table)
    result: dict[str, Any] = {"name": table["name"], "class": table_class.value, "columns": columns}
    if (
        table.get("notPersonal")
        and table_class < DataClass.PERSONAL
        and table.get("assignment") is None
    ):
        result["not_personal"] = str(table["notPersonal"])
    if confirm := _confirm_columns(table):
        screen = {} if own_list is None else {"screen": own_list}
        handover = _step_handovers(table, entry_screen)
        result["assignment"] = {
            "confirm": confirm,
            **screen,
            **({"handover": handover} if handover else {}),
        }
    return result


def _flow_targets(block: Mapping[str, Any]) -> list[str]:
    """Flow targets a block names, a form through its process."""
    if block.get("type") in _FLOW_BLOCKS:
        return [str(block["target"])]
    process = block.get("process")
    return [str(process["target"])] if isinstance(process, Mapping) else []


def _step_targets(tables: Sequence[Mapping[str, Any]]) -> list[str]:
    """Flow targets confirmations hand their entries over to (ADR-0113)."""
    return [
        str(step["process"]["target"])
        for table in tables
        for step in _steps(table)
        if isinstance(step.get("process"), Mapping)
    ]


def _valid_document(screens: bytes | None) -> dict[str, Any] | None:
    """The parsed screens file, or ``None`` when it is missing or not well formed."""
    if not screens:
        return None
    try:
        document = json.loads(screens.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    return document if isinstance(document, dict) and not _schema_issues(document) else None


def release_labels(screens: bytes | None) -> dict[str, Any]:
    """What people read instead of the names of tables, columns and stored values.

    The gateway words the shell's confirmations with it (ADR-0104). A file that
    is not well formed has no labels; the names are shown then.
    """
    document = _valid_document(screens)
    if document is None:
        return {"tables": {}, "values": {}}
    return {
        "tables": {
            table["name"]: {
                "label": table.get("label", ""),
                "columns": {c["name"]: c["label"] for c in table["columns"] if "label" in c},
            }
            for table in document.get("tables") or []
        },
        "values": document.get("labels") or {},
    }


def reviewed_screen_facts(screens: bytes | None) -> dict[str, dict[str, str]]:
    """What a screens file decides beyond the looks, for the capability diff.

    ``handover``: ``<target>:<field of the process>`` and the columns it gets.
    ``rule``: ``<block>:<check>``, ``<block>:limits`` and ``<block>:routes`` with their settings.
    ``reading``: ``<block>`` and what a model reads there and where it is kept.
    ``call``: the scope of a function or a process, and every way the blocks call
    it: with which values of which source, which fixed ones, which typed ones.
    ``label``: what people read instead of the name of a table (``orders``), of a
    column (``orders.price``), of an option (``state=ok``) or for a step
    (``orders.done_at:step``); the name itself where there is no label.
    ``value_label``: the same for other stored values (``region=n``).
    None of this is in the manifest, so the manifest alone would let such a
    change go live without a review. A file that is not well formed has no facts;
    the checks refuse it on their own.
    """
    facts: dict[str, dict[str, str]] = {
        name: {} for name in ("handover", "rule", "reading", "call", "label", "value_label")
    }
    document = _valid_document(screens)
    if document is None:
        return facts
    facts["call"] = _calls(document)
    facts["label"], facts["value_label"] = _label_facts(document)
    handed: dict[str, set[str]] = {}
    for block in _blocks(document):
        process = block.get("process")
        if isinstance(process, Mapping):
            name = f"{process['target']}:"
            for item in process["fields"]:
                handed.setdefault(name + item["name"], set()).add(
                    f"{block['table']}.{item['column']}"
                )
            if link := process.get("link"):
                handed.setdefault(name + link, set()).add(f"{block['table']}: link")
        if block.get("type") != "document":
            continue
        for check in block.get("checks") or []:
            facts["rule"][f"{block['id']}:{check['kind']}"] = _fact(check)
        for setting in ("limits", "routes"):
            if rules := block.get(setting):
                facts["rule"][f"{block['id']}:{setting}"] = _fact(
                    {key: value for key, value in rules.items() if key != "title"}
                )
        facts["reading"][str(block["id"])] = _fact(
            {key: block[key] for key in _READING if key in block}
        )
    facts["handover"] = {name: ", ".join(sorted(columns)) for name, columns in handed.items()}
    return facts


def _calls(document: Mapping[str, Any]) -> dict[str, str]:
    """``{scope: every way it is called}``; which block does it is not said, that is looks.

    Scopes are written as ``format_scope`` does, unchecked: the manifest refuses names
    that make no scope, and the comparison looks only at scopes of the manifest.
    """
    sources: Mapping[str, Any] = document.get("sources") or {}
    found: dict[str, set[str]] = {}

    def add(scope: str, how: Mapping[str, Any]) -> None:
        found.setdefault(scope, set()).add(_fact(how))

    for block in _blocks(document):
        for key in _read_sources(block):
            source = sources.get(key)
            if isinstance(source, Mapping) and source["kind"] == "tool":
                typed = {k: block[k] for k in ("questionArg", "searchArg") if k in block}
                scope = f"tool:{source['connector']}/{source['tool']}:read"
                add(scope, {"args": source.get("args") or {}, **typed})
        if block["type"] == "table" and "action" in block:
            action = block["action"]
            how = {"args": action["args"], "rows": sources.get(block["source"])}
            if "undo" in action:
                how["undo"] = action["undo"]
            access = action.get("access", "write")
            add(f"tool:{action['connector']}/{action['tool']}:{access}", how)
        if block["type"] == "workflow":
            # What somebody types goes out under this name, and only the label tells them so.
            typed_in = {
                f["name"]: {k: f[k] for k in ("label", "type", "options") if k in f}
                for f in block.get("fields") or []
            }
            add(f"egress:flow/{block['target']}", {"typed": typed_in})
    return {scope: f"[{','.join(sorted(ways))}]" for scope, ways in found.items()}


def _label_facts(document: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    labels: dict[str, str] = {}
    values: Mapping[str, Mapping[str, str]] = document.get("labels") or {}
    for table in document.get("tables") or []:
        name = table["name"]
        labels[name] = table.get("label", name)
        for column in table["columns"]:
            labels[f"{name}.{column['name']}"] = column.get("label", column["name"])
            for option in column.get("options") or []:
                labels[f"{column['name']}={option}"] = values.get(column["name"], {}).get(
                    option, option
                )
        for step in _steps(table):
            labels[f"{name}.{step['column']}:step"] = step["label"]
    others = {
        key: text
        for field, texts in values.items()
        for value, text in texts.items()
        if (key := f"{field}={value}") not in labels
    }
    return labels, others


#: What a document block sends to the model and where it keeps what came of it.
_READING: Final = (
    "model",
    "input",
    "table",
    "fields",
    "maxPages",
    "pageColumn",
    "morePageColumns",
    "textColumn",
)


def _fact(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _file_class(
    document: Mapping[str, Any], tables: Mapping[str, Mapping[str, Any]]
) -> DataClass | None:
    """The highest class of the tables whose files a form takes or a list shows (ADR-0117)."""
    classes: list[DataClass] = []
    for block in _blocks(document):
        if (
            block.get("type") not in {"form", "requests", "assignments"}
            or block.get("table") not in tables
        ):
            continue
        table = tables[str(block["table"])]
        files = {str(c["name"]) for c in table["columns"] if c["type"] == "file"}
        if block["type"] == "form":
            shown = {str(f["column"]) for f in block.get("fields") or []}
        else:
            # A list of entries without ``columns`` shows them all.
            shown = {str(c) for c in block.get("columns") or files}
        if files & shown:
            classes.append(_table_class(table))
    return max(classes, default=None)


def _photo_class(
    document: Mapping[str, Any], tables: Mapping[str, Mapping[str, Any]]
) -> DataClass | None:
    """The highest class of the tables whose photos a form or a document takes or a list shows."""
    classes: list[DataClass] = []
    for block in _blocks(document):
        if (
            block.get("type") not in {"form", "document", "requests", "assignments"}
            or block.get("table") not in tables
        ):
            continue
        table = tables[str(block["table"])]
        photos = {str(c["name"]) for c in table["columns"] if c["type"] == "photo"}
        if block["type"] == "document" and block.get("input") != "text":
            # The pages are photos, whether a column keeps one or not; a text has none.
            classes.append(_table_class(table))
            continue
        if block["type"] in {"form", "document"}:
            shown = {str(f["column"]) for f in block.get("fields") or []}
        else:
            # A list of entries without ``columns`` shows them all.
            shown = {str(c) for c in block.get("columns") or photos}
            if block["type"] == "assignments":
                shown |= set(_confirm_columns(table))
        if photos & shown:
            classes.append(_table_class(table))
    return max(classes, default=None)


def _offline_tables(
    document: Mapping[str, Any], tables: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Tables whose forms let new entries wait on the device."""
    return sorted(
        {
            str(block["table"])
            for block in _blocks(document)
            if block.get("type") == "form"
            and block.get("offline") is True
            and block.get("table") in tables
        }
    )


def derive_manifest_spec(document: Mapping[str, Any]) -> dict[str, Any]:
    """``{"permissions": [...], "store": {"tables": [...]}}`` derived from a valid document.

    Order is fixed (views by name, tools by connector, flow targets, then store,
    export, photo, file, speech, models of documents) so that the same screens always yield
    byte-identical manifests.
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
    flows = sorted(
        {target for b in _blocks(document) for target in _flow_targets(b)}
        | set(_step_targets(tables))
    )
    if flows:
        permissions.append({"kind": "egress", "channel": "flow", "targets": flows})
    if tables:
        permissions.append({"kind": "store", "tables": [str(t["name"]) for t in tables]})
    if any(b.get("type") == "table" and b.get("export") for b in _blocks(document)):
        permissions.append({"kind": "export", "formats": ["csv"]})
    photo_class = _photo_class(document, by_name)
    if photo_class is not None:
        permissions.append({"kind": "media", "capture": ["photo"], "class": photo_class.value})
    file_class = _file_class(document, by_name)
    if file_class is not None:
        # An entry of its own: photos and files can differ in class.
        permissions.append({"kind": "media", "capture": ["file"], "class": file_class.value})
    voice = document.get("voice")
    if isinstance(voice, Mapping):
        # An entry of its own: photos and spoken words can differ in class.
        spoken = parse_data_class(voice.get("class", DataClass.INTERNAL.value))
        permissions.append({"kind": "media", "capture": ["speech"], "class": spoken.value})
    models = sorted({str(b["model"]) for b in _blocks(document) if b.get("type") == "document"})
    if models:
        # The pages are the app's data: without it nothing above public reaches the model.
        permissions.append({"kind": "llm", "models": models, "with_data": True})
    derived: dict[str, Any] = {
        "permissions": permissions,
        "store": {
            "tables": [
                _store_table(
                    t,
                    _own_list(document, str(t["name"])),
                    _entry_screen(document, str(t["name"])),
                )
                for t in tables
            ]
        },
    }
    offline = _offline_tables(document, by_name)
    if offline:
        derived["offline"] = {"tables": offline}
    return derived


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
    wanted = (derived.get("offline") or {}).get("tables") or []
    if wanted:
        # Tables somebody named by hand stay; a form only adds its own.
        named = (spec.get("offline") or {}).get("tables") or []
        spec["offline"] = {"tables": [*named, *(t for t in wanted if t not in named)]}
    offline = spec.get("offline")
    if isinstance(offline, dict):
        names = {t["name"] for t in derived["store"]["tables"]}
        remaining = [t for t in offline.get("tables") or [] if t in names]
        if remaining:
            offline["tables"] = remaining
        else:
            spec.pop("offline")
    return result
