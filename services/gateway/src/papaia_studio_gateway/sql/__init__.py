"""SQL data-view drivers (M7, S5, ADR-0039).

A data view's SQL runs through a :class:`SqlDriver` per data source. Two
dialects exist: ``postgres`` (psycopg, the release 0.1 path) and ``mssql``
(the pure-Python TDS driver ``python-tds``; no ODBC stack in the image). Both
share the statement guard (:mod:`papaia_studio_gateway.sql.guard`) and the
compiler below, so what is allowed and how parameters travel does not depend
on the database.

**Parameters.** View SQL names parameters as ``:name`` (``%(name)s`` from
release 0.1 keeps working for PostgreSQL). The compiler turns them into the
driver's placeholders and passes the values separately; a value is never
written into the statement text.

**Identity.** With ``identity: user_context`` (PostgreSQL only) the driver
receives a :class:`UserContext` and sets it transaction-locally before the
query, so the source's row-level security decides which rows the person sees.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

from papaia_studio_gateway.sql.guard import Dialect, SqlGuardError, check, strip_comments, tokens

if TYPE_CHECKING:  # the wire models import nothing from here; avoid a cycle at runtime
    from papaia_studio_gateway.controlplane import DataSourceConfig
    from papaia_studio_gateway.secrets import SecretResolver

__all__ = [
    "CompiledQuery",
    "Dialect",
    "RlsBypassError",
    "SqlDriver",
    "SqlDriverError",
    "SqlGuardError",
    "SqlResult",
    "UserContext",
    "compile_view",
]


class SqlDriverError(RuntimeError):
    """The source failed (connection, timeout, query error); reported as unavailable."""


class RlsBypassError(SqlDriverError):
    """A ``user_context`` source logs in with a role that bypasses row-level security."""


@dataclass(frozen=True, slots=True)
class CompiledQuery:
    """Statement text with driver placeholders and the values for them."""

    text: str
    params: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class SqlResult:
    """Column names, at most ``max_rows`` rows and whether more existed."""

    columns: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    truncated: bool


@dataclass(frozen=True, slots=True)
class UserContext:
    """Who the source should apply its row-level security to.

    ``groups`` is ``None`` when the source is configured without groups; the
    driver then sets an empty JSON array, never leaves a previous value.
    """

    user: str
    groups: tuple[str, ...] | None = None


class SqlDriver(Protocol):
    """One open connection pool to one data source."""

    dialect: Literal["postgres", "mssql"]

    async def open(self, source: DataSourceConfig, secrets: SecretResolver) -> None:
        """Connect with the source's resolved credentials (verifying what must be verified)."""
        ...

    async def close(self) -> None:
        """Release every connection."""
        ...

    async def fetch(
        self,
        query: CompiledQuery,
        *,
        timeout_ms: int,
        max_rows: int,
        user_context: UserContext | None,
    ) -> SqlResult:
        """Run one read-only query and read at most ``max_rows + 1`` rows."""
        ...


def compile_view(definition: str, params: Mapping[str, Any], dialect: Dialect) -> CompiledQuery:
    """Guard ``definition`` and bind ``params`` for ``dialect``.

    ``:name`` placeholders become ``%(name)s`` (the ``pyformat`` style of both
    psycopg and python-tds). When the text uses ``:name`` placeholders, every
    other ``%`` is doubled so the driver reads it literally (``LIKE 'a%'``).
    Statements already written with ``%(name)s`` (PostgreSQL views of release
    0.1) are passed unchanged. Parameters the statement does not reference are
    dropped; a referenced parameter without a value is bound as ``NULL``.
    """
    check(definition, dialect)
    body = strip_comments(definition, dialect)
    pieces = list(tokens(body, dialect))
    named = [t.text for t in pieces if t.kind == "param"]
    if not named:
        return CompiledQuery(body.strip(), dict(params))
    if "%(" in body:
        raise SqlGuardError("mixed placeholder styles")
    out: list[str] = []
    for token in _with_spacing(body, dialect):
        if token[0] == "param":
            out.append(f"%({token[1]})s")
        else:
            out.append(token[1].replace("%", "%%"))
    return CompiledQuery("".join(out).strip(), {name: params.get(name) for name in set(named)})


def _with_spacing(body: str, dialect: Dialect) -> list[tuple[str, str]]:
    """Tokens including the whitespace between them, to rebuild the statement."""
    result: list[tuple[str, str]] = []
    position = 0
    for token in tokens(body, dialect):
        text = ":" + token.text if token.kind == "param" else token.text
        start = body.index(text, position)
        if start > position:
            result.append(("space", body[position:start]))
        if token.kind == "param":
            result.append(("param", token.text))
        else:
            result.append(("text", text))
        position = start + len(text)
    if position < len(body):
        result.append(("space", body[position:]))
    return result
