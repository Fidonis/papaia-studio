"""App table storage (spec section 9, ``studio.store``).

Each app gets its own PostgreSQL schema ``app_<id>``; the tables declared in
the manifest (``spec.store.tables``) live there. Apps never write SQL: filters
are the closed operator set of the bridge protocol (PROTOCOL.md section 4.2),
compiled into parameterised SQL with quoted identifiers, and every identifier
is checked against the manifest first.

**Forward-only migrations.** When a release is first used, its tables are
created and new columns added. Columns are never dropped or retyped: a
column removed from the manifest stays in the database but is no longer
readable or writable through the gateway (data is not lost by a careless
release). Changing the type of an existing column is refused with
``conflict``; the owner has to add a new column instead.

**System columns.** ``id`` (UUID primary key, returned to the app),
``_tenant`` (spec principle 10), ``_created_at``, ``_updated_at``,
``_created_by`` (the creator's pseudonym, so retention and erasure tooling can
find rows without storing identities) and ``_owner_sub`` (the creator's
``sub``, for ``rows: own`` grants; never returned to the app) and ``_flow`` (the
hand-over of the row to a papaia Flow process, :mod:`.submissions`; written by
the gateway only). Manifest columns cannot start with an underscore (manifest
grammar) and may not be named ``id``.

**Class tracking.** ``gateway.app_tables`` records the declared class and the
highest class *observed* in the request context of writes;
``effective_class = max(declared, observed)`` feeds LLM routing and export
rules for data read back from the table.

**Subject requests.** The control plane's database role (``erasure_role``)
is granted ``USAGE`` on each app schema and ``SELECT, DELETE`` on its tables
(including tables created later, via default privileges), so GDPR export,
erasure and journal re-application work although the gateway owns the
schemas. It gets no ``INSERT`` or ``UPDATE``.

**Row labels (ADR-0020).** Every row carries ``_label`` (data class) and
``_readers`` (reader clauses, JSON list of group lists) from the writing
frame's information-flow label. Reads, updates, deletes and exports only see
rows whose label the caller satisfies (:class:`RowAccess`): clearance at least
the row's class and at least one group of every clause. Updates raise a row's
label to include the writer's frame label. Tables created before labels
existed get the columns on first use; their old rows are labelled with the
table's effective class and no clauses, which is what every reader could see
before.

**Probe labels (ADR-0030).** The *answer* to a filtered operation depends on
every row the filter was evaluated against, not only on the rows that came
back: an empty result, a row count, a page token or an export size all say
something about rows that did not match. Every read, update, delete and export
therefore reports the join of the labels of *all rows the caller may see* in
the table (``LabelledRows.label``, ``WriteResult.label``), computed in the same
``REPEATABLE READ`` snapshot as the operation itself, and the gateway raises
the frame to it. Rows the caller cannot see do not take part in any predicate,
so they contribute nothing.

**Rows of one person (spec S-10).** Every row carries ``_owner_sub``, the
``sub`` of the person who inserted it. When a table grant reaches only own
rows (``rows: own``), :class:`RowAccess` adds ``_owner_sub = <sub>`` to every
statement, after the app's own filter, so no filter can widen it. As a second
line, each table has a PostgreSQL row-level policy on ``_owner_sub`` that
applies while the transaction sets ``papaia.owner_sub`` (the gateway does for
own-rows access; without the setting, for example for erasure and retention,
the policy lets every row through). Rows from before the column existed keep
``_owner_sub = NULL`` and are only reachable through ``rows: all``.

**Rows assigned to a person (ADR-0104).** In a table with ``assignment``,
``_assignee_sub`` names the person a row is given to and ``_trail`` who
assigned, changed and confirmed it. Only :meth:`AppStore.assign` writes the
first. With ``rows: involved`` the condition and a second policy also let
through the rows assigned to the person.

**Figures (ADR-0096).** :meth:`AppStore.aggregate` counts, adds up and groups
over every row the caller may see. It is the closed counterpart of a query
language: columns come from the manifest, periods from a fixed list, values are
parameters. Rows, rights, labels and snapshot are those of :meth:`AppStore.query`,
because a figure tells as much about the rows behind it as the rows do.

**Order of entry.** ``newest_first`` sorts by ``_created_at`` without returning
it: an app learns which entry came later, never when a colleague made it.

**Retention.** :meth:`AppStore.enforce_retention` deletes rows older than the
manifest's ``retention_days``; the gateway runs it periodically.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import dataclasses
import datetime as dt
import functools
import hashlib
import json
import math
import re
import time
import uuid
import zoneinfo
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal

from psycopg import errors as pg_errors
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import ColumnType, Manifest, StoreColumn, StoreTable
from papaia_studio_gateway.ifc import Label, classes_up_to
from papaia_studio_gateway.submissions import FlowMark
from papaia_studio_gateway.views import json_value

__all__ = [
    "AppStore",
    "FigureQuery",
    "Grouping",
    "LabelledFigures",
    "LabelledRows",
    "RowAccess",
    "RowClaim",
    "StoreBusyError",
    "StoreConflictError",
    "StoreFullError",
    "StoreLimitError",
    "StoreParamError",
    "StoreWriteDownError",
    "WriteResult",
    "compile_order",
    "compile_where",
    "decode_page_token",
    "encode_page_token",
    "same_values",
    "schema_name",
]

MAX_WHERE_COLUMNS = 32
MAX_IN_ITEMS = 1_000
MAX_ORDER_BY = 8
MAX_TEXT_LENGTH = 100_000
MAX_OFFSET = 1_000_000
MAX_FIGURE_QUERIES = 8
MAX_GROUPINGS = 2
MAX_GROUPS = 1_000
#: All statements of one :meth:`AppStore.aggregate` call together (seconds).
FIGURES_TIMEOUT = 10.0
#: Calculations at a time, in this process and for one person. Each holds a
#: connection of the pool that sessions and sign-in use as well; the others wait
#: without one, at most :data:`FIGURES_TIMEOUT` seconds.
FIGURE_SLOTS = 3
FIGURE_SLOTS_PER_PERSON = 2
#: Calls of one person that run or wait; as many as an app may have open at a time.
FIGURE_CALLS_PER_PERSON = 32
RESERVED_COLUMNS = frozenset({"id"})
_INT64 = 2**63

PG_TYPES: dict[ColumnType, str] = {
    ColumnType.TEXT: "text",
    ColumnType.INTEGER: "bigint",
    ColumnType.DECIMAL: "numeric",
    ColumnType.BOOLEAN: "boolean",
    ColumnType.DATE: "date",
    ColumnType.DATETIME: "timestamp with time zone",
    ColumnType.PRINCIPAL: "text",
    ColumnType.JSON: "jsonb",
    #: Attachment ids (S6). The gateway checks before every insert or update
    #: that each id names an attachment of the same app.
    ColumnType.ATTACHMENT: "uuid",
}


class StoreParamError(ValueError):
    """The app's store request is malformed (``invalid_params``)."""


class StoreConflictError(RuntimeError):
    """The manifest cannot be applied to the existing tables (``conflict``)."""


class StoreBusyError(RuntimeError):
    """A calculation took longer than its time limit (``unavailable``)."""


class StoreLimitError(RuntimeError):
    """The row was assigned as often as a row can be (:data:`MAX_ASSIGNMENT_STEPS`)."""


class StoreFullError(RuntimeError):
    """New rows of an app whose storage budget is full (ADR-0118)."""


class StoreWriteDownError(RuntimeError):
    """An update or delete would change rows that readers below the frame label can see.

    Changing or removing a row is a signal to everyone who can see the row:
    a frame that holds HR data must not be able to make a public row appear
    different, or disappear, depending on that data ("no write-down"). The
    caller raises the frame to :attr:`label` before reporting the refusal,
    because the refusal itself depends on the rows the predicate matched.
    """

    def __init__(self, label: Label) -> None:
        super().__init__("rows below the frame label")
        self.label = label


class WriteResult:
    """Outcome of an update or delete: the row count plus the label it depends on."""

    __slots__ = ("attachments", "count", "due", "label")

    def __init__(
        self,
        count: int,
        label: Label,
        due: Mapping[str, tuple[str, ...]] | None = None,
        attachments: tuple[str, ...] = (),
    ) -> None:
        self.count = count
        self.label = label
        #: ``{row id: confirmation columns}`` whose hand-over this update marked (ADR-0113).
        self.due: Mapping[str, tuple[str, ...]] = due or {}
        #: Attachment ids the deleted rows held (ADR-0117: a file goes with its entry).
        self.attachments = attachments


_APP_ID_PATTERN = re.compile(r"^[a-z0-9-]{1,58}$")
_ROLE_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def schema_name(app_id: str) -> str:
    """Schema of an app: ``app_`` plus the id with ``-`` written as ``_``.

    The mapping must be injective, otherwise two apps would share one schema
    and see each other's rows. App ids are therefore restricted to lower-case
    letters, digits and ``-`` (UUIDs and slugs qualify); since ``_`` cannot
    occur in an id, replacing ``-`` by ``_`` cannot merge two ids.
    """
    if not _APP_ID_PATTERN.fullmatch(app_id):
        raise ValueError("app id cannot be mapped to a schema name")
    return "app_" + app_id.replace("-", "_")


# ---------------------------------------------------------------------------
# Value coercion
# ---------------------------------------------------------------------------

_MISMATCH = object()


def _coerce(column: StoreColumn, value: Any) -> Any:  # noqa: PLR0911, PLR0912 - one branch per type
    """Python value for ``column`` or ``_MISMATCH``; ``None`` stays ``None``."""
    if value is None:
        return None
    kind = column.type
    if kind in {ColumnType.TEXT, ColumnType.PRINCIPAL}:
        limit = MAX_TEXT_LENGTH if kind is ColumnType.TEXT else 255
        if isinstance(value, str) and len(value) <= limit and "\x00" not in value:
            return value
        return _MISMATCH
    if kind is ColumnType.INTEGER:
        if isinstance(value, int) and not isinstance(value, bool) and -_INT64 <= value < _INT64:
            return value
        return _MISMATCH
    if kind is ColumnType.DECIMAL:
        if isinstance(value, bool):
            return _MISMATCH
        if isinstance(value, int):
            return Decimal(value)
        if isinstance(value, float):
            return Decimal(repr(value)) if math.isfinite(value) else _MISMATCH
        if isinstance(value, str) and len(value) <= 100:  # noqa: PLR2004
            try:
                number = Decimal(value)
            except InvalidOperation:
                return _MISMATCH
            return number if number.is_finite() else _MISMATCH
        return _MISMATCH
    if kind is ColumnType.BOOLEAN:
        return value if isinstance(value, bool) else _MISMATCH
    if kind is ColumnType.DATE:
        if isinstance(value, str):
            try:
                return dt.date.fromisoformat(value)
            except ValueError:
                return _MISMATCH
        return _MISMATCH
    if kind is ColumnType.DATETIME:
        if isinstance(value, str):
            try:
                moment = dt.datetime.fromisoformat(value)
            except ValueError:
                return _MISMATCH
            return moment if moment.tzinfo is not None else _MISMATCH
        return _MISMATCH
    if kind is ColumnType.ATTACHMENT:
        if isinstance(value, str):
            try:
                return uuid.UUID(value)
            except ValueError:
                return _MISMATCH
        return _MISMATCH
    # JSON: any JSON value; size is bounded by the request size limit.
    return Jsonb(value)


def _column_map(table: StoreTable) -> dict[str, StoreColumn]:
    return {c.name: c for c in table.columns}


_ID_COLUMN = StoreColumn(name="id", type=ColumnType.TEXT)


def _filter_column(table: StoreTable, name: Any) -> StoreColumn:
    if not isinstance(name, str):
        raise StoreParamError("filter keys must be column names")
    if name == "id":
        return _ID_COLUMN
    column = _column_map(table).get(name)
    if column is None:
        raise StoreParamError("unknown column")
    return column


# ---------------------------------------------------------------------------
# Filter and order compilation
# ---------------------------------------------------------------------------

_OPERATORS = frozenset({"eq", "ne", "lt", "lte", "gt", "gte", "in", "is_null", "contains"})
_COMPARISON = {"lt": "<", "lte": "<=", "gt": ">", "gte": ">="}
_LOWER = frozenset({"gt", "gte"})
_UPPER = frozenset({"lt", "lte"})
_FALSE = sql.SQL("FALSE")


def _ident(column: StoreColumn) -> sql.Composable:
    if column is _ID_COLUMN:
        return sql.SQL("id::text")
    return sql.Identifier(column.name)


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, str | int | float | bool)


def _ordered_ok(column: StoreColumn, value: Any) -> bool:
    if column.type in {ColumnType.INTEGER, ColumnType.DECIMAL}:
        return isinstance(value, int | float) and not isinstance(value, bool)
    if column.type in {ColumnType.TEXT, ColumnType.PRINCIPAL, ColumnType.DATE, ColumnType.DATETIME}:
        return isinstance(value, str)
    return False


def _condition(  # noqa: PLR0911, PLR0912 - one branch per operator
    column: StoreColumn, condition: Any, params: list[Any]
) -> sql.Composable:
    col = _ident(column)
    if not isinstance(condition, dict):
        if not _is_scalar(condition):
            raise StoreParamError("condition must be a scalar or an operator object")
        condition = {"eq": condition}
    if len(condition) == 2 and _LOWER & condition.keys() and _UPPER & condition.keys():  # noqa: PLR2004
        bounds = [_condition(column, {op: value}, params) for op, value in condition.items()]
        return sql.SQL("{} AND {}").format(*bounds)
    if len(condition) != 1:
        raise StoreParamError("an operator object needs one operator or a lower and an upper bound")
    ((op, operand),) = condition.items()
    if op not in _OPERATORS:
        raise StoreParamError("unknown filter operator")
    if op in {"eq", "ne"}:
        if not _is_scalar(operand):
            raise StoreParamError("eq/ne need a scalar")
        if operand is None:
            return sql.SQL("{} IS NULL" if op == "eq" else "{} IS NOT NULL").format(col)
        if column.type is ColumnType.JSON:
            return _FALSE
        value = _coerce(column, operand)
        if value is _MISMATCH:
            return _FALSE
        params.append(value)
        return sql.SQL("{} = %s" if op == "eq" else "{} IS DISTINCT FROM %s").format(col)
    if op in _COMPARISON:
        if not isinstance(operand, str | int | float) or isinstance(operand, bool):
            raise StoreParamError("ordered comparison needs a string or a number")
        if not _ordered_ok(column, operand):
            return _FALSE
        value = _coerce(column, operand)
        if value is _MISMATCH:
            return _FALSE
        params.append(value)
        return sql.SQL("{} " + _COMPARISON[op] + " %s").format(col)
    if op == "in":
        if not isinstance(operand, list) or len(operand) > MAX_IN_ITEMS:
            raise StoreParamError("in needs a list of at most 1000 scalars")
        if not all(_is_scalar(item) and item is not None for item in operand):
            raise StoreParamError("in needs non-null scalars")
        values = [] if column.type is ColumnType.JSON else [_coerce(column, i) for i in operand]
        values = [v for v in values if v is not _MISMATCH]
        if not values:
            return _FALSE
        params.extend(values)
        return sql.SQL("{} IN ({})").format(col, sql.SQL(", ").join([sql.SQL("%s")] * len(values)))
    if op == "is_null":
        if not isinstance(operand, bool):
            raise StoreParamError("is_null needs a boolean")
        return sql.SQL("{} IS NULL" if operand else "{} IS NOT NULL").format(col)
    # contains
    if not isinstance(operand, str) or len(operand) > MAX_TEXT_LENGTH:
        raise StoreParamError("contains needs a string")
    if column.type not in {ColumnType.TEXT, ColumnType.PRINCIPAL} and column is not _ID_COLUMN:
        return _FALSE
    escaped = operand.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    params.append(f"%{escaped}%")
    return sql.SQL("{} ILIKE %s ESCAPE '\\'").format(col)


#: Filter key for the assignment of a row (ADR-0104). An app writes ``me``,
#: ``nobody`` or ``somebody``; the gateway replaces ``me`` with
#: :class:`AssignedTo`, so a filter never names a subject.
ASSIGNED = "_assigned"


class AssignedTo(str):
    """The subject behind ``{"_assigned": "me"}``; no JSON value has this type."""

    __slots__ = ()


def _assigned_condition(table: StoreTable, condition: Any, params: list[Any]) -> sql.Composable:
    if table.assignment is None:
        raise StoreParamError("the entries of this table are not assigned")
    if isinstance(condition, AssignedTo):
        params.append(str(condition))
        return sql.SQL("_assignee_sub = %s")
    if condition == "nobody":
        return sql.SQL("_assignee_sub IS NULL")
    if condition == "somebody":
        return sql.SQL("_assignee_sub IS NOT NULL")
    raise StoreParamError("_assigned is me, nobody or somebody")


def compile_where(
    table: StoreTable, where: Any, params: list[Any], *, required: bool = False
) -> sql.Composable:
    """Compile a protocol filter into SQL; appends bound values to ``params``."""
    if where is None:
        where = {}
    if not isinstance(where, dict):
        raise StoreParamError("where must be an object")
    if required and not where:
        raise StoreParamError("this operation needs a non-empty filter")
    if len(where) > MAX_WHERE_COLUMNS:
        raise StoreParamError("too many filter columns")
    parts = [
        _assigned_condition(table, cond, params)
        if name == ASSIGNED
        else _condition(_filter_column(table, name), cond, params)
        for name, cond in where.items()
    ]
    if not parts:
        return sql.SQL("TRUE")
    return sql.SQL(" AND ").join(sql.SQL("({})").format(p) for p in parts)


def compile_order(table: StoreTable, order_by: Any) -> sql.Composable:
    """``ORDER BY`` clause; ``id`` is always the final tie breaker (stable paging)."""
    if order_by is None:
        order_by = []
    if not isinstance(order_by, list) or len(order_by) > MAX_ORDER_BY:
        raise StoreParamError("order_by must be a list of at most 8 entries")
    parts: list[sql.Composable] = []
    for entry in order_by:
        if not isinstance(entry, dict) or set(entry) - {"column", "direction"}:
            raise StoreParamError("order_by entries are {column, direction}")
        column = _filter_column(table, entry.get("column"))
        direction = entry.get("direction", "asc")
        if direction not in {"asc", "desc"}:
            raise StoreParamError("direction must be asc or desc")
        parts.append(
            sql.SQL("{} {}").format(
                _ident(column), sql.SQL("ASC" if direction == "asc" else "DESC")
            )
        )
    parts.append(sql.SQL("id ASC"))
    return sql.SQL(", ").join(parts)


def _fingerprint(table: str, where: Any, order_by: Any) -> str:
    material = json.dumps([table, where, order_by], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def encode_page_token(
    offset: int,
    table: str,
    where: Any,
    order_by: Any,
    *,
    after: str | None = None,
    before: Sequence[str] = (),
) -> str:
    """Opaque token for the next page, bound to the query it belongs to.

    ``after`` is the id of the last row of a page in the order of the ids. The
    next page then starts behind that row, so that entries added or removed in
    the meantime neither repeat nor hide another row. ``before`` names the rows
    right before it, which take its place when it is gone (``newest_first``).
    """
    data: dict[str, Any] = {"o": offset, "f": _fingerprint(table, where, order_by)}
    if after is not None:
        data["a"] = after
    if before:
        data["b"] = list(before)
    raw = json.dumps(data).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_page_token(token: str | None, table: str, where: Any, order_by: Any) -> int:
    """Offset from a page token; rejects tokens of another query."""
    return 0 if token is None else int(_page(token, table, where, order_by)["o"])


def page_after(token: str | None, table: str, where: Any, order_by: Any) -> uuid.UUID | None:
    """Id of the row the page starts behind; ``None`` when the token counts rows instead."""
    last = None if token is None else _page(token, table, where, order_by).get("a")
    return None if last is None else _row_id(last)


def page_before(token: str | None, table: str, where: Any, order_by: Any) -> list[uuid.UUID]:
    """Ids of the rows shown right before the one of :func:`page_after`."""
    ids = [] if token is None else _page(token, table, where, order_by).get("b", [])
    if not isinstance(ids, list) or len(ids) >= _ANCHORS:
        raise StoreParamError("invalid page token")
    return [_row_id(value) for value in ids]


def _row_id(value: Any) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError, TypeError) as exc:
        raise StoreParamError("invalid page token") from exc


def _page(token: str, table: str, where: Any, order_by: Any) -> dict[str, Any]:
    try:
        data = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    except (binascii.Error, ValueError) as exc:
        raise StoreParamError("invalid page token") from exc
    if (
        not isinstance(data, dict)
        or data.get("f") != _fingerprint(table, where, order_by)
        or not isinstance(data.get("o"), int)
        or not 0 <= data["o"] <= MAX_OFFSET
    ):
        raise StoreParamError("invalid page token")
    return data


#: What a page token of ``newest_first`` is bound to in place of ``order_by``.
_NEWEST_FIRST: Final = "newest_first"
#: Rows at the end of a page that a token of ``newest_first`` names.
_ANCHORS: Final = 8


# ---------------------------------------------------------------------------
# Figures (ADR-0096)
# ---------------------------------------------------------------------------

PERIODS: Final = frozenset({"day", "week", "month", "quarter", "year"})
_NUMBERS = frozenset({ColumnType.INTEGER, ColumnType.DECIMAL})
_UNGROUPED = frozenset({ColumnType.JSON, ColumnType.ATTACHMENT})
#: Integers above this lose digits in a browser; a sum beyond it travels as text.
_SAFE_INTEGER: Final = 2**53 - 1
_UTC: Final = "UTC"


@dataclass(frozen=True, slots=True)
class Grouping:
    """One grouping: a column of the manifest and, for dates, a calendar period."""

    column: str
    period: str | None = None


@dataclass(frozen=True, slots=True)
class FigureQuery:
    """One question of :meth:`AppStore.aggregate`."""

    where: Any = None
    column: str | None = None
    group_by: tuple[Grouping, ...] = ()
    limit: int = 200


@dataclass(frozen=True, slots=True)
class LabelledFigures:
    """Results in the order of the queries, plus the label they depend on."""

    results: list[dict[str, Any]]
    label: Label
    withheld: int

    @property
    def groups(self) -> int:
        """Groups given to the app; figures without a grouping count as one group."""
        return sum(len(result["groups"]) or 1 for result in self.results)


@functools.cache
def _zones() -> frozenset[str]:
    """Names of the time zones; Python reads the whole directory for each question."""
    return frozenset(zoneinfo.available_timezones())


def _known_zone(name: str) -> bool:
    return name == _UTC or name in _zones()


def _manifest_column(table: StoreTable, name: str) -> StoreColumn:
    column = _column_map(table).get(name)
    if column is None:
        raise StoreParamError("unknown column")
    return column


def _group_key(
    column: StoreColumn, period: str | None, time_zone: str, params: list[Any]
) -> sql.Composable:
    """SQL value of a group's key; a period is its first day as a timestamp without zone."""
    if column.type in _UNGROUPED:
        raise StoreParamError("this column type cannot be grouped")
    ident = sql.Identifier(column.name)
    if period is None:
        return ident
    if period not in PERIODS:
        raise StoreParamError("unknown period")
    if column.type is ColumnType.DATE:
        params.append(period)
        return sql.SQL("date_trunc(%s, {}::timestamp)").format(ident)
    if column.type is ColumnType.DATETIME:
        params.extend([period, time_zone])
        return sql.SQL("date_trunc(%s, {} AT TIME ZONE %s)").format(ident)
    raise StoreParamError("a period needs a date or datetime column")


def compile_figures(
    source: sql.Composable,
    table: StoreTable,
    query: FigureQuery,
    *,
    tenant: str,
    time_zone: str,
    access: RowAccess,
) -> tuple[sql.Composable, list[Any]]:
    """Statement and parameters of one query.

    One scan answers both the groups and the total: the inner select picks the
    keys and the number of each visible row, the middle one groups, the outer
    one adds the groups up before the limit cuts them. Keys are computed in
    the inner select because a parameter repeated in ``GROUP BY`` would count
    as another expression.
    """
    if len(query.group_by) > MAX_GROUPINGS or not 1 <= query.limit <= MAX_GROUPS:
        raise StoreParamError("too many groupings or groups")
    params: list[Any] = []
    columns = [_manifest_column(table, g.column) for g in query.group_by]
    names = [sql.Identifier(f"k{i}") for i in range(len(columns))]
    picked = [
        sql.SQL("{} AS {}").format(_group_key(column, g.period, time_zone, params), name)
        for column, g, name in zip(columns, query.group_by, names, strict=True)
    ]
    number: sql.Composable = sql.SQL("NULL::numeric")
    if query.column is not None:
        column = _manifest_column(table, query.column)
        if column.type not in _NUMBERS:
            raise StoreParamError("figures need an integer or decimal column")
        number = sql.SQL("{}::numeric").format(sql.Identifier(column.name))
    picked.append(sql.SQL("{} AS v").format(number))
    params.append(tenant)
    condition = compile_where(table, query.where, params)
    visible = access.predicate(params)

    shown: list[sql.Composable] = []
    order: list[sql.Composable] = []
    for column, g, name in zip(columns, query.group_by, names, strict=True):
        if g.period is not None:
            shown.append(sql.SQL("to_char({}, 'YYYY-MM-DD')").format(name))
        else:
            shown.append(name)
        # Byte order, so that ties do not depend on the collation of the database.
        text = column.type in {ColumnType.TEXT, ColumnType.PRINCIPAL}
        order.append(
            sql.SQL('{} COLLATE "C" ASC NULLS LAST' if text else "{} ASC NULLS LAST").format(name)
        )
    if query.group_by and query.group_by[0].period is not None:
        order[0] = sql.SQL("{} DESC NULLS LAST").format(names[0])
    else:
        order.insert(0, sql.SQL("r DESC"))
    params.append(query.limit + 1)
    statement = sql.SQL(
        "SELECT {shown}r, n, s, lo, hi, "
        "sum(r) OVER (), sum(n) OVER (), sum(s) OVER (), min(lo) OVER (), max(hi) OVER () "
        "FROM (SELECT {keys}count(*) AS r, count(v) AS n, sum(v) AS s, min(v) AS lo, max(v) AS hi "
        "FROM (SELECT {picked} FROM {source} WHERE _tenant = %s AND {condition} AND {visible}) "
        "AS ty_rows {grouped}) AS ty_groups ORDER BY {order} LIMIT %s"
    ).format(
        shown=sql.SQL("").join(sql.SQL("{}, ").format(item) for item in shown),
        keys=sql.SQL("").join(sql.SQL("{}, ").format(name) for name in names),
        picked=sql.SQL(", ").join(picked),
        source=source,
        condition=condition,
        visible=visible,
        grouped=sql.SQL("GROUP BY {}").format(sql.SQL(", ").join(names)) if names else sql.SQL(""),
        order=sql.SQL(", ").join(order),
    )
    return statement, params


def _figure(value: Decimal | None, *, integer: bool) -> str | int | None:
    """A figure as JSON: decimals as plain text, integers as numbers while they are exact."""
    if value is None:
        return None
    if integer and abs(value) <= _SAFE_INTEGER:
        return int(value)
    return format(value, "f")


def _figures(values: Sequence[Any], *, integer: bool) -> dict[str, Any]:
    rows, n, *numbers = values
    named = zip(("sum", "min", "max"), numbers, strict=True)
    return {
        "rows": int(rows or 0),
        "n": int(n or 0),
        **{name: _figure(value, integer=integer) for name, value in named},
    }


def _figure_result(table: StoreTable, query: FigureQuery, raw: Sequence[Any]) -> dict[str, Any]:
    """The answer to one query from its rows (keys, five figures, five totals)."""
    integer = (
        query.column is not None and _column_map(table)[query.column].type is ColumnType.INTEGER
    )
    keys = len(query.group_by)
    total = raw[0][keys + 5 :] if raw else (0, 0, None, None, None)
    groups = [
        {
            "keys": [json_value(key) for key in record[:keys]],
            **_figures(record[keys : keys + 5], integer=integer),
        }
        for record in (raw[: query.limit] if keys else [])
    ]
    return {
        "groups": groups,
        "truncated": len(raw) > query.limit,
        "total": _figures(total, integer=integer),
    }


def _rows_digest(table: str, rows: Sequence[Any]) -> bytes:
    """SHA-256 of a batch: an idempotency key belongs to exactly these rows."""
    material = json.dumps([table, list(rows)], sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).digest()


def _row_values(table: StoreTable, row: Any) -> dict[str, Any]:
    if not isinstance(row, dict) or not row:
        raise StoreParamError("rows must be non-empty objects")
    columns = _column_map(table)
    values: dict[str, Any] = {}
    for name, value in row.items():
        column = columns.get(name)
        if column is None:
            raise StoreParamError("unknown or read-only column")
        coerced = _coerce(column, value)
        if coerced is _MISMATCH:
            raise StoreParamError("value does not match the column type")
        values[name] = coerced
    return values


def same_values(
    table: StoreTable, typed: Mapping[str, Any], stored: Mapping[str, Any], columns: Iterable[str]
) -> bool:
    """Whether ``columns`` of a stored row still hold what somebody typed.

    Compared as values, not as text: the database writes a number or a time in its
    own way.
    """
    given = _row_values(table, dict(typed))
    return all(given.get(name) == stored.get(name) for name in columns)


# ---------------------------------------------------------------------------
# Row labels
# ---------------------------------------------------------------------------

_CLASS_ORDER = sql.SQL("ARRAY[{}]::text[]").format(
    sql.SQL(", ").join(sql.Literal(c.value) for c in DataClass.ordered())
)


class RowAccess:
    """Who reads: the classes up to their clearance, their groups and, for
    ``rows: own`` and ``rows: involved``, the person whose rows alone are reachable.

    ``created`` names which rows the person created count: all of them, or only
    those assigned to nobody (writing an entry somebody works on is not theirs
    any more). ``assigned`` adds the rows assigned to the person.
    """

    __slots__ = ("assigned", "classes", "clearance", "created", "groups", "owner_sub")

    def __init__(
        self,
        clearance: DataClass,
        groups: frozenset[str],
        owner_sub: str | None = None,
        *,
        assigned: bool = False,
        created: Literal["all", "unassigned"] = "all",
    ) -> None:
        self.clearance = clearance
        self.classes = classes_up_to(clearance)
        self.groups = sorted(groups)
        self.owner_sub = owner_sub
        self.assigned = assigned
        self.created = created

    def label_predicate(self, params: list[Any]) -> sql.Composable:
        """SQL condition "this row's label is satisfied by the reader"."""
        params.extend([self.classes, self.groups])
        return sql.SQL(
            "(_label = ANY(%s::text[]) AND NOT EXISTS ("
            "SELECT 1 FROM jsonb_array_elements(_readers) AS ty_c(clause) "
            "WHERE NOT (ty_c.clause ?| %s::text[])))"
        )

    def owner_predicate(self, params: list[Any]) -> sql.Composable:
        """SQL condition "this row is within the person's row scope"."""
        if self.owner_sub is None:
            return sql.SQL("TRUE")
        params.append(self.owner_sub)
        rule = "_owner_sub = %s"
        if self.created == "unassigned":
            rule = "(_owner_sub = %s AND _assignee_sub IS NULL)"
        if self.assigned:
            params.append(self.owner_sub)
            return sql.SQL("({} OR _assignee_sub = %s)").format(sql.SQL(rule))
        return sql.SQL(rule)

    def predicate(self, params: list[Any]) -> sql.Composable:
        """Both conditions: the row scope and the label."""
        scope = self.owner_predicate(params)
        return sql.SQL("({} AND {})").format(scope, self.label_predicate(params))

    async def bind(self, conn: Any) -> None:
        """Set the row-level policies' person for this transaction (no ``rows: all``)."""
        if self.owner_sub is not None:
            await conn.execute(
                "SELECT set_config('papaia.owner_sub', %s, true), "
                "set_config('papaia.assignee_sub', %s, true)",
                (self.owner_sub, self.owner_sub if self.assigned else ""),
            )


#: Row-level policy on ``_owner_sub``: active only while the transaction names
#: a person (``papaia.owner_sub``), see :meth:`RowAccess.bind`.
_OWNER_POLICY = "papaia_own_rows"
_OWNER_RULE = sql.SQL(
    "COALESCE(current_setting('papaia.owner_sub', true), '') = '' "
    "OR _owner_sub = current_setting('papaia.owner_sub', true)"
)

#: Second policy, joined with OR: rows assigned to the person, only while the
#: transaction names them as assignee as well (``rows: involved``).
_ASSIGNEE_POLICY = "papaia_assigned_rows"
_ASSIGNEE_RULE = sql.SQL(
    "COALESCE(current_setting('papaia.assignee_sub', true), '') <> '' "
    "AND _assignee_sub = current_setting('papaia.assignee_sub', true)"
)

#: Changes and confirmations kept per row; the first ones give way, the decision log keeps them all.
MAX_TRAIL = 200

#: Assignments per row. They never give way, so a row could grow without end; after this
#: many it is not assigned again. Taking it back always works: one more step at most.
MAX_ASSIGNMENT_STEPS = 500

#: Every statement of one store operation sees the same snapshot, so the probe
#: label covers exactly the rows the operation's predicate was evaluated on.
_SNAPSHOT = sql.SQL("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")


@contextlib.asynccontextmanager
async def _serialized() -> AsyncIterator[None]:
    """Report a concurrent change to the same rows as a conflict the app may retry."""
    try:
        yield
    except pg_errors.SerializationFailure as exc:
        raise StoreConflictError("concurrent change, retry") from exc


async def _time_left(conn: Any, deadline: float) -> None:
    """Limit the next statement of this transaction to what is left until ``deadline``."""
    left = max(1, int((deadline - time.monotonic()) * 1000))
    await conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(left),))


class _FigureSlots:
    """Limits calculations in this process and per person; whoever waits holds no connection."""

    def __init__(self) -> None:
        self._all = asyncio.Semaphore(FIGURE_SLOTS)
        self._people: dict[str, tuple[asyncio.Semaphore, int]] = {}

    @contextlib.asynccontextmanager
    async def take(self, person: str) -> AsyncIterator[None]:
        own, users = self._people.get(person, (asyncio.Semaphore(FIGURE_SLOTS_PER_PERSON), 0))
        if users >= FIGURE_CALLS_PER_PERSON:
            raise StoreBusyError("too many calculations")
        self._people[person] = (own, users + 1)
        try:
            async with contextlib.AsyncExitStack() as held:
                try:
                    async with asyncio.timeout(FIGURES_TIMEOUT):
                        # The person's place first: their other calls do not take a common one.
                        await held.enter_async_context(own)
                        await held.enter_async_context(self._all)
                except TimeoutError as exc:
                    raise StoreBusyError("too many calculations") from exc
                yield
        finally:
            own, users = self._people[person]
            if users == 1:
                del self._people[person]
            else:
                self._people[person] = (own, users - 1)


class LabelledRows:
    """Rows returned to an app plus the label the answer depends on."""

    __slots__ = ("label", "next_token", "probe_label", "rows", "truncated", "withheld")

    def __init__(
        self,
        rows: list[dict[str, Any]],
        label: Label,
        *,
        withheld: int = 0,
        next_token: str | None = None,
        truncated: bool = False,
    ) -> None:
        self.rows = rows
        self.label = label
        self.withheld = withheld
        self.next_token = next_token
        self.truncated = truncated
        self.probe_label = label


@dataclass(frozen=True, slots=True)
class TrailStep:
    """One change of an assignable row: what, who and when (ADR-0104)."""

    kind: Literal["assigned", "withdrawn", "changed", "confirmed"]
    at: dt.datetime
    by: str
    #: The person an ``assigned`` step names.
    to: str | None = None
    #: The columns a ``changed`` or ``confirmed`` step wrote.
    columns: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        value: dict[str, Any] = {"kind": self.kind, "at": self.at.isoformat(), "by": self.by}
        if self.to is not None:
            value["to"] = self.to
        if self.columns:
            value["columns"] = list(self.columns)
        return value

    @classmethod
    def from_json(cls, value: Mapping[str, Any]) -> TrailStep:
        return cls(
            kind=value["kind"],
            at=dt.datetime.fromisoformat(value["at"]),
            by=value["by"],
            to=value.get("to"),
            columns=tuple(value.get("columns", ())),
        )


@dataclass(frozen=True, slots=True)
class Assignment:
    """Whom a row is assigned to and what happened to it."""

    owner_sub: str | None
    assignee_sub: str | None
    trail: tuple[TrailStep, ...]
    #: Hand-overs of confirmations to a process, by column (ADR-0113).
    handovers: Mapping[str, FlowMark] = dataclasses.field(default_factory=dict)


#: Whether a step ``ty_t.e`` gives the entry to somebody or takes it back.
_GIVEN = sql.SQL("(ty_t.e->>'kind' IN ('assigned', 'withdrawn'))")

#: Adds a step. Only the oldest changes and confirmations give way: whoever may
#: confirm must not be able to push out who gave them the entry.
_TRAIL_ADD = sql.SQL(
    "_trail = (SELECT COALESCE(jsonb_agg(ty_s.e ORDER BY ty_s.n), '[]'::jsonb) FROM ("
    "SELECT ty_t.e, ty_t.n, {given} AS given, "
    "count(*) FILTER (WHERE NOT {given}) OVER (ORDER BY ty_t.n DESC) AS place "
    "FROM jsonb_array_elements(COALESCE(_trail, '[]'::jsonb)) WITH ORDINALITY AS ty_t(e, n)"
    ") AS ty_s WHERE ty_s.given OR ty_s.place < {most}) || %s::jsonb"
).format(given=_GIVEN, most=sql.Literal(MAX_TRAIL))


def _step_marks(due: Sequence[tuple[str, FlowMark]]) -> sql.Composable:
    """``_step_flow`` with a fresh mark for every column the update confirms.

    The values of an ``UPDATE`` see the row as it was: a column already filled,
    or a row assigned to somebody else, keeps its mark as it is.
    """
    parts = [
        sql.SQL(
            "CASE WHEN {} IS NULL AND _assignee_sub = %s "
            "THEN jsonb_build_object(%s::text, %s::jsonb) ELSE '{{}}'::jsonb END"
        ).format(sql.Identifier(column))
        for column, _ in due
    ]
    return sql.SQL("_step_flow = COALESCE(_step_flow, '{{}}'::jsonb) || {}").format(
        sql.SQL(" || ").join(parts)
    )


@dataclass(frozen=True, slots=True)
class RowClaim:
    """A row that is about to be handed over, and the mark it carries now."""

    row: Mapping[str, Any]
    label: Label
    mark: FlowMark | None


def _split_labels(names: list[str], raw: Sequence[Any]) -> tuple[list[dict[str, Any]], Label]:
    """Strip the system label columns from rows and join their labels."""
    label = Label()
    rows: list[dict[str, Any]] = []
    for record in raw:
        row = dict(zip(names, record, strict=True))
        label = label.join(
            Label.from_json({"class": row.pop("_label"), "readers": row.pop("_readers")})
        )
        rows.append({n: json_value(v) for n, v in row.items()})
    return rows, label


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


class AppStore:
    """Executes store operations for apps."""

    def __init__(self, pool: AsyncConnectionPool[Any], *, erasure_role: str | None = None) -> None:
        """``erasure_role``: database role granted read and delete on every app schema.

        GDPR subject requests (Art. 15 export, Art. 17 erasure, deletion
        journal re-application) run in the control plane under its own login
        role. The gateway owns the ``app_<id>`` schemas, so without an
        explicit grant the control plane gets ``permission denied``.
        """
        if erasure_role is not None and not _ROLE_PATTERN.fullmatch(erasure_role):
            raise ValueError("invalid erasure role name")
        self._pool = pool
        self._erasure_role = erasure_role
        self._migrated: set[tuple[str, str, str]] = set()
        self._figure_slots = _FigureSlots()
        # Read at start-up: the first look at the directory takes about a tenth of a second.
        _zones()

    async def _erasure_grantee(self, conn: Any) -> str | None:
        """The erasure role if it exists and is not the gateway's own role."""
        if self._erasure_role is None:
            return None
        result = await conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s AND rolname <> current_user",
            (self._erasure_role,),
        )
        if await result.fetchone() is None:
            return None
        return self._erasure_role

    async def _grant(self, conn: Any, schema: str, grantee: str) -> None:
        role = sql.Identifier(grantee)
        ident = sql.Identifier(schema)
        await conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(ident, role))
        await conn.execute(
            sql.SQL("GRANT SELECT, DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(ident, role)
        )
        await conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT, DELETE ON TABLES TO {}"
            ).format(ident, role)
        )

    async def grant_erasure_access(self) -> int:
        """(Re-)grant the erasure role on every known app schema; returns the count.

        Run at start-up so that schemas created before the grant existed (or
        restored from a backup) become reachable for subject requests.
        """
        async with self._pool.connection() as conn, conn.transaction():
            grantee = await self._erasure_grantee(conn)
            if grantee is None:
                return 0
            result = await conn.execute(
                """
                SELECT DISTINCT t.schema_name FROM gateway.app_tables t
                JOIN pg_namespace n ON n.nspname = t.schema_name
                """
            )
            schemas = [row[0] for row in await result.fetchall()]
            for schema in schemas:
                await self._grant(conn, schema, grantee)
        return len(schemas)

    async def ensure_release(
        self, *, tenant: str, app_id: str, release_id: str, manifest: Manifest
    ) -> None:
        """Apply the release's store declaration (idempotent, forward only)."""
        key = (tenant, app_id, release_id)
        if key in self._migrated or not manifest.spec.store.tables:
            return
        schema = schema_name(app_id)
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (schema,))
            result = await conn.execute(
                """
                SELECT 1 FROM gateway.app_releases
                WHERE tenant_id = %s AND app_id = %s AND release_id = %s
                """,
                key,
            )
            if await result.fetchone() is None:
                await conn.execute(
                    sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema))
                )
                for table in manifest.spec.store.tables:
                    await self._migrate_table(
                        conn,
                        tenant=tenant,
                        app_id=app_id,
                        schema=schema,
                        table=table,
                        manifest=manifest,
                    )
                grantee = await self._erasure_grantee(conn)
                if grantee is not None:
                    await self._grant(conn, schema, grantee)
                await conn.execute(
                    """
                    INSERT INTO gateway.app_releases (tenant_id, app_id, release_id)
                    VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
                    """,
                    key,
                )
            for table in manifest.spec.store.tables:
                await self._ensure_label_columns(
                    conn, tenant=tenant, app_id=app_id, schema=schema, table=table
                )
                await self._ensure_owner_rows(conn, schema=schema, table=table)
                await self._ensure_system_columns(conn, schema=schema, table=table)
        self._migrated.add(key)

    async def _ensure_label_columns(
        self, conn: Any, *, tenant: str, app_id: str, schema: str, table: StoreTable
    ) -> None:
        """Add ``_label``/``_readers`` to tables created before row labels existed.

        Old rows get the table's effective class (declared or observed,
        whichever is higher) and no reader clauses: exactly the visibility
        they had before, never more.
        """
        result = await conn.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table.name),
        )
        present = {row[0] for row in await result.fetchall()}
        if not present or {"_label", "_readers"} <= present:
            return
        qualified = sql.Identifier(schema, table.name)
        observed = await conn.execute(
            """
            SELECT observed_class FROM gateway.app_tables
            WHERE tenant_id = %s AND app_id = %s AND table_name = %s
            """,
            (tenant, app_id, table.name),
        )
        row = await observed.fetchone()
        effective = table.effective_class
        if row is not None:
            effective = max(effective, parse_data_class(row[0]))
        if "_label" not in present:
            await conn.execute(sql.SQL("ALTER TABLE {} ADD COLUMN _label text").format(qualified))
            await conn.execute(
                sql.SQL("UPDATE {} SET _label = %s").format(qualified), (effective.value,)
            )
            await conn.execute(
                sql.SQL("ALTER TABLE {} ALTER COLUMN _label SET NOT NULL").format(qualified)
            )
        if "_readers" not in present:
            await conn.execute(
                sql.SQL(
                    "ALTER TABLE {} ADD COLUMN _readers jsonb NOT NULL DEFAULT '[]'::jsonb"
                ).format(qualified)
            )

    async def _ensure_owner_rows(self, conn: Any, *, schema: str, table: StoreTable) -> None:
        """``_owner_sub`` and the row-level policy on it (idempotent).

        Tables created before the column existed get it empty: their rows stay
        unassigned and are only reachable through ``rows: all`` grants.
        """
        result = await conn.execute(
            """
            SELECT
                EXISTS (SELECT 1 FROM information_schema.columns
                        WHERE table_schema = %s AND table_name = %s),
                EXISTS (SELECT 1 FROM information_schema.columns
                        WHERE table_schema = %s AND table_name = %s
                          AND column_name = '_owner_sub'),
                EXISTS (SELECT 1 FROM pg_policies
                        WHERE schemaname = %s AND tablename = %s AND policyname = %s)
            """,
            (schema, table.name, schema, table.name, schema, table.name, _OWNER_POLICY),
        )
        row = await result.fetchone()
        exists, has_column, has_policy = row if row is not None else (False, False, False)
        if not exists:
            return
        qualified = sql.Identifier(schema, table.name)
        if not has_column:
            await conn.execute(
                sql.SQL("ALTER TABLE {} ADD COLUMN _owner_sub text").format(qualified)
            )
        if not has_policy:
            await conn.execute(
                sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(qualified)
            )
            await conn.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(qualified))
            await conn.execute(
                sql.SQL("CREATE POLICY {} ON {} USING ({}) WITH CHECK ({})").format(
                    sql.Identifier(_OWNER_POLICY), qualified, _OWNER_RULE, _OWNER_RULE
                )
            )

    async def _ensure_system_columns(self, conn: Any, *, schema: str, table: StoreTable) -> None:
        """Hand-over, assignment and trail for tables created before them (idempotent)."""
        result = await conn.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table.name),
        )
        present = {row[0] for row in await result.fetchall()}
        if not present:
            return
        qualified = sql.Identifier(schema, table.name)
        for name, kind in (
            ("_flow", "jsonb"),
            ("_assignee_sub", "text"),
            ("_trail", "jsonb"),
            ("_step_flow", "jsonb"),
        ):
            if name not in present:
                await conn.execute(
                    sql.SQL("ALTER TABLE {} ADD COLUMN {} {}").format(
                        qualified, sql.Identifier(name), sql.SQL(kind)
                    )
                )
        if table.assignment is None:
            return
        result = await conn.execute(
            """
            SELECT 1 FROM pg_policies
            WHERE schemaname = %s AND tablename = %s AND policyname = %s
            """,
            (schema, table.name, _ASSIGNEE_POLICY),
        )
        if await result.fetchone() is None:
            await conn.execute(
                sql.SQL("CREATE POLICY {} ON {} USING ({}) WITH CHECK ({})").format(
                    sql.Identifier(_ASSIGNEE_POLICY), qualified, _ASSIGNEE_RULE, _ASSIGNEE_RULE
                )
            )
            # The task list asks every table for one person's entries.
            await conn.execute(
                sql.SQL(
                    "CREATE INDEX ON {} (_assignee_sub) WHERE _assignee_sub IS NOT NULL"
                ).format(qualified)
            )

    async def _migrate_table(
        self,
        conn: Any,
        *,
        tenant: str,
        app_id: str,
        schema: str,
        table: StoreTable,
        manifest: Manifest,
    ) -> None:
        if RESERVED_COLUMNS & {c.name for c in table.columns}:
            raise StoreConflictError("a store column uses a reserved name")
        qualified = sql.Identifier(schema, table.name)
        result = await conn.execute(
            """
            SELECT column_name, data_type FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table.name),
        )
        existing = {name: kind for name, kind in await result.fetchall()}
        if not existing:
            definitions = [
                sql.SQL("id uuid PRIMARY KEY DEFAULT gen_random_uuid()"),
                sql.SQL("_tenant text NOT NULL"),
                sql.SQL("_created_at timestamptz NOT NULL DEFAULT now()"),
                sql.SQL("_updated_at timestamptz NOT NULL DEFAULT now()"),
                sql.SQL("_created_by text"),
                sql.SQL("_owner_sub text"),
                sql.SQL("_label text NOT NULL"),
                sql.SQL("_readers jsonb NOT NULL DEFAULT '[]'::jsonb"),
                sql.SQL("_flow jsonb"),
                sql.SQL("_assignee_sub text"),
                sql.SQL("_trail jsonb"),
                sql.SQL("_step_flow jsonb"),
            ] + [
                sql.SQL("{} {}").format(sql.Identifier(c.name), sql.SQL(PG_TYPES[c.type]))
                for c in table.columns
            ]
            await conn.execute(
                sql.SQL("CREATE TABLE {} ({})").format(qualified, sql.SQL(", ").join(definitions))
            )
            await conn.execute(
                sql.SQL("CREATE INDEX ON {} (_tenant, _created_at)").format(qualified)
            )
        else:
            for column in table.columns:
                current = existing.get(column.name)
                if current is None:
                    await conn.execute(
                        sql.SQL("ALTER TABLE {} ADD COLUMN {} {}").format(
                            qualified,
                            sql.Identifier(column.name),
                            sql.SQL(PG_TYPES[column.type]),
                        )
                    )
                elif current != PG_TYPES[column.type]:
                    raise StoreConflictError("a store column changed its type")
        declared = table.effective_class
        await conn.execute(
            """
            INSERT INTO gateway.app_tables
                (tenant_id, app_id, table_name, schema_name, declared_class, observed_class,
                 retention_days, columns, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (tenant_id, app_id, table_name) DO UPDATE SET
                declared_class = EXCLUDED.declared_class,
                retention_days = EXCLUDED.retention_days,
                columns = gateway.app_tables.columns || EXCLUDED.columns,
                updated_at = now()
            """,
            (
                tenant,
                app_id,
                table.name,
                schema,
                declared.value,
                declared.value,
                manifest.metadata.retention_days,
                Jsonb({c.name: c.type.value for c in table.columns}),
            ),
        )

    async def effective_class(self, *, tenant: str, app_id: str, table: StoreTable) -> DataClass:
        """``max(declared, observed)`` of a table."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT observed_class FROM gateway.app_tables
                WHERE tenant_id = %s AND app_id = %s AND table_name = %s
                """,
                (tenant, app_id, table.name),
            )
            row = await result.fetchone()
        observed = parse_data_class(row[0]) if row is not None else DataClass.PUBLIC
        return max(table.effective_class, observed)

    async def observe_class(
        self, *, tenant: str, app_id: str, table: str, data_class: DataClass
    ) -> None:
        """Raise the observed class of a table (writes carry the context class)."""
        async with self._pool.connection() as conn, conn.transaction():
            result = await conn.execute(
                """
                SELECT observed_class FROM gateway.app_tables
                WHERE tenant_id = %s AND app_id = %s AND table_name = %s FOR UPDATE
                """,
                (tenant, app_id, table),
            )
            row = await result.fetchone()
            if row is None or parse_data_class(row[0]) >= data_class:
                return
            await conn.execute(
                """
                UPDATE gateway.app_tables SET observed_class = %s, updated_at = now()
                WHERE tenant_id = %s AND app_id = %s AND table_name = %s
                """,
                (data_class.value, tenant, app_id, table),
            )

    def _select_list(self, table: StoreTable) -> sql.Composable:
        return sql.SQL(", ").join(
            [sql.SQL("id::text AS id")]
            + [sql.Identifier(c.name) for c in table.columns]
            + [sql.SQL("_label, _readers")]
        )

    async def _withheld(
        self,
        conn: Any,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        access: RowAccess,
    ) -> int:
        """Rows matching the filter that the reader may not see (for the decision log)."""
        params: list[Any] = [tenant]
        condition = compile_where(table, where, params)
        scope = access.owner_predicate(params)
        hidden = access.label_predicate(params)
        statement = sql.SQL(
            "SELECT count(*) FROM {} WHERE _tenant = %s AND {} AND {} AND NOT {}"
        ).format(sql.Identifier(schema_name(app_id), table.name), condition, scope, hidden)
        result = await conn.execute(statement, params)
        row = await result.fetchone()
        return int(row[0]) if row is not None else 0

    async def _labels(
        self,
        conn: Any,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        access: RowAccess,
        where: Any = None,
    ) -> list[Label]:
        """Distinct labels of the visible rows (all of them, or those matching ``where``)."""
        params: list[Any] = [tenant]
        condition = compile_where(table, where, params) if where is not None else sql.SQL("TRUE")
        visible = access.predicate(params)
        statement = sql.SQL(
            "SELECT DISTINCT _label, _readers FROM {} WHERE _tenant = %s AND {} AND {}"
        ).format(sql.Identifier(schema_name(app_id), table.name), condition, visible)
        result = await conn.execute(statement, params)
        return [
            Label.from_json({"class": cls, "readers": readers})
            for cls, readers in await result.fetchall()
        ]

    async def _probe_label(
        self, conn: Any, *, tenant: str, app_id: str, table: StoreTable, access: RowAccess
    ) -> Label:
        """Join of every visible row's label: what any filtered answer may depend on."""
        label = Label()
        for item in await self._labels(
            conn, tenant=tenant, app_id=app_id, table=table, access=access
        ):
            label = label.join(item)
        return label

    async def _behind(  # noqa: PLR0913 - the parts of one position
        self,
        conn: Any,
        *,
        tenant: str,
        source: sql.Composable,
        access: RowAccess,
        shown: Sequence[uuid.UUID],
        params: list[Any],
    ) -> sql.Composable | None:
        """Condition "entered before the last of ``shown`` that is left"; ``None`` if none is.

        ``shown`` are the rows at the end of the page before, without a gap. Those
        behind the one that is left are gone, so nothing repeats and nothing is
        left out.

        The position is read from the database and not from the token, because a
        token is readable for the app. A row the caller may not see counts as gone.
        """
        lookup: list[Any] = [tenant, list(shown)]
        visible = access.predicate(lookup)
        result = await conn.execute(
            sql.SQL(
                "SELECT _created_at, id FROM {} WHERE _tenant = %s AND id = ANY(%s) AND {} "
                "ORDER BY _created_at, id LIMIT 1"
            ).format(source, visible),
            lookup,
        )
        row = await result.fetchone()
        if row is None:
            return None
        params.extend([row[0], row[1]])
        return sql.SQL("(_created_at, {}.id) < (%s, %s)").format(source)

    async def query(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        order_by: Any,
        limit: int,
        page_token: str | None,
        access: RowAccess,
    ) -> LabelledRows:
        """One page of the rows the reader may see, the probe label and the next token.

        The label is the join of *every* visible row of the table, not only of
        the returned ones: an empty page or a missing page token answers a
        question about the rows that did not match.
        """
        return await self._page_of(
            tenant=tenant,
            app_id=app_id,
            table=table,
            where=where,
            order_by=order_by,
            limit=limit,
            page_token=page_token,
            access=access,
            newest_first=False,
        )

    async def newest(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        limit: int,
        page_token: str | None,
        access: RowAccess,
    ) -> LabelledRows:
        """As :meth:`query`, starting with the row entered last (``newest_first``).

        The next page starts behind the last row of this one that still exists.
        When the last :data:`_ANCHORS` rows are all gone, paging starts again at
        the newest row: rows may then come twice, but none is left out. How many
        of the rows shown are left is not known, so counting could skip some.
        """
        return await self._page_of(
            tenant=tenant,
            app_id=app_id,
            table=table,
            where=where,
            order_by=None,
            limit=limit,
            page_token=page_token,
            access=access,
            newest_first=True,
        )

    async def _page_of(  # noqa: PLR0913 - one argument per part of the request
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        order_by: Any,
        limit: int,
        page_token: str | None,
        access: RowAccess,
        newest_first: bool,
    ) -> LabelledRows:
        """One page in either order, with label and count of withheld rows from one snapshot."""
        bound_to = _NEWEST_FIRST if newest_first else order_by
        offset = decode_page_token(page_token, table.name, where, bound_to)
        after = page_after(page_token, table.name, where, bound_to)
        before = page_before(page_token, table.name, where, bound_to)
        source = sql.Identifier(schema_name(app_id), table.name)
        params: list[Any] = [tenant]
        condition = compile_where(table, where, params)
        visible = access.predicate(params)
        # By the column itself: the bare name ``id`` would mean the text of the select list.
        order: sql.Composable = sql.SQL("{} ASC").format(
            sql.Identifier(schema_name(app_id), table.name, "id")
        )
        if newest_first:
            order = sql.SQL("_created_at DESC, {}.id DESC").format(source)
        elif order_by:
            order = compile_order(table, order_by)
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(_SNAPSHOT)
            await access.bind(conn)
            behind: sql.Composable | None = sql.SQL("TRUE")
            if after is not None and newest_first:
                behind = await self._behind(
                    conn,
                    tenant=tenant,
                    source=source,
                    access=access,
                    shown=[*before, after],
                    params=params,
                )
                if behind is None:
                    behind, after, offset = sql.SQL("TRUE"), None, 0
            elif after is not None:
                behind = sql.SQL("id > %s")
                params.append(after)
            params.extend([limit + 1, 0 if after is not None else offset])
            statement = sql.SQL(
                "SELECT {} FROM {} WHERE _tenant = %s AND {} AND {} AND {} "
                "ORDER BY {} LIMIT %s OFFSET %s"
            ).format(self._select_list(table), source, condition, visible, behind, order)
            result = await conn.execute(statement, params)
            names = [d.name for d in result.description or []]
            raw = await result.fetchall()
            withheld = await self._withheld(
                conn, tenant=tenant, app_id=app_id, table=table, where=where, access=access
            )
            probe = await self._probe_label(
                conn, tenant=tenant, app_id=app_id, table=table, access=access
            )
        rows, label = _split_labels(names, raw[:limit])
        next_token = (
            encode_page_token(
                offset + limit,
                table.name,
                where,
                bound_to,
                after=None if order_by else str(rows[-1]["id"]),
                before=[str(row["id"]) for row in rows[-_ANCHORS:-1]] if newest_first else (),
            )
            if len(raw) > limit and offset + limit <= MAX_OFFSET
            else None
        )
        return LabelledRows(rows, label.join(probe), withheld=withheld, next_token=next_token)

    async def aggregate(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        queries: Sequence[FigureQuery],
        time_zone: str,
        access: RowAccess,
        person: str,
    ) -> LabelledFigures:
        """Counts, sums, extremes and groups over every row the reader may see.

        All queries read one snapshot, so that a total fits its groups. The label
        is the one :meth:`query` reports: the join of every visible row's label,
        also when nothing matches. Together the statements have
        :data:`FIGURES_TIMEOUT` seconds; one that is cut off raises
        :class:`StoreBusyError`, and so does one that waits as long for its turn
        (:data:`FIGURE_SLOTS`, for ``person`` :data:`FIGURE_SLOTS_PER_PERSON`).
        """
        if not 1 <= len(queries) <= MAX_FIGURE_QUERIES:
            raise StoreParamError("1 to 8 queries")
        if not _known_zone(time_zone):
            raise StoreParamError("unknown time zone")
        source = sql.Identifier(schema_name(app_id), table.name)
        statements = [
            compile_figures(source, table, query, tenant=tenant, time_zone=time_zone, access=access)
            for query in queries
        ]
        filters = {json.dumps(q.where, sort_keys=True): q.where for q in queries}
        results: list[dict[str, Any]] = []
        withheld = 0
        try:
            async with (
                self._figure_slots.take(person),
                self._pool.connection() as conn,
                conn.transaction(),
            ):
                deadline = time.monotonic() + FIGURES_TIMEOUT
                await conn.execute(_SNAPSHOT)
                await access.bind(conn)
                for query, (statement, params) in zip(queries, statements, strict=True):
                    await _time_left(conn, deadline)
                    result = await conn.execute(statement, params)
                    results.append(_figure_result(table, query, await result.fetchall()))
                for where in filters.values():
                    # The queries may hide the same rows, so the largest number is
                    # recorded instead of a sum that counts them several times.
                    await _time_left(conn, deadline)
                    hidden = await self._withheld(
                        conn, tenant=tenant, app_id=app_id, table=table, where=where, access=access
                    )
                    withheld = max(withheld, hidden)
                await _time_left(conn, deadline)
                label = await self._probe_label(
                    conn, tenant=tenant, app_id=app_id, table=table, access=access
                )
        except pg_errors.QueryCanceled as exc:
            raise StoreBusyError("figures took too long") from exc
        except pg_errors.InvalidParameterValue as exc:
            # A zone this server's Python knows and its PostgreSQL does not.
            raise StoreParamError("unknown time zone") from exc
        return LabelledFigures(results, label, withheld)

    async def select_all(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        max_rows: int,
        access: RowAccess,
    ) -> LabelledRows:
        """Rows for an export (``max_rows`` cap, truncation flag), visible rows only.

        ``label`` is the join of the exported rows (the file's content);
        ``probe_label`` additionally covers every visible row, because the
        file's size and row count depend on rows the filter excluded.
        """
        params: list[Any] = [tenant]
        condition = compile_where(table, where, params)
        visible = access.predicate(params)
        params.append(max_rows + 1)
        statement = sql.SQL(
            "SELECT {} FROM {} WHERE _tenant = %s AND {} AND {} ORDER BY _created_at, id LIMIT %s"
        ).format(
            self._select_list(table),
            sql.Identifier(schema_name(app_id), table.name),
            condition,
            visible,
        )
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(_SNAPSHOT)
            await access.bind(conn)
            result = await conn.execute(statement, params)
            names = [d.name for d in result.description or []]
            raw = await result.fetchall()
            withheld = await self._withheld(
                conn, tenant=tenant, app_id=app_id, table=table, where=where, access=access
            )
            probe = await self._probe_label(
                conn, tenant=tenant, app_id=app_id, table=table, access=access
            )
        rows, label = _split_labels(names, raw[:max_rows])
        selected = LabelledRows(rows, label, withheld=withheld, truncated=len(raw) > max_rows)
        selected.probe_label = label.join(probe)
        return selected

    async def insert(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        rows: Sequence[Any],
        created_by: str,
        label: Label,
        owner_sub: str,
    ) -> list[str]:
        """Insert rows labelled with the writer's frame label; returns ids in input order."""
        prepared = [_row_values(table, row) for row in rows]
        async with self._pool.connection() as conn, conn.transaction():
            return await self._insert_rows(
                conn,
                tenant=tenant,
                app_id=app_id,
                table=table,
                prepared=prepared,
                created_by=created_by,
                label=label,
                owner_sub=owner_sub,
            )

    async def _own_receipt(  # noqa: PLR0913 - the parts of one receipt
        self,
        conn: Any,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        key: uuid.UUID,
        digest: bytes,
        owner_sub: str,
    ) -> bool:
        """Whether a receipt under the bare key, as written before keys counted per
        person, is about this person's entry: it may still wait on their device.

        An entry deleted since names nobody any more. Then the same key for exactly
        the same content is the same entry sent once more, and it stays deleted.
        """
        result = await conn.execute(
            sql.SQL(
                "SELECT 1 FROM gateway.offline_receipts r LEFT JOIN {} t ON r.ids ? t.id::text "
                "WHERE r.tenant_id = %s AND r.app_id = %s AND r.entry_id = %s "
                "AND (t._owner_sub = %s OR (t.id IS NULL AND r.rows_digest = %s)) LIMIT 1"
            ).format(sql.Identifier(schema_name(app_id), table.name)),
            (tenant, app_id, key, owner_sub, digest),
        )
        return await result.fetchone() is not None

    async def insert_once(  # noqa: PLR0913 - one argument per insert fact
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        rows: Sequence[Any],
        created_by: str,
        label: Label,
        owner_sub: str,
        key: uuid.UUID,
        now: dt.datetime,
        only_existing: bool = False,
    ) -> tuple[list[str], bool]:
        """Insert at most once per ``(tenant, app, person, key)``; ``(ids, duplicate)``.

        The shell sends the same key for the first (online) attempt and for a
        replay from its offline queue (C2). The receipt in
        ``gateway.offline_receipts`` is written in the same transaction as the
        rows, so a crash between the two leaves neither, and a concurrent
        second request with the same key waits on the receipt's primary key
        and then answers with the first request's ids instead of inserting.
        A key reused for different rows is refused (``StoreParamError``). The
        key counts for one person: whoever learns it finds nobody else's entry.
        With ``only_existing`` (the app's storage budget is full, ADR-0118) a
        resend still gets its ids, and new rows raise :class:`StoreFullError`
        without leaving a receipt.
        """
        prepared = [_row_values(table, row) for row in rows]
        digest = _rows_digest(table.name, rows)
        async with self._pool.connection() as conn, conn.transaction():
            if not await self._own_receipt(
                conn,
                tenant=tenant,
                app_id=app_id,
                table=table,
                key=key,
                digest=digest,
                owner_sub=owner_sub,
            ):
                key = uuid.uuid5(key, owner_sub)
            claimed = await conn.execute(
                """
                INSERT INTO gateway.offline_receipts
                    (tenant_id, app_id, entry_id, received_at, rows_digest)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
                """,
                (tenant, app_id, key, now, digest),
            )
            if not claimed.rowcount:
                result = await conn.execute(
                    """
                    SELECT ids, rows_digest FROM gateway.offline_receipts
                    WHERE tenant_id = %s AND app_id = %s AND entry_id = %s
                    """,
                    (tenant, app_id, key),
                )
                row = await result.fetchone()
                if row is None:  # pragma: no cover - purged between the two statements
                    raise StoreConflictError("idempotency receipt vanished")
                stored_ids, stored_digest = row
                if stored_digest is not None and bytes(stored_digest) != digest:
                    raise StoreParamError("idempotency key reused for different rows")
                return [str(i) for i in (stored_ids or [])], True
            if only_existing:
                # Rolls the claim back with the transaction: no receipt, no rows.
                raise StoreFullError("the app's storage budget is full")
            ids = await self._insert_rows(
                conn,
                tenant=tenant,
                app_id=app_id,
                table=table,
                prepared=prepared,
                created_by=created_by,
                label=label,
                owner_sub=owner_sub,
            )
            await conn.execute(
                """
                UPDATE gateway.offline_receipts SET ids = %s
                WHERE tenant_id = %s AND app_id = %s AND entry_id = %s
                """,
                (Jsonb(ids), tenant, app_id, key),
            )
            return ids, False

    async def _insert_rows(  # noqa: PLR0913 - one argument per insert fact
        self,
        conn: Any,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        prepared: Sequence[dict[str, Any]],
        created_by: str,
        label: Label,
        owner_sub: str,
    ) -> list[str]:
        """The inserts of one batch inside the caller's transaction."""
        ids: list[str] = []
        qualified = sql.Identifier(schema_name(app_id), table.name)
        label_json = label.to_json()
        for values in prepared:
            names = list(values)
            statement = sql.SQL(
                "INSERT INTO {} (_tenant, _created_by, _owner_sub, _label, _readers{})"
                " VALUES (%s, %s, %s, %s, %s{}) RETURNING id::text"
            ).format(
                qualified,
                sql.SQL("").join(sql.SQL(", {}").format(sql.Identifier(n)) for n in names),
                sql.SQL("").join(sql.SQL(", %s") for _ in names),
            )
            result = await conn.execute(
                statement,
                [
                    tenant,
                    created_by,
                    owner_sub,
                    label_json["class"],
                    Jsonb(label_json["readers"]),
                    *values.values(),
                ],
            )
            row = await result.fetchone()
            if row is None:  # pragma: no cover - RETURNING always yields a row
                raise StoreConflictError("insert returned no id")
            ids.append(str(row[0]))
        return ids

    async def _check_write_down(
        self,
        conn: Any,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        access: RowAccess,
        label: Label,
    ) -> Label:
        """Probe label joined with the frame; refuses when a matched row is readable below it."""
        probe = label.join(
            await self._probe_label(conn, tenant=tenant, app_id=app_id, table=table, access=access)
        )
        matched = await self._labels(
            conn, tenant=tenant, app_id=app_id, table=table, access=access, where=where
        )
        if any(not probe.flows_to(row) for row in matched):
            raise StoreWriteDownError(probe)
        return probe

    async def update(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        values: Mapping[str, Any],
        access: RowAccess,
        label: Label,
        step: TrailStep | None = None,
        due: Sequence[tuple[str, FlowMark]] = (),
    ) -> WriteResult:
        """Update matching rows the writer may see; their labels rise to include the label.

        The count depends on every visible row, so the result carries the
        probe label (frame label joined with every visible row). Rows whose
        own label is below that are refused (:class:`StoreWriteDownError`):
        changing them would signal the frame's data to their readers.
        ``step`` is written into the trail of every changed row.

        ``due`` names confirmation columns with a hand-over and the mark each
        gets (ADR-0113), in the same statement as the confirmation: only where
        the column was empty and the row is assigned to the person of the mark.
        Nothing between the confirmation and its mark can be lost.
        """
        prepared = _row_values(table, dict(values))
        compile_where(table, where, [], required=True)  # validate before reading labels
        async with _serialized(), self._pool.connection() as conn, conn.transaction():
            await conn.execute(_SNAPSHOT)
            await access.bind(conn)
            probe = await self._check_write_down(
                conn,
                tenant=tenant,
                app_id=app_id,
                table=table,
                where=where,
                access=access,
                label=label,
            )
            params: list[Any] = list(prepared.values())
            label_json = probe.to_json()
            rank = DataClass.ordered().index(probe.data_class) + 1
            params.extend([rank, Jsonb(label_json["readers"])])
            assignments = sql.SQL(", ").join(
                [sql.SQL("{} = %s").format(sql.Identifier(n)) for n in prepared]
                + [
                    sql.SQL("_updated_at = now()"),
                    sql.SQL(
                        "_label = ({order})[GREATEST("
                        "COALESCE(array_position({order}, _label), {top}), %s)]"
                    ).format(order=_CLASS_ORDER, top=sql.Literal(len(DataClass.ordered()))),
                    sql.SQL(
                        "_readers = (SELECT COALESCE(jsonb_agg(DISTINCT ty_e.e ORDER BY ty_e.e), "
                        "'[]'::jsonb) FROM (SELECT jsonb_array_elements(_readers) "
                        "UNION SELECT jsonb_array_elements(%s::jsonb)) AS ty_e(e))"
                    ),
                    *([] if step is None else [_TRAIL_ADD]),
                    *([_step_marks(due)] if due else []),
                ]
            )
            if step is not None:
                params.append(Jsonb([step.to_json()]))
            for column, mark in due:
                params.extend([mark.by, column, Jsonb(mark.to_json())])
            params.append(tenant)
            condition = compile_where(table, where, params, required=True)
            visible = access.predicate(params)
            returning: sql.Composable = sql.SQL("")
            if due:
                returning = sql.SQL(" RETURNING id::text, {}").format(
                    sql.SQL(", ").join(
                        sql.SQL("COALESCE(_step_flow->%s->>'since' = %s, false)") for _ in due
                    )
                )
                for column, mark in due:
                    params.extend([column, None if mark.since is None else mark.since.isoformat()])
            statement = sql.SQL("UPDATE {} SET {} WHERE _tenant = %s AND {} AND {}{}").format(
                sql.Identifier(schema_name(app_id), table.name),
                assignments,
                condition,
                visible,
                returning,
            )
            result = await conn.execute(statement, params)
            marked: dict[str, tuple[str, ...]] = {}
            if due:
                for row_id, *flags in await result.fetchall():
                    columns = tuple(c for (c, _), f in zip(due, flags, strict=True) if f)
                    if columns:
                        marked[str(row_id)] = columns
            return WriteResult(int(result.rowcount), probe, marked)

    async def claim_flow(  # noqa: PLR0913 - one argument per part of the request
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        row_id: str,
        access: RowAccess,
        decide: Callable[[RowClaim], FlowMark | None],
        step: str | None = None,
    ) -> FlowMark | None:
        """Lock one row and let ``decide`` set its mark before anything is sent.

        ``step`` takes the mark of the hand-over of that confirmation column
        (ADR-0113) instead of the row's own.

        ``decide`` gets the row and its mark and returns the mark to write, or
        ``None`` to leave the row as it is; whatever it raises leaves the row
        unchanged. The lock makes two calls for the same row one after the
        other, and the mark is committed before the start leaves the gateway:
        a crash afterwards leaves ``sent``, never a row that looks untouched.
        Returns ``None`` when the caller may not see the row.
        """
        source = sql.Identifier(schema_name(app_id), table.name)
        params: list[Any] = [] if step is None else [step]
        params.extend([tenant, _row_id(row_id)])
        visible = access.predicate(params)
        columns = sql.SQL(", ").join([sql.Identifier(c.name) for c in table.columns])
        stored_mark = sql.SQL("_flow" if step is None else "_step_flow->%s")
        async with self._pool.connection() as conn, conn.transaction():
            await access.bind(conn)
            result = await conn.execute(
                sql.SQL(
                    "SELECT _label, _readers, {}, {} FROM {} "
                    "WHERE _tenant = %s AND id = %s AND {} FOR UPDATE"
                ).format(stored_mark, columns, source, visible),
                params,
            )
            found = await result.fetchone()
            if found is None:
                return None
            data_class, readers, stored, *values = found
            mark = FlowMark.from_json(stored)
            claim = RowClaim(
                row=dict(zip([c.name for c in table.columns], values, strict=True)),
                label=Label.from_json({"class": data_class, "readers": readers}),
                mark=mark,
            )
            wanted = decide(claim)
            if wanted is None:
                return mark
            if step is None:
                await conn.execute(
                    sql.SQL("UPDATE {} SET _flow = %s WHERE _tenant = %s AND id = %s").format(
                        source
                    ),
                    (Jsonb(wanted.to_json()), tenant, _row_id(row_id)),
                )
            else:
                await conn.execute(
                    sql.SQL(
                        "UPDATE {} SET _step_flow = COALESCE(_step_flow, '{{}}'::jsonb) "
                        "|| jsonb_build_object(%s::text, %s::jsonb) WHERE _tenant = %s AND id = %s"
                    ).format(source),
                    (step, Jsonb(wanted.to_json()), tenant, _row_id(row_id)),
                )
            return wanted

    async def settle_flow(  # noqa: PLR0913 - one argument per part of the request
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        row_id: str,
        mark: FlowMark,
        step: str | None = None,
    ) -> None:
        """Write the outcome of an attempt; a started row never changes again.

        A refusal counts only for the attempt it belongs to (``mark.at``): a late
        one must not open a row that a newer attempt has sent. The outcome of a
        confirmation's hand-over counts only for that confirmation (``since``).
        """
        if step is not None:
            await self._settle_step(
                tenant=tenant, app_id=app_id, table=table, row_id=row_id, mark=mark, step=step
            )
            return
        async with self._pool.connection() as conn:
            await conn.execute(
                sql.SQL(
                    "UPDATE {} SET _flow = %s WHERE _tenant = %s AND id = %s "
                    "AND _flow->>'state' IS DISTINCT FROM 'started' "
                    "AND (%s OR _flow->>'at' = %s)"
                ).format(sql.Identifier(schema_name(app_id), table.name)),
                (
                    Jsonb(mark.to_json()),
                    tenant,
                    _row_id(row_id),
                    mark.state == "started",
                    mark.at.isoformat(),
                ),
            )

    async def _settle_step(  # noqa: PLR0913 - one argument per part of the request
        self, *, tenant: str, app_id: str, table: StoreTable, row_id: str, mark: FlowMark, step: str
    ) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                sql.SQL(
                    "UPDATE {} SET _step_flow = _step_flow "
                    "|| jsonb_build_object(%s::text, %s::jsonb) WHERE _tenant = %s AND id = %s "
                    "AND _step_flow->%s->>'state' IS DISTINCT FROM 'started' "
                    "AND _step_flow->%s->>'since' = %s "
                    "AND (%s OR _step_flow->%s->>'at' = %s)"
                ).format(sql.Identifier(schema_name(app_id), table.name)),
                (
                    step,
                    Jsonb(mark.to_json()),
                    tenant,
                    _row_id(row_id),
                    step,
                    step,
                    None if mark.since is None else mark.since.isoformat(),
                    mark.state == "started",
                    step,
                    mark.at.isoformat(),
                ),
            )

    async def flow_marks(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        ids: Sequence[str],
        access: RowAccess,
        owner_sub: str,
    ) -> tuple[dict[str, tuple[FlowMark | None, bool]], Label]:
        """``{row id: (mark, whether the caller entered it)}`` of the rows the
        caller may see, and the label the answer depends on."""
        params: list[Any] = [owner_sub, tenant, [_row_id(i) for i in ids]]
        visible = access.predicate(params)
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(_SNAPSHOT)
            await access.bind(conn)
            result = await conn.execute(
                sql.SQL(
                    "SELECT id::text, _flow, COALESCE(_owner_sub = %s, false) FROM {} "
                    "WHERE _tenant = %s AND id = ANY(%s) AND {}"
                ).format(sql.Identifier(schema_name(app_id), table.name), visible),
                params,
            )
            rows = await result.fetchall()
            label = await self._probe_label(
                conn, tenant=tenant, app_id=app_id, table=table, access=access
            )
        return {str(r[0]): (FlowMark.from_json(r[1]), bool(r[2])) for r in rows}, label

    async def assign(  # noqa: PLR0913 - one argument per part of the request
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        row_id: str,
        access: RowAccess,
        assignee: str | None,
        label: Label,
        by: str,
        now: dt.datetime,
    ) -> bool:
        """Assign one row to a person or to nobody; ``False`` when the caller cannot see it.

        The confirmation belongs to the person who gave it, so its columns are
        emptied when somebody else gets the row. Naming the same person again
        changes nothing.

        The choice of a person says something to them, so a frame that saw
        more than the row may show cannot make it (:class:`StoreWriteDownError`),
        as for an update. The row counts with the class of its table at least.
        """
        if table.assignment is None:
            raise StoreParamError("the entries of this table are not assigned")
        source = sql.Identifier(schema_name(app_id), table.name)
        params: list[Any] = [tenant, _row_id(row_id)]
        visible = access.predicate(params)
        async with self._pool.connection() as conn, conn.transaction():
            await access.bind(conn)
            result = await conn.execute(
                sql.SQL(
                    "SELECT _assignee_sub, _label, _readers, "
                    "(SELECT count(*) FROM jsonb_array_elements(COALESCE(_trail, '[]'::jsonb)) "
                    "AS ty_t(e) WHERE {given}) FROM {source} "
                    "WHERE _tenant = %s AND id = %s AND {visible} FOR UPDATE"
                ).format(source=source, visible=visible, given=_GIVEN),
                params,
            )
            found = await result.fetchone()
            if found is None:
                return False
            row = Label.from_json({"class": found[1], "readers": found[2]}).join(
                Label(table.effective_class)
            )
            if not label.flows_to(row):
                raise StoreWriteDownError(label.join(row))
            if found[0] == assignee:
                return True
            if assignee is not None and found[3] >= MAX_ASSIGNMENT_STEPS:
                raise StoreLimitError("the entry was assigned too often")
            step = TrailStep("withdrawn" if assignee is None else "assigned", now, by, assignee)
            emptied = sql.SQL("").join(
                sql.SQL("{} = NULL, ").format(sql.Identifier(name))
                for name in table.assignment.confirm
            )
            await conn.execute(
                sql.SQL(
                    "UPDATE {} SET {}_assignee_sub = %s, _label = %s, _updated_at = now(), {} "
                    "WHERE _tenant = %s AND id = %s"
                ).format(source, emptied, _TRAIL_ADD),
                (assignee, row.data_class.value, Jsonb([step.to_json()]), tenant, _row_id(row_id)),
            )
            return True

    async def assignments(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        ids: Sequence[str],
        access: RowAccess,
    ) -> tuple[dict[str, Assignment], Label]:
        """Assignment and trail of the rows the caller may see, and the answer's label."""
        params: list[Any] = [tenant, [_row_id(i) for i in ids]]
        visible = access.predicate(params)
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(_SNAPSHOT)
            await access.bind(conn)
            result = await conn.execute(
                sql.SQL(
                    "SELECT id::text, _owner_sub, _assignee_sub, _trail, _step_flow FROM {} "
                    "WHERE _tenant = %s AND id = ANY(%s) AND {}"
                ).format(sql.Identifier(schema_name(app_id), table.name), visible),
                params,
            )
            rows = await result.fetchall()
            label = await self._probe_label(
                conn, tenant=tenant, app_id=app_id, table=table, access=access
            )
        return {
            str(row_id): Assignment(
                owner,
                assignee,
                tuple(TrailStep.from_json(step) for step in trail or ()),
                {
                    str(column): mark
                    for column, value in (marks or {}).items()
                    if (mark := FlowMark.from_json(value)) is not None
                },
            )
            for row_id, owner, assignee, trail, marks in rows
        }, label

    async def references(
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        attachment_id: str,
        access: RowAccess,
    ) -> bool:
        """Whether a row the caller may see holds this photo."""
        columns = [c.name for c in table.columns if c.type is ColumnType.ATTACHMENT]
        if not columns:
            return False
        params: list[Any] = [tenant, *([_row_id(attachment_id)] * len(columns))]
        holds = sql.SQL(" OR ").join(
            [sql.SQL("{} = %s").format(sql.Identifier(name)) for name in columns]
        )
        visible = access.predicate(params)
        async with self._pool.connection() as conn, conn.transaction():
            await access.bind(conn)
            result = await conn.execute(
                sql.SQL("SELECT 1 FROM {} WHERE _tenant = %s AND ({}) AND {} LIMIT 1").format(
                    sql.Identifier(schema_name(app_id), table.name), holds, visible
                ),
                params,
            )
            return await result.fetchone() is not None

    async def delete(  # noqa: PLR0913 - one argument per part of the request
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        access: RowAccess,
        label: Label,
    ) -> WriteResult:
        """Delete matching rows the caller may see (probe label and write-down as update)."""
        compile_where(table, where, [], required=True)  # validate before reading labels
        async with _serialized(), self._pool.connection() as conn, conn.transaction():
            await conn.execute(_SNAPSHOT)
            await access.bind(conn)
            probe = await self._check_write_down(
                conn,
                tenant=tenant,
                app_id=app_id,
                table=table,
                where=where,
                access=access,
                label=label,
            )
            params: list[Any] = [tenant]
            condition = compile_where(table, where, params, required=True)
            visible = access.predicate(params)
            held = [c.name for c in table.columns if c.type is ColumnType.ATTACHMENT]
            returning = (
                sql.SQL(" RETURNING {}").format(
                    sql.SQL(", ").join(sql.Identifier(name) for name in held)
                )
                if held
                else sql.SQL("")
            )
            statement = sql.SQL("DELETE FROM {} WHERE _tenant = %s AND {} AND {}{}").format(
                sql.Identifier(schema_name(app_id), table.name), condition, visible, returning
            )
            result = await conn.execute(statement, params)
            count = int(result.rowcount)
            gone: set[str] = set()
            if held:
                for row in await result.fetchall():
                    gone.update(str(value) for value in row if value is not None)
            return WriteResult(count, probe, attachments=tuple(sorted(gone)))

    async def held_attachments(
        self, *, tenant: str, app_id: str, table: StoreTable, ids: Sequence[str]
    ) -> set[str]:
        """Which of ``ids`` any row of ``table`` still holds, whoever may see it.

        Used only to decide whether a file is still needed after a delete; no
        row content is returned.
        """
        held = [c.name for c in table.columns if c.type is ColumnType.ATTACHMENT]
        if not held or not ids:
            return set()
        found: set[str] = set()
        async with self._pool.connection() as conn:
            for name in held:
                result = await conn.execute(
                    sql.SQL(
                        "SELECT DISTINCT {col}::text FROM {tbl} "
                        "WHERE _tenant = %s AND {col}::text = ANY(%s)"
                    ).format(
                        col=sql.Identifier(name),
                        tbl=sql.Identifier(schema_name(app_id), table.name),
                    ),
                    (tenant, list(ids)),
                )
                found.update(str(r[0]) for r in await result.fetchall())
        return found

    async def row_count(self, tenant: str, app_id: str) -> int:
        """Rows the app keeps for ``tenant`` in all its tables (storage budget, ADR-0118)."""
        return (await self._row_counts(tenant, schema_name(app_id))).get(app_id, 0)

    async def row_usage(self, tenant: str) -> dict[str, int]:
        """Rows per app of ``tenant`` (storage report, ADR-0118)."""
        return await self._row_counts(tenant, None)

    async def _row_counts(self, tenant: str, schema: str | None) -> dict[str, int]:
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "SELECT schema_name, table_name FROM gateway.app_tables "
                "WHERE tenant_id = %s AND (%s::text IS NULL OR schema_name = %s)",
                (tenant, schema, schema),
            )
            tables = await result.fetchall()
        counts: dict[str, int] = {}
        for schema_, table in tables:
            # ``app_<id with - as _>``: ids never contain ``_`` (schema_name()).
            app_id = str(schema_).removeprefix("app_").replace("_", "-")
            statement = sql.SQL("SELECT count(*) FROM {} WHERE _tenant = %s").format(
                sql.Identifier(schema_, table)
            )
            async with self._pool.connection() as conn:
                try:
                    found = await (await conn.execute(statement, (tenant,))).fetchone()
                except pg_errors.UndefinedTable:
                    continue
            counts[app_id] = counts.get(app_id, 0) + (int(found[0]) if found else 0)
        return counts

    async def enforce_retention(self) -> int:
        """Delete rows older than their app's retention period; returns rows deleted."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT tenant_id, schema_name, table_name, retention_days
                FROM gateway.app_tables WHERE retention_days IS NOT NULL
                """
            )
            targets = await result.fetchall()
        deleted = 0
        for tenant, schema, table, days in targets:
            statement = sql.SQL(
                "DELETE FROM {} WHERE _tenant = %s"
                " AND _created_at < now() - make_interval(days => %s)"
            ).format(sql.Identifier(schema, table))
            async with self._pool.connection() as conn:
                try:
                    result = await conn.execute(statement, (tenant, days))
                except pg_errors.UndefinedTable:
                    continue
                deleted += result.rowcount
        return deleted
