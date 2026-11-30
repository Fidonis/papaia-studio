"""Power BI semantic models as data views (C9).

Many organisations already maintain curated semantic models (datasets) in
Power BI, including row-level security. A data source with ``kind: powerbi``
reuses one dataset: the view's ``query`` is a DAX query sent to the
``executeQueries`` endpoint with the *person's* token (``identity: user_token``,
on-behalf-of for the Power BI API audience), so the model's own row-level
security applies to the person, never to a platform account.

Parameters are written into the DAX text as escaped literals, because the
endpoint has no bound parameters. That is only safe for typed values:
numbers (finite), booleans, dates (``DATE(y, m, d)``) and strings that the view
restricts to an enumeration. Free-text strings are refused. ``:name``
placeholders are recognised outside DAX string literals (``"..."``), table
names (``'...'``), column references (``[...]``) and comments.

Results come from ``results[0].tables[0].rows`` and are capped at
``max_rows``. A 401 or 403 means Power BI refused the person
(:class:`PowerBiDeniedError`); other failures are reported as unavailable.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping
from typing import Any

from papaia_studio_gateway.controlplane import ViewConfig

__all__ = [
    "DEFAULT_BASE_URL",
    "PowerBiDeniedError",
    "PowerBiError",
    "dax_literal",
    "endpoint",
    "render_dax",
    "rows_of",
]

DEFAULT_BASE_URL = "https://api.powerbi.com"


class PowerBiError(RuntimeError):
    """The query could not be built, or Power BI failed."""


class PowerBiDeniedError(PowerBiError):
    """Power BI refused the person's token (HTTP 401/403)."""


def dax_literal(name: str, value: Any, *, enumerated: bool) -> str:
    """The DAX literal of one typed parameter value."""
    if isinstance(value, bool):
        return "TRUE()" if value else "FALSE()"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise PowerBiError(f"parameter {name} is not a finite number")
        return repr(value)
    if isinstance(value, dt.datetime):
        raise PowerBiError(f"parameter {name}: date-time values are not supported")
    if isinstance(value, dt.date):
        return f"DATE({value.year}, {value.month}, {value.day})"
    if isinstance(value, str):
        if not enumerated:
            # A free-text value would be the one way to inject DAX syntax.
            raise PowerBiError(f"parameter {name}: strings must be enumerated in the view")
        return '"' + value.replace('"', '""') + '"'
    raise PowerBiError(f"parameter {name} has an unsupported type")


def _skip(text: str, i: int) -> int | None:
    """End index of a literal, reference or comment starting at ``i``, else ``None``."""
    ch = text[i]
    if text.startswith("//", i) or text.startswith("--", i):
        end = text.find("\n", i)
        return len(text) if end < 0 else end
    if text.startswith("/*", i):
        end = text.find("*/", i + 2)
        if end < 0:
            raise PowerBiError("unterminated comment in DAX query")
        return end + 2
    if ch in "\"'[":
        close = "]" if ch == "[" else ch
        j = i + 1
        while j < len(text):
            if text[j] == close:
                if close != "]" and j + 1 < len(text) and text[j + 1] == close:
                    j += 2
                    continue
                return j + 1
            j += 1
        raise PowerBiError("unterminated literal in DAX query")
    return None


def render_dax(view: ViewConfig, params: Mapping[str, Any]) -> str:
    """The DAX text with every ``:name`` replaced by its escaped literal."""
    text = view.query
    out: list[str] = []
    i = 0
    while i < len(text):
        end = _skip(text, i)
        if end is not None:
            out.append(text[i:end])
            i = end
            continue
        if text[i] == ":" and i + 1 < len(text) and (text[i + 1].isalpha() or text[i + 1] == "_"):
            j = i + 1
            while j < len(text) and (text[j].isalnum() or text[j] == "_"):
                j += 1
            name = text[i + 1 : j]
            spec = view.params.get(name)
            if spec is None:
                raise PowerBiError(f"DAX query names undeclared parameter {name}")
            value = params.get(name)
            if value is None:
                out.append("BLANK()")
            else:
                out.append(dax_literal(name, value, enumerated=spec.enum is not None))
            i = j
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def endpoint(base_url: str, dataset_id: str, workspace_id: str | None) -> str:
    """``executeQueries`` URL of one dataset (optionally in a workspace)."""
    base = base_url.rstrip("/") + "/v1.0/myorg"
    if workspace_id:
        base += f"/groups/{workspace_id}"
    return f"{base}/datasets/{dataset_id}/executeQueries"


def rows_of(document: Any) -> list[dict[str, Any]]:
    """Rows of the first table of the first result."""
    try:
        rows = document["results"][0]["tables"][0]["rows"]
    except (KeyError, IndexError, TypeError) as exc:
        raise PowerBiError("Power BI answer has no result table") from exc
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise PowerBiError("Power BI result rows are not objects")
    return [{str(k): v for k, v in r.items()} for r in rows]
