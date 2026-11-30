"""OData dialect of REST data views: read-only entity sets of OData v2/v4 services.

Many business systems (for example Microsoft Dynamics 365 or Business Central)
publish OData v2 or v4 services. A REST
data source with ``dialect: odata`` reads one entity set per view:

* the view's ``query`` is the entity-set path below the source's base URL;
  query strings, ``$batch``, ``$value`` and HTTP verbs in the path are refused,
  because the gateway only ever reads;
* ``$select`` lists the view's declared columns;
* ``$filter`` is built from the view parameters as ``<name> eq <literal>``
  joined by ``and``; literals are escaped per OData (strings in single quotes
  with quotes doubled, ISO dates, numbers, booleans), so a parameter value can
  never become filter syntax;
* ``$top`` is ``max_rows + 1`` and ``$format=json``; server-driven paging
  (``__next`` in v2, ``@odata.nextLink`` in v4) is followed until the row cap,
  only on the same origin and below the base path.

Results are read from ``d.results`` (v2), ``d`` as a list (v2) or ``value``
(v4); v2 metadata members (``__metadata``) are dropped.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import httpx

__all__ = [
    "MAX_PAGES",
    "ODataError",
    "build_filter",
    "check_entity_path",
    "literal",
    "next_link",
    "query_string",
    "rows_of",
]

MAX_PAGES = 50
_FORBIDDEN_PATH = re.compile(r"\$batch|\$value|\$links|\$ref|[?#\s]", re.IGNORECASE)
_VERB = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|MERGE)\b", re.IGNORECASE)
_PROPERTY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


class ODataError(ValueError):
    """The view or the service answer does not fit the read-only OData pattern."""


def check_entity_path(path: str) -> str:
    """The entity-set path, or :class:`ODataError` for anything but a plain read."""
    if _VERB.match(path.strip()):
        raise ODataError("OData views read entity sets; HTTP verbs are not allowed")
    if (
        not path.startswith("/")
        or path.startswith("//")
        or ".." in path
        or "\\" in path
        or _FORBIDDEN_PATH.search(path)
    ):
        raise ODataError("OData view path must be a plain entity-set path")
    return path


def literal(value: Any, *, version: str) -> str:
    """An OData literal for ``value``; raises for types that have none."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ODataError("non-finite numbers have no OData literal")
        return repr(value)
    if isinstance(value, dt.datetime):
        raise ODataError("date-time parameters are not supported; use dates")
    if isinstance(value, dt.date):
        iso = value.isoformat()
        return f"datetime'{iso}T00:00:00'" if version == "2" else iso
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    raise ODataError("parameter type has no OData literal")


def build_filter(params: Mapping[str, Any], *, version: str) -> str | None:
    """``$filter`` from bound parameters (``None`` values are left out)."""
    parts = []
    for name in sorted(params):
        value = params[name]
        if value is None:
            continue
        if not _PROPERTY.fullmatch(name):
            raise ODataError("parameter name is not an OData property name")
        parts.append(f"{name} eq {literal(value, version=version)}")
    return " and ".join(parts) if parts else None


def query_string(
    columns: tuple[str, ...], params: Mapping[str, Any], *, top: int, version: str
) -> str:
    """The encoded query string of the first page."""
    items: list[tuple[str, str]] = []
    if columns:
        items.append(("$select", ",".join(columns)))
    flt = build_filter(params, version=version)
    if flt is not None:
        items.append(("$filter", flt))
    items += [("$top", str(top)), ("$format", "json")]
    return "&".join(f"{k}={quote(v, safe=',$')}" for k, v in items)


def rows_of(document: Any) -> list[dict[str, Any]]:
    """Entity rows of a v2 or v4 answer (metadata members removed)."""
    data: Any
    if isinstance(document, dict) and "value" in document:
        data = document["value"]
    elif isinstance(document, dict) and isinstance(document.get("d"), dict):
        data = document["d"].get("results")
    elif isinstance(document, dict) and isinstance(document.get("d"), list):
        data = document["d"]
    else:
        raise ODataError("answer is not an OData collection")
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ODataError("answer is not a list of entities")
    return [
        {str(k): v for k, v in row.items() if not str(k).startswith(("__", "@odata."))}
        for row in data
    ]


def next_link(document: Any, *, base_url: str) -> str | None:
    """The next page's URL, only on the base URL's origin and below its path."""
    link: Any = None
    if isinstance(document, dict):
        link = document.get("@odata.nextLink")
        inner = document.get("d")
        if link is None and isinstance(inner, dict):
            link = inner.get("__next")
    if not isinstance(link, str) or not link:
        return None
    base = httpx.URL(base_url)
    target = base.join(link)
    if (target.scheme, target.host, target.port) != (base.scheme, base.host, base.port):
        raise ODataError("next link leaves the service origin")
    if not target.path.startswith(base.path.rstrip("/") + "/"):
        raise ODataError("next link leaves the service path")
    return str(target)
