"""Handover from papaia Data: ``papaia.data-handover/1`` (S-15, D-04, RE-28).

Data hands one analysis version to Studio as a versioned reference without
data. The authoritative schema lives in papaia-data
(``schemas/data-handover-1.json``); Studio carries a byte copy in
``schema/data-handover-1.json`` and pins its digest in
``schema/data-handover-1.digest``. The digest is ``sha256:`` over the RFC 8785
canonical form of the schema, the same value the kit's ``handover`` suite and
Data's CI compute. A copy whose digest differs from the pin is never used:
:func:`handover_schema` raises and no handover is accepted.

:func:`validate_handover` checks one object at the boundary. The refusal
reasons are stable and carry no values:

* ``unknown_version``: ``contract_version`` is missing or not this contract;
* ``forbidden_field``: a field that would carry data (``rows``, ``query``,
  ``token``, ``credentials``, ``fetch_url``) is present;
* ``schema``: anything else the schema refuses, with its JSON pointer.

:func:`draft_screens` turns an accepted object into the block app of the
private draft: one block per proposed chart, each bound to a ``data`` source
holding the metric's identifier and version, the dimensions and the filters.
Nothing in the draft is a result value or a query.
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
from collections.abc import Mapping
from importlib import resources
from typing import Any, Final

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

__all__ = [
    "CONTRACT_VERSION",
    "ERROR_CODE",
    "FORBIDDEN_FIELDS",
    "HandoverInvalidError",
    "HandoverSchemaError",
    "canonical_json",
    "data_bindings",
    "draft_screens",
    "from_reference",
    "handover_bindings",
    "handover_schema",
    "pinned_digest",
    "release_data_metrics",
    "schema_digest",
    "validate_handover",
]

CONTRACT_VERSION: Final = "papaia.data-handover/1"
#: Error code of every refused handover object (422 ``invalid_input``).
ERROR_CODE: Final = "STUDIO-HANDOVER-001"
#: Fields that would carry data; named in the refusal instead of a schema message.
FORBIDDEN_FIELDS: Final = ("rows", "query", "token", "credentials", "fetch_url")
_SCHEMA_FILE: Final = "data-handover-1.json"
_DIGEST_FILE: Final = "data-handover-1.digest"

#: Chart kinds of the contract -> block of the screens format.
_CHART_KINDS: Final = {"balken": "bar", "linie": "line"}
#: Longest values the screens format takes (labels, titles, field names).
_MAX_LABEL: Final = 120
_MAX_FIELD: Final = 128


class HandoverSchemaError(RuntimeError):
    """The schema copy does not match the pinned digest; no handover is accepted."""


class HandoverInvalidError(ValueError):
    """A handover object is refused; ``reason`` and ``pointer`` name no value."""

    def __init__(self, reason: str, pointer: str) -> None:
        super().__init__(f"{ERROR_CODE}: {reason} at {pointer or '/'}")
        self.reason = reason
        self.pointer = pointer


# -- canonical form and digest -------------------------------------------------------------


def _canonical(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        # RFC 8785 serialises numbers like ECMAScript; integral values are
        # the only ones a schema of this contract holds.
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError("number without an exact canonical form")
        return str(int(value))
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(_canonical(v) for v in value) + "]"
    if isinstance(value, dict):
        keys = sorted(value, key=lambda k: str(k).encode("utf-16-be"))
        return "{" + ",".join(f"{_canonical(str(k))}:{_canonical(value[k])}" for k in keys) + "}"
    raise ValueError(f"value of type {type(value).__name__} has no canonical form")


def canonical_json(value: Any) -> bytes:
    """RFC 8785 canonical UTF-8 form of a JSON value (strings, integers, literals)."""
    return _canonical(value).encode("utf-8")


def schema_digest(document: Any) -> str:
    """``sha256:<hex>`` over the canonical form (independent of formatting)."""
    return "sha256:" + hashlib.sha256(canonical_json(document)).hexdigest()


def _schema_text(name: str) -> str:
    return resources.files("papaia_studio_core").joinpath("schema", name).read_text("utf-8")


def pinned_digest() -> str:
    """The digest Studio pins for ``papaia.data-handover/1``."""
    return _schema_text(_DIGEST_FILE).strip()


@functools.cache
def handover_schema() -> dict[str, Any]:
    """The schema copy, after checking it against the pin and the contract version."""
    schema: dict[str, Any] = json.loads(_schema_text(_SCHEMA_FILE))
    if schema_digest(schema) != pinned_digest():
        raise HandoverSchemaError("schema copy does not match the pinned digest")
    contract = schema.get("properties", {}).get("contract_version")
    if contract != {"const": CONTRACT_VERSION} or schema.get("additionalProperties") is not False:
        raise HandoverSchemaError("schema copy is not the one of this contract version")
    Draft202012Validator.check_schema(schema)
    return schema


_VALIDATORS: dict[int, Draft202012Validator] = {}


def _validator(schema: dict[str, Any]) -> Draft202012Validator:
    """One validator per checked schema object (the cached copy in practice)."""
    found = _VALIDATORS.get(id(schema))
    if found is None:
        found = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
        _VALIDATORS.clear()
        _VALIDATORS[id(schema)] = found
    return found


# -- validation -------------------------------------------------------------------------------


def _pointer(parts: Any) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _deepest(error: ValidationError) -> ValidationError:
    """For ``oneOf``/``anyOf`` failures the error that went deepest into the value."""
    best = error
    for sub in error.context or ():
        candidate = _deepest(sub)
        if len(candidate.absolute_path) > len(best.absolute_path):
            best = candidate
    return best


def validate_handover(document: Any) -> dict[str, Any]:
    """The object when it is a valid ``papaia.data-handover/1``; raises otherwise."""
    if not isinstance(document, dict):
        raise HandoverInvalidError("schema", "")
    validator = _validator(handover_schema())
    # The version is judged first: a later contract may legitimately carry
    # fields this one refuses, and the refusal should say so plainly.
    if document.get("contract_version") != CONTRACT_VERSION:
        raise HandoverInvalidError("unknown_version", "/contract_version")
    for name in FORBIDDEN_FIELDS:
        if name in document:
            raise HandoverInvalidError("forbidden_field", f"/{name}")
    errors = sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path))
    if errors:
        raise HandoverInvalidError("schema", _pointer(_deepest(errors[0]).absolute_path))
    return document


# -- draft --------------------------------------------------------------------------------


def from_reference(analysis: Mapping[str, Any]) -> str:
    """The ``from=`` value of the way back: ``data:analysis:<id>~<version>``."""
    return f"data:analysis:{analysis['id']}~{int(analysis['version'])}"


def _binding(chart: Mapping[str, Any]) -> dict[str, Any]:
    source: dict[str, Any] = {
        "kind": "data",
        "metric": {"id": str(chart["metric"]["id"]), "version": int(chart["metric"]["version"])},
    }
    if chart.get("dimensions"):
        source["dimensions"] = [str(d) for d in chart["dimensions"]]
    if chart.get("filters"):
        source["filters"] = [dict(f) for f in chart["filters"]]
    return source


def handover_bindings(handover: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One ``data`` source per proposed chart, in the order of ``charts``."""
    return [_binding(chart) for chart in handover["charts"]]


def data_bindings(screens: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The ``data`` sources of a block app, ordered by source id (``m1``, ``m2``, ...)."""
    sources = screens.get("sources") or {}
    keyed = [
        (key, dict(source))
        for key, source in sources.items()
        if isinstance(source, Mapping) and source.get("kind") == "data"
    ]
    keyed.sort(key=lambda item: (len(item[0]), item[0]))
    return [source for _, source in keyed]


_SOURCE_KEYS: Final = frozenset({"kind", "metric", "dimensions", "filters"})
_FILTER_KEYS: Final = frozenset({"field", "op", "value", "viewer_changeable"})
_FILTER_OPS: Final = frozenset({"eq", "in", "between", "gte", "lte"})
_MAX_ID: Final = 200


def _text(value: Any, limit: int = _MAX_ID) -> bool:
    return isinstance(value, str) and 0 < len(value) <= limit


def _runtime_binding(source: Mapping[str, Any]) -> dict[str, Any] | None:
    """The selection of one ``data`` source as the gateway compares it, or ``None``."""
    metric = source.get("metric")
    dimensions = source.get("dimensions", [])
    filters = source.get("filters", [])
    if (
        not set(source) <= _SOURCE_KEYS
        or not isinstance(metric, Mapping)
        or set(metric) != {"id", "version"}
        or not _text(metric["id"])
        or isinstance(metric["version"], bool)
        or not isinstance(metric["version"], int)
        or metric["version"] < 1
        or not isinstance(dimensions, list)
        or not all(_text(d) for d in dimensions)
        or not isinstance(filters, list)
    ):
        return None
    for item in filters:
        if (
            not isinstance(item, Mapping)
            or not set(item) <= _FILTER_KEYS
            or not _text(item.get("field"))
            or item.get("op") not in _FILTER_OPS
            or not isinstance(item.get("viewer_changeable"), bool)
        ):
            return None
    return {
        "metric": {"id": metric["id"], "version": metric["version"]},
        "dimensions": list(dimensions),
        "filters": [dict(f) for f in filters],
    }


def release_data_metrics(screens: bytes | None) -> list[dict[str, Any]]:
    """The Data selections a release's ``app.screens.json`` binds, each once (S-16).

    The gateway reads a Data metric for an app only when the request equals one
    of these selections (metric id and version, dimensions, filters), so an app
    reads what its reviewed release shows and nothing else. A source that is not
    well formed binds nothing.
    """
    if not screens:
        return []
    try:
        document = json.loads(screens.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return []
    sources = document.get("sources") if isinstance(document, dict) else None
    if not isinstance(sources, dict):
        return []
    found: list[dict[str, Any]] = []
    for source in data_bindings({"sources": sources}):
        binding = _runtime_binding(source)
        if binding is not None and binding not in found:
            found.append(binding)
    return found


def _block(index: int, chart: Mapping[str, Any], source: str) -> dict[str, Any]:
    name = str(chart["metric"]["id"])[:_MAX_LABEL]
    block_id = f"b{index}"
    dimensions = [str(d) for d in chart.get("dimensions") or []]
    kind = str(chart["kind"])
    if kind == "tabelle":
        return {"id": block_id, "type": "table", "source": source, "title": name}
    if kind in _CHART_KINDS and dimensions and len(dimensions[0]) <= _MAX_FIELD:
        return {
            "id": block_id,
            "type": "chart",
            "source": source,
            "title": name,
            "chart": _CHART_KINDS[kind],
            "x": dimensions[0],
        }
    if kind in _CHART_KINDS and dimensions:
        # A dimension name longer than a chart axis takes: the figures as a table.
        return {"id": block_id, "type": "table", "source": source, "title": name}
    # ``kachel``, or a chart without a dimension: one key figure.
    return {"id": block_id, "type": "kpi", "source": source, "label": name}


def draft_screens(handover: Mapping[str, Any]) -> dict[str, Any]:
    """The block app of the private draft: one block per chart, bound by id and version."""
    sources: dict[str, Any] = {}
    blocks: list[dict[str, Any]] = []
    for index, chart in enumerate(handover["charts"], start=1):
        key = f"m{index}"
        sources[key] = _binding(chart)
        blocks.append(_block(index, chart, key))
    return {
        "version": 1,
        "sources": sources,
        "screens": [{"id": "main", "title": str(handover["title"])[:_MAX_LABEL], "blocks": blocks}],
    }
