"""MS SQL data views against a real SQL Server (contract §4 M7, ADR-0039, ADR-0054).

A pairing test (TS-11): the pull request run deselects it, ``make test-pairing`` runs it
against the Compose profile ``mssql-test`` (``make mssql-test-up``) with
``PAPAIA_STUDIO_TEST_MSSQL_DSN`` and ``PAPAIA_STUDIO_TEST_MSSQL_PASSWORD`` set (the
variables are listed in ``docs/connectors/data-views-mssql.md``, "Tests"); without them it
fails. The server holds twelve synthetic orders (``deploy/compose/mssql/seed.sql``):
purchasing has seven rows, finance three and sales two. The login ``papaia_reader`` holds
``db_datareader`` only.

The server certificate is validated as in production, against the test CA in
``PAPAIA_STUDIO_TEST_MSSQL_CA_FILE``.
"""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx
import pytest

from papaia_studio_gateway.controlplane import DataSourceConfig, ViewConfig
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sql.mssql import STATEMENT_HANDLE_METHOD, parse_mssql_dsn
from papaia_studio_gateway.views import (
    ViewError,
    ViewExecutor,
    ViewQueryRejectedError,
    validate_view_params,
)

pytestmark = [
    pytest.mark.pairing,
    pytest.mark.mssql,
    # python-tds checks the host name with pyOpenSSL's X509 accessors, which
    # pyOpenSSL marks deprecated; the strict warning filter would turn that into
    # a failed TLS handshake. Only these warnings, only from python-tds's TLS module.
    pytest.mark.filterwarnings("ignore::DeprecationWarning:pytds.tls"),
]

_SECRET = "PAPAIA_STUDIO_SECRET_MSSQL"
MISSING_MSSQL_SERVER = (
    "pairing test without its server: start `make mssql-test-up` and set "
    "PAPAIA_STUDIO_TEST_MSSQL_DSN and PAPAIA_STUDIO_TEST_MSSQL_PASSWORD"
)
_ORDER_COUNT = 12


@dataclass(frozen=True, slots=True)
class MssqlTarget:
    dsn: str
    password: str
    ca_file: str | None


@pytest.fixture
def target() -> MssqlTarget:
    dsn = os.environ.get("PAPAIA_STUDIO_TEST_MSSQL_DSN")
    password = os.environ.get("PAPAIA_STUDIO_TEST_MSSQL_PASSWORD")
    if not dsn or not password:
        pytest.fail(MISSING_MSSQL_SERVER)
    return MssqlTarget(dsn, password, os.environ.get("PAPAIA_STUDIO_TEST_MSSQL_CA_FILE"))


def _source(target: MssqlTarget, **values: Any) -> DataSourceConfig:
    values.setdefault("id", "erp")
    values.setdefault("kind", "mssql")
    values.setdefault("dsn_ref", target.dsn)
    values.setdefault("credential_ref", f"env:{_SECRET}")
    return DataSourceConfig.model_validate(values)


def _view(**values: Any) -> ViewConfig:
    values.setdefault("name", "orders")
    values.setdefault("data_class", "internal")
    values.setdefault("source", "erp")
    return ViewConfig.model_validate(values)


@pytest.fixture
async def executor(target: MssqlTarget) -> AsyncIterator[ViewExecutor]:
    secrets = SecretResolver({_SECRET: target.password})
    async with httpx.AsyncClient() as http:
        views = ViewExecutor(secrets, http, mssql_ca_file=target.ca_file)
        try:
            yield views
        finally:
            await views.close()


async def _order_count(executor: ViewExecutor, target: MssqlTarget) -> int:
    result = await executor.execute(
        _view(name="count", query="SELECT COUNT(*) AS c FROM dbo.orders"),
        _source(target),
        {},
        k_min=None,
    )
    count = result.rows[0]["c"]
    assert isinstance(count, int)
    return count


async def test_aggregation_suppresses_groups_below_k_min(
    executor: ViewExecutor, target: MssqlTarget
) -> None:
    view = _view(
        query=(
            "SELECT department, COUNT(*) AS n, SUM(amount) AS total "
            "FROM dbo.orders GROUP BY department ORDER BY department"
        ),
        aggregating=True,
        k_min=5,
    )
    result = await executor.execute(view, _source(target), {}, k_min=5)
    # Purchasing (seven orders) stays; finance (three) and sales (two) are below k = 5.
    assert [(r["department"], r["n"]) for r in result.rows] == [("purchasing", 7)]
    # Decimals travel as strings to keep their precision.
    assert Decimal(result.rows[0]["total"]) == Decimal("1802.60")
    assert result.columns == ["department", "n", "total"] and not result.truncated

    # A larger k from the preset or the policy removes the last group as well.
    stricter = await executor.execute(view, _source(target), {}, k_min=8)
    assert stricter.rows == []

    # An aggregating view never runs without a k minimum.
    with pytest.raises(ViewError, match="k minimum"):
        await executor.execute(view, _source(target), {}, k_min=None)


async def test_parameter_bound_to_a_claim_wins_over_app_input(
    executor: ViewExecutor, target: MssqlTarget
) -> None:
    view = _view(
        query="SELECT id, amount FROM dbo.orders WHERE requester = :requester ORDER BY id",
        params={"requester": {"type": "string", "required": True}},
    )
    # The manifest binds `requester` to the caller's claim (`from_claim`); the
    # gateway resolves it from the signed-in person and passes it as `bound`.
    # An app that supplies another person's name does not get that person's rows.
    claim_value = "q2-builder"
    values = validate_view_params(view, {"requester": "data-owner"}, {"requester": claim_value})
    assert values == {"requester": claim_value}
    result = await executor.execute(view, _source(target), values, k_min=None)
    assert [row["id"] for row in result.rows] == [1, 3, 6]

    # The value travels as a bound parameter, never as SQL text: a quote in the
    # claim matches nothing instead of widening the filter.
    injected = validate_view_params(view, {}, {"requester": "x' OR '1'='1"})
    hostile = await executor.execute(view, _source(target), injected, k_min=None)
    assert hostile.rows == []


async def test_statement_timeout_stops_a_long_query(
    executor: ViewExecutor, target: MssqlTarget
) -> None:
    # A cross join of the catalog runs for minutes; WAITFOR is refused by the guard.
    slow = _view(
        name="slow",
        query=(
            "SELECT COUNT_BIG(*) AS c FROM sys.all_columns AS a "
            "CROSS JOIN sys.all_columns AS b CROSS JOIN sys.all_columns AS c"
        ),
    )
    source = _source(target, statement_timeout_ms=1_000)
    started = time.monotonic()
    with pytest.raises(ViewError, match="view query failed: TimeoutError"):
        await executor.execute(slow, source, {}, k_min=None)
    elapsed = time.monotonic() - started
    # The driver's query timeout fires, not the outer safety bound (timeout + 10 s).
    assert 0.9 <= elapsed < 8, f"timeout took {elapsed:.1f} s"

    # The timed-out connection was discarded; the source keeps working.
    assert await _order_count(executor, target) == _ORDER_COUNT


async def test_insert_is_refused_by_the_guard(executor: ViewExecutor, target: MssqlTarget) -> None:
    for query in (
        "INSERT INTO dbo.orders (id, department, requester, amount, ordered_on) "
        "VALUES (99, N'x', N'x', 1, '2026-01-01')",
        "SELECT * INTO dbo.orders_copy FROM dbo.orders",
        "WITH x AS (SELECT 1 AS id) INSERT INTO dbo.orders (id) SELECT id FROM x",
    ):
        with pytest.raises(ViewQueryRejectedError):
            await executor.execute(_view(query=query), _source(target), {}, k_min=None)
    assert await _order_count(executor, target) == _ORDER_COUNT


def test_insert_is_refused_by_the_read_only_login(target: MssqlTarget) -> None:
    """Even past the guard, the db_datareader login cannot write.

    Connects with the gateway's own connection settings, but issues the INSERT
    directly, as a manipulated catalog entry or a guard bug would.
    """
    import pytds  # type: ignore[import-untyped]  # noqa: PLC0415 - optional driver

    dsn = parse_mssql_dsn(target.dsn)
    conn = pytds.connect(
        dsn=dsn.host,
        port=dsn.port,
        database=dsn.database,
        user=dsn.user,
        password=target.password,
        login_timeout=10,
        timeout=10,
        autocommit=True,
        cafile=target.ca_file,
        validate_host=True,
        enc_login_only=False,
    )
    try:
        handle = getattr(conn, STATEMENT_HANDLE_METHOD)()
        with pytest.raises(pytds.Error) as refused:
            handle.execute(
                "INSERT INTO dbo.orders (id, department, requester, amount, ordered_on) "
                "VALUES (99, N'x', N'x', 1, '2026-01-01')"
            )
        # SQL Server error 229: "The INSERT permission was denied on the object 'orders'".
        assert "permission was denied" in str(refused.value).lower()
        handle.execute("SELECT COUNT(*) FROM dbo.orders")
        assert handle.fetchone()[0] == _ORDER_COUNT
    finally:
        conn.close()
