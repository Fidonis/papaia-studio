"""The view SQL guard and placeholder compilation (M7)."""

from __future__ import annotations

import pytest

from papaia_studio_gateway.sql import compile_view
from papaia_studio_gateway.sql.guard import SqlGuardError, check, strip_comments, tokens

ALLOWED = [
    ("postgres", "SELECT id, name FROM orders WHERE region = :region"),
    ("postgres", "SELECT pg_typeof(amount), current_setting('papaia_studio.user') FROM orders"),
    ("postgres", 'SELECT "user", "set" FROM pg_catalog.pg_class'),
    ("postgres", "with t as (select 1 as n) select n from t"),
    ("postgres", "SELECT 'DROP TABLE x; --' AS harmless FROM t"),
    ("postgres", 'SELECT "delete" FROM t'),
    ("postgres", "SELECT $$ insert $$ AS s"),
    ("postgres", "SELECT updated_at, created_by FROM t -- delete later\n"),
    ("postgres", "SELECT a::text FROM t WHERE b LIKE 'x%'"),
    ("mssql", "SELECT TOP 10 [Order], [Delete] FROM dbo.Orders WHERE Region = :region"),
    ("mssql", "SELECT N'exec' AS s FROM t /* exec xp_cmdshell */"),
]

REFUSED = [
    ("postgres", "DELETE FROM orders"),
    ("postgres", "SELECT 1; SELECT 2"),
    ("postgres", "SELECT 1;"),
    ("postgres", "SELECT * INTO copy FROM orders"),
    ("postgres", "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d"),
    ("postgres", "SELECT pg_sleep(10)"),
    ("postgres", "SELECT * FROM dblink('host=x', 'select 1') AS t(a int)"),
    ("postgres", "COPY t TO PROGRAM 'id'"),
    ("postgres", "SELECT lo_import('/etc/passwd')"),
    ("postgres", "SELECT pg_read_file('/etc/passwd')"),
    ("postgres", "SET role postgres"),
    ("postgres", "VALUES (1)"),
    ("postgres", "SELECT 'unterminated"),
    ("mssql", "EXEC sp_who"),
    ("mssql", "SELECT * FROM OPENROWSET('SQLNCLI', 'x', 'select 1')"),
    ("mssql", "WAITFOR DELAY '00:00:10'"),
    ("mssql", "SELECT 1 WAITFOR DELAY '0:0:5'"),
    ("mssql", "SELECT * FROM t; SHUTDOWN"),
    ("mssql", "SELECT xp_cmdshell('dir')"),
    ("mssql", "SELECT * FROM OPENQUERY(remote, 'select 1')"),
    ("mssql", "BACKUP DATABASE x TO DISK = 'c:/x'"),
    # RT-06 (third review round): quoted, schema-qualified and string-run functions.
    ("postgres", 'SELECT "pg_sleep"(5)'),
    ("postgres", 'SELECT "PG_SLEEP"(5)'),
    ("postgres", "SELECT pg_catalog.\"dblink\"('host=evil', 'select 1') AS t(a int)"),
    ("postgres", "SELECT \"lo_import\"('/etc/passwd')"),
    (
        "postgres",
        "WITH c AS MATERIALIZED (SELECT set_config('papaia_studio.user','ceo',true) v) "
        "SELECT o.* FROM c, orders o",
    ),
    ("postgres", "SELECT pg_catalog.set_config('papaia_studio.user', 'ceo', true)"),
    ("postgres", "SELECT \"set_config\"('papaia_studio.user', 'ceo', true)"),
    ("postgres", "SELECT query_to_xml('select set_config(''a'',''b'',true)', true, true, '')"),
    ("postgres", "SELECT pg_terminate_backend(1)"),
    ("postgres", "SELECT pg_advisory_lock(1)"),
    ("postgres", 'SELECT U&"\\0070g_sleep"(1)'),
    ("mssql", "SELECT [xp_cmdshell]('dir')"),
    ("mssql", "SELECT \"sp_executesql\"(N'select 1')"),
    ("mssql", "SELECT * FROM [OPENROWSET]('SQLNCLI', 'x', 'select 1')"),
]


@pytest.mark.parametrize(("dialect", "sql"), ALLOWED)
def test_read_statements_pass(dialect: str, sql: str) -> None:
    check(sql, dialect)  # type: ignore[arg-type]


@pytest.mark.parametrize(("dialect", "sql"), REFUSED)
def test_writing_and_executing_statements_are_refused(dialect: str, sql: str) -> None:
    with pytest.raises(SqlGuardError):
        check(sql, dialect)  # type: ignore[arg-type]


def test_brackets_are_identifiers_only_in_mssql() -> None:
    kinds = [t.kind for t in tokens("SELECT [a b] FROM t", "mssql")]
    assert "quoted" in kinds
    assert "quoted" not in [t.kind for t in tokens("SELECT a[1] FROM t", "postgres")]


def test_comments_are_removed_outside_literals() -> None:
    assert strip_comments("SELECT 1 -- x\n/* y */ + 2").split() == ["SELECT", "1", "+", "2"]
    assert "--" in strip_comments("SELECT '--keep'")


def test_named_parameters_compile_to_pyformat() -> None:
    query = compile_view(
        "SELECT * FROM t WHERE r = :region AND name LIKE 'A%' AND x = ':notaparam'",
        {"region": "north", "unused": 1},
        "postgres",
    )
    assert query.text == (
        "SELECT * FROM t WHERE r = %(region)s AND name LIKE 'A%%' AND x = ':notaparam'"
    )
    assert query.params == {"region": "north"}


def test_casts_are_not_parameters() -> None:
    query = compile_view("SELECT a::text FROM t WHERE b = :b", {}, "postgres")
    assert query.text == "SELECT a::text FROM t WHERE b = %(b)s"
    assert query.params == {"b": None}


def test_release_01_pyformat_passes_unchanged() -> None:
    query = compile_view("SELECT * FROM t WHERE r = %(region)s", {"region": "n"}, "postgres")
    assert query.text == "SELECT * FROM t WHERE r = %(region)s"
    with pytest.raises(SqlGuardError):
        compile_view("SELECT * FROM t WHERE a = %(a)s AND b = :b", {}, "postgres")


def test_guard_error_names_the_construct() -> None:
    with pytest.raises(SqlGuardError) as info:
        check("SELECT 1 WAITFOR DELAY '0:0:1'", "mssql")
    assert "waitfor" in str(info.value).lower()
