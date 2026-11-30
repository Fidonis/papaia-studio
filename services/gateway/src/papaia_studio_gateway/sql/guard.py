"""Statement guard for administrator-written view SQL (M7, ADR-0039).

A data view's SQL is configuration, written by an administrator and approved
by a second person. The guard is a second line next to the read-only database
login, the read-only transaction (PostgreSQL) and the read-only application
intent (MS SQL): it refuses every construct that writes, executes code, reaches
other servers, waits or administers, so a mistake or a manipulated catalog
entry cannot turn a view into a write path. It runs at control-plane
validation and again before every execution.

Rules, applied after comments are removed and outside string literals and
quoted identifiers:

* exactly one statement; ``;`` is refused anywhere (also at the end);
* the statement starts with ``SELECT`` or ``WITH``;
* no ``INTO`` (``SELECT ... INTO`` creates tables), no ``EXEC``/``EXECUTE``,
  ``OPENROWSET``, ``OPENQUERY``, ``OPENDATASOURCE``, ``xp_``/``sp_``
  procedures, ``WAITFOR``, ``BULK``, ``DBCC``;
* no data-changing or schema-changing keyword (``INSERT``, ``UPDATE``,
  ``DELETE``, ``MERGE``, ``TRUNCATE``, ``CREATE``, ``ALTER``, ``DROP``,
  ``GRANT``, ``REVOKE``), which also covers data-modifying CTEs;
* PostgreSQL additionally: no ``COPY``, ``CALL``, ``LOCK``, ``LISTEN``/``NOTIFY``,
  ``SET``, no ``pg_sleep``/``dblink``/``lo_`` functions, no ``set_config``
  (it would overwrite the person's row-level-security context), no
  ``query_to_xml`` family (SQL passed as a string), no ``pg_*`` function
  calls except ``pg_typeof``, ``pg_column_size`` and ``pg_size_pretty``, and no
  ``U&`` unicode-escaped names;
* function and procedure names are checked also when schema-qualified or
  written as quoted identifiers (``"pg_sleep"``, ``[xp_cmdshell]``), because
  the database resolves them to the same objects (RT-06, third review round).

The module has no dependency on the rest of the gateway so that the control
plane can apply the identical rules.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

__all__ = ["Dialect", "SqlGuardError", "check", "strip_comments", "tokens"]

Dialect = Literal["postgres", "mssql"]

_COMMON_FORBIDDEN = frozenset(
    {
        "into",
        "exec",
        "execute",
        "openrowset",
        "openquery",
        "opendatasource",
        "waitfor",
        "bulk",
        "dbcc",
        "insert",
        "update",
        "delete",
        "merge",
        "truncate",
        "create",
        "alter",
        "drop",
        "grant",
        "revoke",
    }
)
_DIALECT_FORBIDDEN: dict[str, frozenset[str]] = {
    "postgres": frozenset(
        {"copy", "call", "lock", "listen", "notify", "set", "pg_sleep", "dblink", "dblink_exec"}
    ),
    "mssql": frozenset({"shutdown", "kill", "reconfigure", "backup", "restore", "use"}),
}
_PROCEDURE_PREFIXES = ("xp_", "sp_")
_POSTGRES_PREFIXES = ("lo_", "pg_read", "pg_ls", "pg_stat_file", "dblink", "pg_sleep")
#: PostgreSQL functions refused wherever they are called, also schema-qualified
#: or as quoted identifiers (RT-06, third review round): ``set_config`` would
#: overwrite the person's row-level-security context, the ``*_to_xml`` family
#: runs SQL passed as a string, past every other rule here.
_POSTGRES_FUNCTIONS = frozenset(
    {
        "set_config",
        "query_to_xml",
        "query_to_xmlschema",
        "query_to_xml_and_xmlschema",
        "cursor_to_xml",
        "cursor_to_xmlschema",
    }
)
#: ``pg_*`` functions are administration and server access; only these
#: read-only helpers may be called.
_POSTGRES_PG_CALLS_ALLOWED = frozenset({"pg_typeof", "pg_column_size", "pg_size_pretty"})
#: Names refused also as quoted identifiers (they act as functions when quoted).
_QUOTED_FORBIDDEN = frozenset({"openrowset", "openquery", "opendatasource"})
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")


class SqlGuardError(ValueError):
    """The statement contains a forbidden construct; ``construct`` names it."""

    def __init__(self, construct: str) -> None:
        super().__init__(f"forbidden construct: {construct}")
        self.construct = construct


@dataclass(frozen=True, slots=True)
class Token:
    """A lexical piece of the statement: ``word``, ``string``, ``quoted`` or ``other``."""

    kind: Literal["word", "string", "quoted", "other", "param"]
    text: str


def _opens_literal(text: str, i: int, dialect: Dialect) -> bool:
    """Whether a literal or quoted identifier starts at ``i`` in this dialect.

    ``[...]`` quotes identifiers in MS SQL only (it subscripts arrays in
    PostgreSQL); ``$tag$`` dollar quoting exists in PostgreSQL only.
    """
    ch = text[i]
    if ch in "'\"":
        return True
    if ch == "[":
        return dialect == "mssql"
    return ch == "$" and dialect == "postgres" and _dollar_tag(text, i) is not None


def strip_comments(text: str, dialect: Dialect = "postgres") -> str:
    """Remove ``--`` line comments and (nested) ``/* */`` block comments.

    Comments are replaced by a space so that ``SEL/**/ECT`` never becomes a
    keyword. String literals and quoted identifiers are kept untouched.
    An unterminated block comment or literal is an error, not a guess.
    """
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "-" and text.startswith("--", i):
            end = text.find("\n", i)
            i = n if end < 0 else end
            out.append(" ")
            continue
        if ch == "/" and text.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            if depth:
                raise SqlGuardError("unterminated comment")
            out.append(" ")
            continue
        if _opens_literal(text, i, dialect):
            end = _literal_end(text, i)
            out.append(text[i:end])
            i = end
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _dollar_tag(text: str, start: int) -> str | None:
    match = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$", text[start:])
    return match.group(0) if match else None


def _literal_end(text: str, start: int) -> int:
    """Index after the literal or quoted identifier starting at ``start``."""
    ch = text[start]
    if ch == "$":
        tag = _dollar_tag(text, start)
        assert tag is not None  # noqa: S101 - checked by the caller
        end = text.find(tag, start + len(tag))
        if end < 0:
            raise SqlGuardError("unterminated literal")
        return end + len(tag)
    close = "]" if ch == "[" else ch
    i = start + 1
    while i < len(text):
        if text[i] == close:
            if i + 1 < len(text) and text[i + 1] == close:
                i += 2  # doubled quote inside the literal
                continue
            return i + 1
        i += 1
    raise SqlGuardError("unterminated literal")


def tokens(text: str, dialect: Dialect = "postgres") -> Iterator[Token]:
    """Tokens of a comment-free statement."""
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if _opens_literal(text, i, dialect):
            end = _literal_end(text, i)
            kind: Literal["string", "quoted"] = "string" if ch in "'$" else "quoted"
            yield Token(kind, text[i:end])
            i = end
            continue
        if ch == ":" and i + 1 < n and text[i + 1] == ":":
            yield Token("other", "::")
            i += 2
            continue
        if ch == ":" and i + 1 < n and (text[i + 1].isalpha() or text[i + 1] == "_"):
            match = _WORD.match(text, i + 1)
            assert match is not None  # noqa: S101 - first character checked above
            yield Token("param", match.group(0))
            i = match.end()
            continue
        match = _WORD.match(text, i)
        if match is not None:
            yield Token("word", match.group(0))
            i = match.end()
            continue
        yield Token("other", ch)
        i += 1


def _name(token: Token) -> str:
    """The lower-cased name of a word or quoted identifier (quotes removed).

    PostgreSQL resolves ``"pg_sleep"`` and MS SQL ``[xp_cmdshell]`` to the
    same objects as the bare names, so the name rules must see through the
    quotes (RT-06). Lower-casing can only refuse more, never less.
    """
    if token.kind != "quoted":
        return token.text.lower()
    close = "]" if token.text[0] == "[" else token.text[0]
    return token.text[1:-1].replace(close + close, close).lower()


def _check_name(name: str, dialect: Dialect, *, called: bool) -> None:
    """Rules for a name in any position; ``called`` when ``(`` follows it."""
    if name.startswith(_PROCEDURE_PREFIXES):
        raise SqlGuardError(name[:3].upper() + " procedure")
    if dialect != "postgres":
        return
    if name.startswith(_POSTGRES_PREFIXES) or name in _POSTGRES_FUNCTIONS:
        raise SqlGuardError(name)
    if called and name.startswith("pg_") and name not in _POSTGRES_PG_CALLS_ALLOWED:
        raise SqlGuardError(name)


def check(text: str, dialect: Dialect) -> None:  # noqa: C901 - one rule per branch
    """Raise :class:`SqlGuardError` unless ``text`` is one read-only query."""
    if dialect not in _DIALECT_FORBIDDEN:
        raise SqlGuardError("unknown dialect")
    body = strip_comments(text, dialect)
    items = list(tokens(body, dialect))
    if not items:
        raise SqlGuardError("empty statement")
    first = items[0]
    if first.kind != "word" or first.text.lower() not in {"select", "with"}:
        raise SqlGuardError("statement must start with SELECT or WITH")
    forbidden = _COMMON_FORBIDDEN | _DIALECT_FORBIDDEN[dialect]
    for index, token in enumerate(items):
        if token.kind == "other" and token.text == ";":
            raise SqlGuardError(";")
        if token.kind not in {"word", "quoted"}:
            continue
        following = items[index + 1] if index + 1 < len(items) else None
        called = following is not None and following.kind == "other" and following.text == "("
        name = _name(token)
        if token.kind == "word":
            if name in forbidden:
                raise SqlGuardError(name.upper())
            if (
                dialect == "postgres"
                and name == "u"
                and following is not None
                and following.text == "&"
            ):
                # ``U&"\0070g_sleep"`` spells a name with escapes the guard cannot see.
                raise SqlGuardError("unicode escape")
        elif name in _QUOTED_FORBIDDEN:
            raise SqlGuardError(name.upper())
        _check_name(name, dialect, called=called)
