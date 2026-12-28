"""Dashboard figures from papaia Data with the viewing person's identity (S-16).

A block bound to a Data metric version asks through ``data.metric``. The
gateway exchanges the viewer's session token for the audience ``papaia-data``
(at most 300 seconds, RFC 8693) and calls
``POST {data_url}/api/v1/metrics/{id}/versions/{version}/query`` with exactly
the selection the release binds. Every viewer is one query with their own
subject; Data decides the rows by that person's rights (STU-17-A2/A3).

The binding keeps the words of Studio's screens (``gte``, ``between``,
``viewer_changeable``); Data's query takes exactly ``{field, op, value}`` with
``eq``, ``in``, ``ge`` and ``le``. :meth:`DataMetricRequest.body` translates,
the binding's key never changes.

Nothing of an answer is kept: no cache across calls or persons, no value in a
log line (STU-17-A4). The answer is read strictly and passed on from known
fields only; anything that does not match the binding is treated as Data being
unavailable, never shown as figures.

Refusals keep their meaning for the block (module codes, oberflaeche S-27):

``STUDIO-DATA-001`` (``unavailable``)
    Data not reachable, exchange failed, an unreadable answer: retry, no values.
``STUDIO-DATA-002`` (``conflict``)
    The bound version was withdrawn (409 ``DATA-VERSION-WITHDRAWN``).
``STUDIO-DATA-003`` (``downstream_denied``)
    Data gives this person no values (403/404).
``STUDIO-DATA-004`` (``forbidden_or_not_found``)
    Export of figures above Data's export limit (``export.create``).
``STUDIO-DATA-005`` (``invalid_params``)
    Data does not take this selection (422): asking again changes nothing.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Final, Literal
from urllib.parse import quote

import httpx
from papaia_kit.correlation import correlation_headers
from pydantic import BaseModel, ConfigDict, Field

from papaia_studio_core.classes import DataClass
from papaia_studio_core.observability import REQUEST_ID_HEADER, current_request_id
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.correlation import current_correlation_id
from papaia_studio_gateway.errors import ErrorCode, RpcError

__all__ = [
    "EXPORT_REFUSED",
    "REFUSED",
    "SELECTION",
    "UNAVAILABLE",
    "WITHDRAWN",
    "DataMetricRequest",
    "DataMetrics",
    "export_refused",
    "read_answer",
    "refusal_for_status",
    "unavailable",
]

_LOG = logging.getLogger("papaia_studio.gateway.data")

UNAVAILABLE: Final = "STUDIO-DATA-001"
WITHDRAWN: Final = "STUDIO-DATA-002"
REFUSED: Final = "STUDIO-DATA-003"
EXPORT_REFUSED: Final = "STUDIO-DATA-004"
SELECTION: Final = "STUDIO-DATA-005"
#: Data's words for the comparisons of a binding (Data's own handover uses the same pairs).
_OPERATORS: Final = {"eq": "eq", "in": "in", "gte": "ge", "lte": "le"}
_BETWEEN_VALUES: Final = 2
#: Rows a dashboard block works with at most (the block runtime's limit).
ROW_LIMIT: Final = 2000
_TIMEOUT: Final = 10.0
_RETRY_AFTER: Final = 30
_STATUS: Final = frozenset({"geprueft", "ungeprueft", "veraltet"})
_NOTICES: Final = frozenset({"ungeprueft", "veraltet", "neue_version"})
_ROLES: Final = frozenset({"dimension", "measure"})
_MAX_TEXT: Final = 200
_MAX_COLUMNS: Final = 17
_MAX_URL: Final = 2048

_Text = Annotated[str, Field(min_length=1, max_length=_MAX_TEXT)]
_Scalar = Annotated[str, Field(max_length=_MAX_TEXT)] | int | float | bool


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _MetricRef(_Strict):
    id: _Text
    version: Annotated[int, Field(ge=1)]


class _Filter(_Strict):
    field: _Text
    op: Literal["eq", "in", "between", "gte", "lte"]
    value: _Scalar | Annotated[list[_Scalar], Field(max_length=100)] | None = None
    viewer_changeable: bool

    def query(self) -> list[dict[str, Any]]:
        """This filter in Data's words; ``between`` is two of them."""
        if self.op == "between":
            if not isinstance(self.value, list) or len(self.value) != _BETWEEN_VALUES:
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "between needs two values")
            low, high = self.value
            return [
                {"field": self.field, "op": "ge", "value": low},
                {"field": self.field, "op": "le", "value": high},
            ]
        return [{"field": self.field, "op": _OPERATORS[self.op], "value": self.value}]


class DataMetricRequest(_Strict):
    """Parameters of ``data.metric``: the selection of one bound block source."""

    metric: _MetricRef
    dimensions: Annotated[list[_Text], Field(max_length=16)] = Field(default_factory=list)
    filters: Annotated[list[_Filter], Field(max_length=32)] = Field(default_factory=list)

    def key(self) -> str:
        """Canonical form, comparable with :meth:`DataMetricBinding.key`."""
        document = {
            "metric": self.metric.model_dump(),
            "dimensions": list(self.dimensions),
            "filters": [f.model_dump(exclude_unset=True) for f in self.filters],
        }
        return json.dumps(document, sort_keys=True, separators=(",", ":"))

    def body(self) -> dict[str, Any]:
        """The query body Data reads (``dimensions``, ``filters``, ``limit``).

        Raises ``invalid_params`` for a range without exactly two values.
        """
        return {
            "dimensions": list(self.dimensions),
            "filters": [part for f in self.filters for part in f.query()],
            "limit": ROW_LIMIT,
        }


@dataclass(slots=True)
class DataMetrics:
    """Where Data's query API is and how to reach it as the viewer."""

    #: Base URL of Data's API (internal address).
    data_url: str
    #: Token exchange of the viewer's session token for ``papaia-data``.
    exchange: TokenExchangeConfig
    #: Highest class Data admits for export (``DATA_EXPORT_CLASS_MAX`` of Data).
    export_class_max: DataClass = DataClass.INTERNAL

    def query_url(self, request: DataMetricRequest) -> str:
        """The query address of exactly the bound metric version."""
        return (
            f"{self.data_url.rstrip('/')}/api/v1/metrics/"
            f"{quote(request.metric.id, safe='')}/versions/{request.metric.version}/query"
        )

    def exportable(self, data_class: DataClass) -> bool:
        """Whether figures of ``data_class`` may leave as a file (same rule as Data's)."""
        return data_class <= self.export_class_max

    @staticmethod
    def headers(bearer: str) -> dict[str, str]:
        """Headers of one query: the viewer's exchanged token and the correlation id."""
        return {
            "Authorization": f"Bearer {bearer}",
            "Accept": "application/json",
            REQUEST_ID_HEADER: current_request_id(),
            **correlation_headers(current_correlation_id()),
        }


def _error(code: ErrorCode, reason: str, module_code: str, *, retry: bool = False) -> RpcError:
    return RpcError(
        code,
        f"gateway.{reason}",
        _RETRY_AFTER if retry else None,
        reason,
        None,
        (reason,),
        module_code=module_code,
    )


def unavailable() -> RpcError:
    """Data cannot answer now: retry, no values (``STUDIO-DATA-001``)."""
    return _error(ErrorCode.UNAVAILABLE, "data_unavailable", UNAVAILABLE, retry=True)


def export_refused() -> RpcError:
    """Figures above Data's export limit stay in the app (``STUDIO-DATA-004``)."""
    return _error(ErrorCode.FORBIDDEN_OR_NOT_FOUND, "data_export_refused", EXPORT_REFUSED)


def refusal_for_status(status: int) -> RpcError:
    """The block's state for a status of Data other than 200."""
    if status in {403, 404}:
        # Data decided for this person; the gateway allowed the call (M2).
        return _error(ErrorCode.DOWNSTREAM_DENIED, "data_refused", REFUSED)
    if status == 409:  # noqa: PLR2004 - Data's answer for a withdrawn version
        return _error(ErrorCode.CONFLICT, "data_withdrawn", WITHDRAWN)
    if status == 422:  # noqa: PLR2004
        # The selection does not fit the metric (or has more groups than the limit).
        return _error(ErrorCode.INVALID_PARAMS, "data_selection", SELECTION)
    return unavailable()


def _int(value: Any, minimum: int = 1) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _text(value: Any, limit: int = _MAX_TEXT) -> bool:
    return isinstance(value, str) and 0 < len(value) <= limit


def _cell(value: Any) -> bool:
    if isinstance(value, str):
        return len(value) <= _MAX_TEXT * 5
    return value is None or isinstance(value, int | float | bool)


def _moment(value: Any) -> bool:
    if not isinstance(value, str) or len(value) > 40:  # noqa: PLR2004
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _columns(value: Any) -> list[dict[str, Any]] | None:
    if not isinstance(value, list) or not 1 <= len(value) <= _MAX_COLUMNS:
        return None
    columns: list[dict[str, Any]] = []
    for item in value:
        if (
            not isinstance(item, dict)
            or not _text(item.get("name"))
            or item.get("role") not in _ROLES
        ):
            return None
        column = {"name": item["name"], "role": item["role"]}
        for optional in ("unit", "aggregate"):
            if optional in item:
                if not _text(item[optional]):
                    return None
                column[optional] = item[optional]
        columns.append(column)
    return columns


def _rows(value: Any, width: int) -> list[list[Any]] | None:
    if not isinstance(value, list) or len(value) > ROW_LIMIT:
        return None
    for row in value:
        if not isinstance(row, list) or len(row) != width or not all(_cell(c) for c in row):
            return None
    return [list(row) for row in value]


def _evidence(value: Any) -> str | None:
    if isinstance(value, str) and value.startswith("https://") and len(value) <= _MAX_URL:
        return value
    return None


def read_answer(  # noqa: PLR0911 - one refusal per field
    document: Any, request: DataMetricRequest, *, owner: bool, exportable: Any
) -> tuple[dict[str, Any], DataClass] | None:
    """The answer passed to the block, or ``None`` when it does not match the binding.

    ``owner`` decides whether a newer version is offered (only the app's owners
    may move the binding, STU-18-A3); ``exportable`` maps a class to whether its
    figures may be exported.
    """
    if not isinstance(document, dict):
        return None
    metric, dataset = document.get("metric"), document.get("dataset")
    if (
        not isinstance(metric, dict)
        or metric.get("id") != request.metric.id
        or metric.get("version") != request.metric.version
        or not _text(metric.get("title"))
        or metric.get("status") not in _STATUS
    ):
        return None
    if (
        not isinstance(dataset, dict)
        or not _text(dataset.get("id"))
        or not _int(dataset.get("version"))
    ):
        return None
    raw_class = document.get("data_class")
    try:
        data_class = DataClass(raw_class) if isinstance(raw_class, str) else None
    except ValueError:
        data_class = None
    if data_class is None:
        return None
    columns = _columns(document.get("columns"))
    rows = None if columns is None else _rows(document.get("rows"), len(columns))
    latest = document.get("latest_version")
    notices = document.get("notices")
    if (
        rows is None
        or not _moment(document.get("as_of"))
        or not _int(latest, request.metric.version)
        or not isinstance(notices, list)
        or not set(notices) <= _NOTICES
    ):
        return None
    assert columns is not None  # noqa: S101 - rows exist only with columns
    if not owner:
        latest = request.metric.version
        notices = [n for n in notices if n != "neue_version"]
    return (
        {
            "metric": {
                "id": metric["id"],
                "version": metric["version"],
                "title": metric["title"],
                "status": metric["status"],
            },
            "dataset": {"id": dataset["id"], "version": dataset["version"]},
            "data_class": data_class.value,
            "as_of": document["as_of"],
            "columns": columns,
            "rows": rows,
            "evidence_url": _evidence(document.get("evidence_url")),
            "latest_version": latest,
            "notices": list(dict.fromkeys(notices)),
            "export": bool(exportable(data_class)),
        },
        data_class,
    )


def answer_of(response: httpx.Response) -> Any:
    """The JSON body of Data's answer, or ``None``."""
    try:
        return response.json()
    except ValueError:
        _LOG.info("data answered without JSON")
        return None
