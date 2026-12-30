"""What the builder model learns about the catalog (grounding, ADR-0008, ADR-0021).

A model that only knows source *names* guesses fields, parameters and
arguments, and the result fails at run time. This module gives it, for the
sources the author may use, what it needs to use them correctly:

* views: purpose, data class, typed parameters (required, enum), result
  columns with type and class, whether the view aggregates;
* tools: description, data class, maximum access and the top-level
  arguments with type, enum and required;
* up to five **synthetic** sample rows per view, only for views whose data
  class (and every column class) is at most ``internal`` (ADR-0008). They come
  from the draft's own fixtures (``fixtures/gateway.json``, synthetic by
  rule) or are generated from the column types; production data never is.

The catalog can be large, so entries are ranked against the request and only
the best ``k`` are described in full; the rest are listed by name, so that
the model never has to invent one.

The facts come from two places: the gateway's policy bundle (always there;
group-filtered as before) and, when the control plane answers, the author's
manifest options (column types, tool input schemas, purposes). Whether the
author may *request* a scope is decided here with the same author-ceiling
check that judges the proposal afterwards.

Deliberately never included: view queries, data-source settings, connector
URLs, token-exchange settings, secret references, and sources the author
does not hold the groups for.
"""

from __future__ import annotations

import json
import re
import zlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Final

from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.principal import Principal
from papaia_studio_core.scopes import Scope
from papaia_studio_gateway.controlplane import PolicyBundle, ToolConfig, ViewConfig

__all__ = [
    "MAX_SAMPLE_ROWS",
    "SAMPLE_MAX_CLASS",
    "Grounding",
    "ground",
    "synthetic_rows",
    "tokens",
]

MAX_SAMPLE_ROWS: Final = 5
#: Highest class whose (synthetic) sample rows reach the builder model (ADR-0008).
SAMPLE_MAX_CLASS: Final = DataClass.INTERNAL
DEFAULT_TOP_K: Final = 6
_FIXTURES = "fixtures/gateway.json"
_WORD = re.compile(r"[a-z0-9äöüß]+")
_STOP: Final = frozenset(
    [
        "and",
        "the",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "show",
        "list",
        "make",
        "app",
        "all",
        "der",
        "die",
        "das",
        "und",
        "mit",
        "für",
        "von",
        "ein",
        "eine",
        "einen",
        "einer",
        "zum",
        "zur",
        "den",
        "dem",
        "des",
        "ich",
        "wir",
        "mir",
        "uns",
        "bitte",
        "soll",
    ]
)
_DATE_HINT = re.compile(
    r"(date|datum|_on$|_at$|_am$|^day$|^tag$|deadline|frist|^created$|^erstellt$)"
)
_MONTH_HINT = re.compile(r"(month|monat|period|periode)")
_DECIMAL_HINT = re.compile(
    r"(amount|total|sum|betrag|price|preis|revenue|umsatz|cost|kosten|value|wert|eur)"
)
_INTEGER_HINT = re.compile(
    r"(count|^n$|orders|anzahl|qty|menge|number|nummer|days|tage|stock|bestand|quantity)"
)
_BOOL_HINT = re.compile(r"(^is_|^has_|^done$|^active$|^erledigt$|^ok$)")

#: ``(scope, data class) -> reason`` when the author may not request it, else ``None``.
CeilingCheck = Callable[[Scope], str | None]


def tokens(text: str) -> list[str]:
    """Lower-case words of ``text`` without stop words (names split at ``-_.``)."""
    words = _WORD.findall(text.lower().replace("-", " ").replace("_", " ").replace(".", " "))
    return [w for w in words if len(w) > 2 and w not in _STOP]  # noqa: PLR2004


def _match(a: str, b: str) -> bool:
    """Loose word match for plurals and compounds (``auftrag``/``aufträge``, ``order``)."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 4 and (long_.startswith(short) or short[:5] == long_[:5])  # noqa: PLR2004


def _score(request: list[str], weighted: Iterable[tuple[str, int]]) -> int:
    score = 0
    for text, weight in weighted:
        words = tokens(text)
        score += weight * sum(1 for r in request if any(_match(r, w) for w in words))
    return score


def _infer_type(name: str) -> str:
    lower = name.lower()
    if _BOOL_HINT.search(lower):
        return "boolean"
    if _MONTH_HINT.search(lower):
        return "month"
    if _DATE_HINT.search(lower):
        return "date"
    if _DECIMAL_HINT.search(lower):
        return "decimal"
    if _INTEGER_HINT.search(lower):
        return "integer"
    return "text"


def _day(seed: int, offset: int) -> str:
    return (date(2026, 1, 5) + timedelta(days=seed % 20 + offset)).isoformat()


#: Invented value for ``(column name, row index, seed)`` per (normalised) column type.
_VALUES: Final[dict[str, Callable[[str, int, int], Any]]] = {
    "integer": lambda _n, i, s: 3 + (s % 7) + i * 4,
    "decimal": lambda _n, i, s: round(1250.5 + (s % 900) + i * 317.25, 2),
    "boolean": lambda _n, i, _s: i % 2 == 0,
    "month": lambda _n, i, _s: f"2026-{i + 1:02d}",
    "date": lambda _n, i, s: _day(s, 7 * i),
    "datetime": lambda _n, i, s: f"{_day(s, i)}T08:{15 * (i % 4):02d}:00Z",
    "text": lambda n, i, _s: f"{n.replace('_', ' ')} {chr(65 + i)}",
}
_ALIASES: Final = {
    "int": "integer",
    "bigint": "integer",
    "number": "decimal",
    "numeric": "decimal",
    "float": "decimal",
    "money": "decimal",
    "bool": "boolean",
    "timestamp": "datetime",
}


def _value(name: str, kind: str, index: int, seed: int) -> Any:
    produce = _VALUES.get(_ALIASES.get(kind, kind), _VALUES["text"])
    return produce(name, index, seed)


def synthetic_rows(
    view: str, columns: list[dict[str, Any]], count: int = 3
) -> list[dict[str, Any]]:
    """Invented rows from column names and types (deterministic per view)."""
    seed = zlib.crc32(view.encode("utf-8"))
    rows: list[dict[str, Any]] = []
    for index in range(min(count, MAX_SAMPLE_ROWS)):
        row: dict[str, Any] = {}
        for column in columns:
            name = str(column["name"])
            kind = str(column.get("type") or _infer_type(name)).lower()
            row[name] = _value(name, kind, index, seed)
        rows.append(row)
    return rows


def _fixture_rows(files: Mapping[str, bytes]) -> dict[str, list[dict[str, Any]]]:
    """``{view: rows}`` from the draft's fixtures (synthetic by the platform's rules)."""
    raw = files.get(_FIXTURES)
    if raw is None or len(raw) > 512 * 1024:  # noqa: PLR2004
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    views = data.get("views") if isinstance(data, dict) else None
    if not isinstance(views, dict):
        return {}
    result: dict[str, list[dict[str, Any]]] = {}
    for name, entry in views.items():
        payload = entry.get("result", entry) if isinstance(entry, dict) else entry
        rows = payload.get("rows") if isinstance(payload, dict) else payload
        if isinstance(rows, list):
            result[str(name)] = [r for r in rows if isinstance(r, dict)][:MAX_SAMPLE_ROWS]
    return result


def _option_index(options: Mapping[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    views: dict[str, Any] = {}
    tools: dict[str, Any] = {}
    if not options:
        return views, tools
    for view in options.get("views") or []:
        if isinstance(view, dict) and view.get("name"):
            views[str(view["name"])] = view
    for connector in options.get("connectors") or []:
        if not isinstance(connector, dict):
            continue
        for tool in connector.get("tools") or []:
            if isinstance(tool, dict) and tool.get("name"):
                tools[f"{connector.get('name')}/{tool['name']}"] = tool
    return views, tools


@dataclass(slots=True)
class Grounding:
    """Sources described for one request, plus the names of all usable ones."""

    views: list[dict[str, Any]] = field(default_factory=list)
    tools: list[dict[str, Any]] = field(default_factory=list)
    other_views: list[str] = field(default_factory=list)
    other_tools: list[str] = field(default_factory=list)
    llm_models: list[dict[str, Any]] = field(default_factory=list)
    #: Every view the author may request (described or not); the screens post-check uses it.
    allowed_views: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Read-only tools the author may request, keyed ``connector/tool`` (block apps).
    allowed_tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Flow targets that start a process and that the author may request (ADR-0095).
    allowed_processes: list[str] = field(default_factory=list)
    #: Aliases that read images and that the author may use (ADR-0103).
    image_models: list[str] = field(default_factory=list)
    #: Views the author holds the groups for but may not request (reason code).
    unavailable_views: dict[str, str] = field(default_factory=dict)

    def to_prompt(self) -> dict[str, Any]:
        """The JSON the model sees."""
        result: dict[str, Any] = {
            "views": self.views,
            "tools": self.tools,
            "llm_models": self.llm_models,
            "note": "sample_rows are invented examples of the row shape, never real data.",
        }
        if self.other_views:
            result["other_views"] = self.other_views
        if self.other_tools:
            result["other_tools"] = self.other_tools
        return result


def _view_columns(
    names: Iterable[str], option: Mapping[str, Any] | None, classes: Mapping[str, str]
) -> list[dict[str, Any]]:
    typed = {
        str(c.get("name")): c
        for c in (option or {}).get("columns") or []
        if isinstance(c, dict) and c.get("name")
    }
    ordered = list(dict.fromkeys([*names, *typed]))
    columns: list[dict[str, Any]] = []
    for name in ordered:
        column: dict[str, Any] = {"name": name}
        declared = typed.get(name, {}).get("type")
        column["type"] = declared or _infer_type(name)
        if not declared:
            column["type_inferred"] = True
        cls = classes.get(name) or typed.get(name, {}).get("data_class")
        if cls:
            column["data_class"] = parse_data_class(cls).value
        columns.append(column)
    return columns


def _visible(required: Iterable[str], groups: frozenset[str]) -> bool:
    needed = frozenset(required)
    return not needed or not needed.isdisjoint(groups)


def _view_entry(
    view: ViewConfig, option: Mapping[str, Any] | None, fixtures: Mapping[str, list[Any]]
) -> dict[str, Any]:
    data_class = parse_data_class(view.data_class)
    entry: dict[str, Any] = {
        "view": view.name,
        "data_class": data_class.value,
        "aggregating": view.aggregating,
    }
    if option and option.get("purpose"):
        entry["purpose"] = str(option["purpose"])[:300]
    entry["params"] = [
        {
            "name": name,
            "type": spec.type,
            "required": spec.required,
            **({"enum": list(spec.enum)} if spec.enum else {}),
        }
        for name, spec in sorted(view.params.items())
    ]
    columns = _view_columns(view.columns, option, view.column_classes)
    entry["columns"] = columns
    column_classes = [parse_data_class(c["data_class"]) for c in columns if "data_class" in c]
    if columns and max([data_class, *column_classes]) <= SAMPLE_MAX_CLASS:
        rows = fixtures.get(view.name) or synthetic_rows(view.name, columns)
        entry["sample_rows"] = rows[:MAX_SAMPLE_ROWS]
    return entry


def _tool_entry(connector: str, tool: ToolConfig, option: Mapping[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = {
        "connector": connector,
        "tool": tool.name,
        "data_class": parse_data_class(tool.data_class).value,
        "max_access": tool.max_access.value,
    }
    if option.get("description"):
        item["description"] = str(option["description"])[:300]
    schema = option.get("input_schema")
    if isinstance(schema, dict) and schema.get("properties"):
        item["input"] = schema
    else:
        names = sorted(tool.input_properties or ())
        item["input"] = {"properties": {n: {"type": None} for n in names}, "required": []}
    return item


def ground(
    bundle: PolicyBundle,
    author: Principal,
    *,
    request: str,
    ceiling: CeilingCheck,
    options: Mapping[str, Any] | None = None,
    files: Mapping[str, bytes] | None = None,
    top_k: int = DEFAULT_TOP_K,
) -> Grounding:
    """Rank and describe the sources ``author`` may use for ``request``."""
    words = tokens(request)
    view_options, tool_options = _option_index(options)
    fixtures = _fixture_rows(files or {})
    grounding = Grounding()

    scored_views: list[tuple[int, str, dict[str, Any]]] = []
    for view in bundle.views:
        if not _visible(view.required_groups, author.groups):
            continue
        refusal = ceiling(Scope.view(view.name))
        if refusal is not None:
            # Visible to the author (groups held), but not requestable yet.
            grounding.unavailable_views[view.name] = refusal
            continue
        entry = _view_entry(view, view_options.get(view.name), fixtures)
        grounding.allowed_views[view.name] = entry
        names = " ".join(c["name"] for c in entry["columns"])
        weighted = [(view.name, 3), (str(entry.get("purpose", "")), 1), (names, 2)]
        scored_views.append((_score(words, weighted), view.name, entry))

    scored_tools: list[tuple[int, str, dict[str, Any]]] = []
    for connector in bundle.connectors:
        if connector.state != "active":
            continue
        for tool in connector.tools:
            if not _visible(tool.required_groups, author.groups):
                continue
            if ceiling(Scope.tool(connector.id, tool.name)) is not None:
                continue
            key = f"{connector.id}/{tool.name}"
            item = _tool_entry(connector.id, tool, tool_options.get(key) or {})
            if item["max_access"] == "read":
                grounding.allowed_tools[key] = item
            weighted = [(tool.name, 3), (connector.id, 2), (str(item.get("description", "")), 1)]
            scored_tools.append((_score(words, weighted), key, item))

    for scored, described, others in (
        (scored_views, grounding.views, grounding.other_views),
        (scored_tools, grounding.tools, grounding.other_tools),
    ):
        scored.sort(key=lambda s: (-s[0], s[1]))
        described.extend(e for _, _, e in scored[:top_k])
        others.extend(name for _, name, _ in scored[top_k:])

    grounding.allowed_processes = sorted(
        target.target
        for target in bundle.egress_targets
        if target.channel == "flow"
        and target.mode == "start"
        and ceiling(Scope.egress("flow", target.target)) is None
    )
    grounding.llm_models = [
        {"model": m.alias}
        for m in bundle.llm_models
        if m.state == "active" and _visible(m.required_groups, author.groups)
    ]
    grounding.image_models = sorted(
        m.alias
        for m in bundle.llm_models
        if m.state == "active"
        and _visible(m.required_groups, author.groups)
        and any(b.images for b in m.backends)
    )
    return grounding
