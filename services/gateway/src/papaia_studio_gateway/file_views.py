"""File-backed data views: CSV and DATEV export files (C3).

Small firms and tax advisers export deadlines, open items or account balances
from DATEV and similar systems as files. A file source reads one such file
from a read-only drop folder (``PAPAIA_STUDIO_FILE_SOURCES_DIR``) so an app can
show it without any connection to the source system.

* ``path`` is relative to the drop folder; absolute paths, ``..`` segments and
  symbolic links that leave the folder are refused.
* ``format: csv`` reads the column header from the first line;
  ``datev_extf`` skips DATEV's format header (``"EXTF";...``) and reads the
  column header from line 2. ``encoding`` (``cp1252`` for DATEV), the
  ``delimiter`` and the ``decimal`` separator are configured per source.
* A view is declarative (no query language): the columns it returns, equality
  filters bound to view parameters, and optionally ``group_by`` with
  aggregates. Grouped results always carry ``n`` (rows per group), so the
  k-minimum of aggregating views applies exactly as for SQL views.
* Every result carries ``as_of``, the file's modification time in UTC, so the
  app can say how fresh the data is.

Values are returned as text exactly as in the file, except aggregates, which
are computed from numbers parsed with the configured decimal separator.
"""

from __future__ import annotations

import asyncio
import csv
import io
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from typing import Any

from papaia_studio_gateway.controlplane import DataSourceConfig, FileViewDefinition

__all__ = ["FileViewError", "FileViewResult", "MAX_FILE_BYTES", "read_file_view", "resolve_path"]

#: Upper bound of a file read into memory for one view call.
MAX_FILE_BYTES = 64 * 1024 * 1024
_MAX_COLUMNS = 1_000


class FileViewError(RuntimeError):
    """The file is missing, outside the drop folder, too large or malformed."""


@dataclass(frozen=True, slots=True)
class FileViewResult:
    """Rows of a file view, the truncation flag and the file's modification time."""

    columns: list[str]
    rows: list[dict[str, Any]]
    truncated: bool
    as_of: datetime


def resolve_path(base: Path | None, relative: str | None) -> Path:
    """The file below ``base`` named by ``relative``; refuses every escape."""
    if base is None:
        raise FileViewError("file sources are disabled (no PAPAIA_STUDIO_FILE_SOURCES_DIR)")
    if not relative:
        raise FileViewError("file source has no path")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or "\\" in relative or any(p in {"..", ""} for p in pure.parts):
        raise FileViewError("file source path must be relative and stay in the drop folder")
    root = base.resolve()
    target = (root / pure).resolve()
    if not target.is_relative_to(root):
        raise FileViewError("file source path leaves the drop folder")
    return target


def _number(value: str, decimal: str) -> Decimal | None:
    text = value.strip()
    if not text:
        return None
    if decimal == ",":
        text = text.replace(".", "").replace(",", ".")
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _decimal_text(value: Decimal) -> str:
    """Plain decimal text without exponent (JSON-safe, precision kept)."""
    text = format(value.normalize(), "f")
    return "0" if text in {"-0", ""} else text


def _read(path: Path, source: DataSourceConfig) -> tuple[list[str], list[list[str]], datetime]:
    try:
        stat = path.stat()
        if stat.st_size > MAX_FILE_BYTES:
            raise FileViewError("file is too large")
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise FileViewError("file not found") from exc
    except OSError as exc:
        raise FileViewError("file is not readable") from exc
    try:
        text = raw.decode(source.encoding)
    except UnicodeDecodeError as exc:
        raise FileViewError("file does not match the configured encoding") from exc
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=source.delimiter)
    lines = [line for line in reader if any(cell.strip() for cell in line)]
    if source.format == "datev_extf":
        if not lines or not lines[0] or lines[0][0].strip().upper() not in {"EXTF", "DTVF"}:
            raise FileViewError("file has no DATEV format header")
        lines = lines[1:]
    if not lines:
        raise FileViewError("file has no column header")
    header = [cell.strip() for cell in lines[0]]
    if len(header) > _MAX_COLUMNS or len(set(header)) != len(header) or "" in header:
        raise FileViewError("column header is empty, duplicated or too wide")
    as_of = datetime.fromtimestamp(stat.st_mtime, UTC)
    return header, lines[1:], as_of


def _aggregate(
    rows: Iterable[dict[str, str]],
    definition: FileViewDefinition,
    decimal: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    groups: dict[tuple[str, ...], list[dict[str, str]]] = {}
    for row in rows:
        groups.setdefault(tuple(row[c] for c in definition.group_by), []).append(row)
    columns = [*definition.group_by, *(f"{a.fn}_{a.column}" for a in definition.aggregates), "n"]
    result: list[dict[str, Any]] = []
    for key in sorted(groups):
        members = groups[key]
        out: dict[str, Any] = dict(zip(definition.group_by, key, strict=True))
        for aggregate in definition.aggregates:
            numbers = [
                n for n in (_number(m[aggregate.column], decimal) for m in members) if n is not None
            ]
            name = f"{aggregate.fn}_{aggregate.column}"
            if aggregate.fn == "count":
                out[name] = len(numbers)
            elif not numbers:
                out[name] = None
            elif aggregate.fn == "sum":
                out[name] = _decimal_text(sum(numbers, Decimal(0)))
            elif aggregate.fn == "avg":
                out[name] = _decimal_text(sum(numbers, Decimal(0)) / len(numbers))
            elif aggregate.fn == "min":
                out[name] = _decimal_text(min(numbers))
            else:
                out[name] = _decimal_text(max(numbers))
        out["n"] = len(members)
        result.append(out)
    return columns, result


def _evaluate(
    header: list[str],
    lines: list[list[str]],
    *,
    source: DataSourceConfig,
    definition: FileViewDefinition,
    params: Mapping[str, Any],
    max_rows: int,
) -> tuple[list[str], list[dict[str, Any]], bool]:
    known = set(header)
    needed = {
        *definition.columns,
        *(f.column for f in definition.filters),
        *definition.group_by,
        *(a.column for a in definition.aggregates),
    }
    if not needed <= known:
        raise FileViewError("view names columns the file does not have")
    filters = [
        (f.column, _param_text(params.get(f.param)))
        for f in definition.filters
        if params.get(f.param) is not None
    ]
    selected: list[dict[str, str]] = []
    for line in lines:
        row = {name: (line[i].strip() if i < len(line) else "") for i, name in enumerate(header)}
        if all(row[column] == value for column, value in filters):
            selected.append(row)
    if definition.group_by or definition.aggregates:
        columns, result = _aggregate(selected, definition, source.decimal)
    else:
        columns = list(definition.columns)
        result = [{c: row[c] for c in columns} for row in selected]
    return columns, result[:max_rows], len(result) > max_rows


def _param_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


async def read_file_view(
    base: Path | None,
    source: DataSourceConfig,
    definition: FileViewDefinition,
    params: Mapping[str, Any],
    *,
    max_rows: int,
) -> FileViewResult:
    """Read the source file and evaluate the view (in a worker thread)."""
    path = resolve_path(base, source.path)

    def run() -> FileViewResult:
        if not os.access(path, os.R_OK):
            raise FileViewError("file not found or not readable")
        header, lines, as_of = _read(path, source)
        columns, rows, truncated = _evaluate(
            header, lines, source=source, definition=definition, params=params, max_rows=max_rows
        )
        return FileViewResult(columns, rows, truncated, as_of)

    return await asyncio.to_thread(run)
