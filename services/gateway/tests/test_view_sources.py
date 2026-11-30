"""Data view sources of release 0.2: MS SQL, files, generic OData and Power BI (M7, C3, C9)."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from papaia_studio_gateway import odata, powerbi
from papaia_studio_gateway.allowlist import OutboundHostPolicy
from papaia_studio_gateway.controlplane import DataSourceConfig, ViewConfig
from papaia_studio_gateway.file_views import FileViewError, resolve_path
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sql import SqlDriverError
from papaia_studio_gateway.sql.mssql import STATEMENT_HANDLE_METHOD, parse_mssql_dsn
from papaia_studio_gateway.views import (
    ViewDeniedError,
    ViewError,
    ViewExecutor,
    ViewOutboundRefusedError,
    ViewPerson,
    ViewQueryRejectedError,
)

SECRETS = SecretResolver({"PAPAIA_STUDIO_SECRET_ERP": "pw"})


def _view(**values: Any) -> ViewConfig:
    values.setdefault("name", "v")
    values.setdefault("data_class", "internal")
    values.setdefault("source", "src")
    return ViewConfig.model_validate(values)


def _source(**values: Any) -> DataSourceConfig:
    values.setdefault("id", "src")
    return DataSourceConfig.model_validate(values)


# ------------------------------------------------------------------ MS SQL


class FakeCursor:
    def __init__(self, conn: FakeConnection) -> None:
        self.conn = conn
        self.description: list[tuple[str]] | None = None
        self._rows: list[tuple[Any, ...]] = []

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        self.conn.statements.append((sql, params))
        if self.conn.fail:
            raise RuntimeError("server gone")
        if sql.startswith("SELECT"):
            self.description = [("id",), ("region",)]
            self._rows = [(i, "north") for i in range(1, 6)]

    def fetchmany(self, n: int) -> list[tuple[Any, ...]]:
        return self._rows[:n]

    def close(self) -> None:
        pass


class FakeConnection:
    def __init__(self, kwargs: dict[str, Any]) -> None:
        self.kwargs = kwargs
        self.statements: list[tuple[str, Any]] = []
        self.rollbacks = 0
        self.closed = False
        self.fail = False

    def __getattr__(self, name: str) -> Any:
        # The driver's statement-handle method, looked up by name like the gateway does.
        if name == STATEMENT_HANDLE_METHOD:
            return lambda: FakeCursor(self)
        raise AttributeError(name)

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class FakeTds:
    def __init__(self) -> None:
        self.connections: list[FakeConnection] = []

    def connect(self, **kwargs: Any) -> FakeConnection:
        conn = FakeConnection(kwargs)
        self.connections.append(conn)
        return conn


def _mssql(**values: Any) -> DataSourceConfig:
    values.setdefault("kind", "mssql")
    values.setdefault("dsn_ref", "mssql://reader@erp.corp.example:1433/Sales?encrypt=on")
    values.setdefault("credential_ref", "env:PAPAIA_STUDIO_SECRET_ERP")
    return _source(**values)


async def test_mssql_reads_read_only_and_reuses_connections(tmp_path: Path) -> None:
    tds = FakeTds()
    ca = tmp_path / "ca.pem"
    ca.write_text("x")
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http, mssql_connect=tds.connect, mssql_ca_file=str(ca))
        view = _view(
            query="SELECT TOP 100 id, region FROM dbo.Orders WHERE region = :region",
            params={"region": {"type": "string"}},
            max_rows=3,
        )
        try:
            result = await executor.execute(view, _mssql(), {"region": "north"}, k_min=None)
            again = await executor.execute(view, _mssql(), {"region": "north"}, k_min=None)
        finally:
            await executor.close()
    assert [r["id"] for r in result.rows] == [1, 2, 3] and result.truncated
    assert again.rows == result.rows
    (conn,) = tds.connections  # pooled: one connection for both calls
    assert conn.kwargs["readonly"] is True and conn.kwargs["autocommit"] is False
    assert conn.kwargs["validate_host"] is True and conn.kwargs["cafile"] == str(ca)
    assert conn.kwargs["password"] == "pw" and conn.kwargs["user"] == "reader"
    # The host goes in `dsn`; python-tds warns (deprecated) on `server`.
    assert conn.kwargs["dsn"] == "erp.corp.example" and "server" not in conn.kwargs
    statements = [s for s, _ in conn.statements]
    assert statements[0] == "SET TRANSACTION ISOLATION LEVEL READ COMMITTED"
    assert statements[1].startswith("SET LOCK_TIMEOUT ")
    assert statements[2].endswith("WHERE region = %(region)s")
    assert conn.statements[2][1] == {"region": "north"}
    assert conn.rollbacks == 2
    assert conn.closed


async def test_mssql_refuses_writes_strict_and_user_context(tmp_path: Path) -> None:
    tds = FakeTds()
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http, mssql_connect=tds.connect, mssql_ca_file="ca")
        try:
            with pytest.raises(ViewQueryRejectedError):
                await executor.execute(_view(query="EXEC sp_who"), _mssql(), {}, k_min=None)
            strict = _mssql(dsn_ref="mssql://reader@erp.corp.example/Sales")
            with pytest.raises(ViewError, match="strict"):
                await executor.execute(_view(query="SELECT 1 AS x"), strict, {}, k_min=None)
            with pytest.raises(ViewError, match="PostgreSQL"):
                await executor.execute(
                    _view(query="SELECT 1 AS x"),
                    _mssql(identity="user_context"),
                    {},
                    k_min=None,
                )
        finally:
            await executor.close()
    assert not tds.connections


async def test_mssql_failure_discards_the_connection() -> None:
    tds = FakeTds()

    def connect(**kwargs: Any) -> FakeConnection:
        conn = tds.connect(**kwargs)
        conn.fail = True
        return conn

    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http, mssql_connect=connect, mssql_ca_file="ca")
        try:
            with pytest.raises(ViewError, match="RuntimeError"):
                await executor.execute(_view(query="SELECT id FROM t"), _mssql(), {}, k_min=None)
        finally:
            await executor.close()
    assert tds.connections[0].closed


@pytest.mark.parametrize(
    "dsn",
    [
        "postgres://reader@h/db",
        "mssql://reader:secret@h/db",
        "mssql://h/db",
        "mssql://reader@h/",
        "mssql://reader@h/db?encrypt=off",
        "mssql://reader@h/db?trust_server_certificate=true",
        "mssql://reader@h/db?foo=1",
    ],
)
def test_mssql_dsn_rules(dsn: str) -> None:
    with pytest.raises(SqlDriverError):
        parse_mssql_dsn(dsn)


def test_mssql_dsn_defaults() -> None:
    parsed = parse_mssql_dsn("mssql://reader@erp/Sales")
    assert (parsed.port, parsed.encrypt, parsed.database) == (1433, "strict", "Sales")


@pytest.mark.pairing
@pytest.mark.mssql
# python-tds checks the host name with pyOpenSSL's X509 accessors, which
# pyOpenSSL marks deprecated; the strict warning filter would turn that into a
# failed TLS handshake. Only these warnings, only from python-tds's TLS module.
@pytest.mark.filterwarnings("ignore::DeprecationWarning:pytds.tls")
async def test_mssql_against_a_real_server() -> None:
    """Pairing test against deploy's MS SQL test profile (``make test-pairing``, TS-11).

    The server certificate is validated like in production: the test profile's
    CA comes from ``PAPAIA_STUDIO_TEST_MSSQL_CA_FILE``
    (``deploy/compose/mssql/make-test-cert.sh``).
    """
    dsn = os.environ.get("PAPAIA_STUDIO_TEST_MSSQL_DSN")
    password = os.environ.get("PAPAIA_STUDIO_TEST_MSSQL_PASSWORD")
    if not dsn or not password:
        pytest.fail(
            "pairing test without its server: start `make mssql-test-up` and set "
            "PAPAIA_STUDIO_TEST_MSSQL_DSN and PAPAIA_STUDIO_TEST_MSSQL_PASSWORD"
        )
    secrets = SecretResolver({"PAPAIA_STUDIO_SECRET_MSSQL": password})
    source = _source(kind="mssql", dsn_ref=dsn, credential_ref="env:PAPAIA_STUDIO_SECRET_MSSQL")
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(
            secrets, http, mssql_ca_file=os.environ.get("PAPAIA_STUDIO_TEST_MSSQL_CA_FILE")
        )
        try:
            result = await executor.execute(
                _view(query="SELECT 1 AS one, :x AS echo", params={"x": {"type": "integer"}}),
                source,
                {"x": 7},
                k_min=None,
            )
        finally:
            await executor.close()
    assert result.rows == [{"one": 1, "echo": 7}]


# ------------------------------------------------------------------- files

DATEV = (
    '"EXTF";700;21;"Buchungsstapel";13;;;;;;;\r\n'
    "Konto;Gegenkonto;Umsatz;Mandant\r\n"
    "1200;8400;100,50;A\r\n"
    "1200;8400;20,00;A\r\n"
    "1300;8400;5,25;B\r\n"
)


@pytest.fixture
def drop(tmp_path: Path) -> Path:
    (tmp_path / "datev").mkdir()
    (tmp_path / "datev" / "export.csv").write_bytes(DATEV.encode("cp1252"))
    (tmp_path / "plain.csv").write_text("name,region\nAnna,north\nBen,south\n", encoding="utf-8")
    return tmp_path


def _datev_source() -> DataSourceConfig:
    return _source(
        kind="file",
        path="datev/export.csv",
        format="datev_extf",
        encoding="cp1252",
        delimiter=";",
        decimal=",",
    )


async def test_datev_file_view_with_filter_and_aggregate(drop: Path) -> None:
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http, file_sources_dir=drop)
        filtered = await executor.execute(
            _view(
                file_view={
                    "columns": ["Konto", "Umsatz"],
                    "filters": [{"column": "Mandant", "param": "client"}],
                },
                params={"client": {"type": "string"}},
            ),
            _datev_source(),
            {"client": "A"},
            k_min=None,
        )
        grouped = await executor.execute(
            _view(
                aggregating=True,
                file_view={
                    "columns": ["Konto"],
                    "group_by": ["Konto"],
                    "aggregates": [{"column": "Umsatz", "fn": "sum"}],
                },
            ),
            _datev_source(),
            {},
            k_min=2,
        )
    assert filtered.rows == [
        {"Konto": "1200", "Umsatz": "100,50"},
        {"Konto": "1200", "Umsatz": "20,00"},
    ]
    assert filtered.as_of is not None and filtered.as_of.tzinfo is not None
    # 1300 has one booking only: below k = 2 it is suppressed.
    assert len(grouped.rows) == 1
    assert grouped.rows[0]["Konto"] == "1200" and grouped.rows[0]["n"] == 2


def test_file_paths_cannot_leave_the_drop_folder(drop: Path) -> None:
    (drop / "link.csv").symlink_to("/etc/hosts")
    for bad in ("/etc/passwd", "../x.csv", "datev/../../x", "link.csv"):
        with pytest.raises(FileViewError):
            resolve_path(drop, bad)
    with pytest.raises(FileViewError):
        resolve_path(None, "plain.csv")
    assert resolve_path(drop, "plain.csv") == (drop / "plain.csv").resolve()


async def test_file_view_unknown_column(drop: Path) -> None:
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http, file_sources_dir=drop)
        with pytest.raises(ViewError):
            await executor.execute(
                _view(file_view={"columns": ["nope"]}),
                _source(kind="file", path="plain.csv"),
                {},
                k_min=None,
            )


# ------------------------------------------------------------------- OData


def test_odata_literals_and_filter() -> None:
    assert odata.literal("O'Brien", version="4") == "'O''Brien'"
    assert odata.literal(dt.date(2026, 1, 2), version="2") == "datetime'2026-01-02T00:00:00'"
    assert odata.literal(dt.date(2026, 1, 2), version="4") == "2026-01-02"
    assert odata.literal(True, version="4") == "true"
    assert odata.build_filter({"b": 1, "a": "x", "c": None}, version="4") == "a eq 'x' and b eq 1"
    with pytest.raises(odata.ODataError):
        odata.literal(float("nan"), version="4")
    with pytest.raises(odata.ODataError):
        odata.literal(dt.datetime(2026, 1, 1), version="4")
    for path in (
        "Orders?$expand=x",
        "/Orders/$batch",
        "//evil/Orders",
        "/Orders/../x",
        "DELETE /O",
    ):
        with pytest.raises(odata.ODataError):
            odata.check_entity_path(path)


@respx.mock
async def test_odata_v2_pages_and_person_token() -> None:
    base = "https://erp.corp.example/odata/v2/SalesService"
    first = respx.get(url__startswith=f"{base}/Orders?").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "d": {
                        "results": [{"__metadata": {}, "Id": 1}, {"Id": 2}],
                        "__next": f"{base}/Orders?$skiptoken=2",
                    }
                },
            ),
            httpx.Response(200, json={"d": {"results": [{"Id": 3}]}}),
        ]
    )
    source = _source(
        kind="rest",
        base_url=base,
        dialect="odata",
        odata_version="2",
        identity="user_token",
    )
    view = _view(query="/Orders", params={"Region": {"type": "string"}}, max_rows=10)
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http)
        result = await executor.execute(
            view, source, {"Region": "Nord"}, k_min=None, person=ViewPerson(token="person-at")
        )
    assert [r["Id"] for r in result.rows] == [1, 2, 3]
    assert "__metadata" not in result.rows[0]
    request = first.calls[0].request
    assert request.headers["authorization"] == "Bearer person-at"
    assert request.url.params["$filter"] == "Region eq 'Nord'"
    assert request.url.params["$top"] == "11"


@respx.mock
async def test_odata_next_link_cannot_leave_the_service() -> None:
    base = "https://erp.corp.example/odata"
    respx.get(url__startswith=f"{base}/Orders").mock(
        return_value=httpx.Response(
            200, json={"value": [{"Id": 1}], "@odata.nextLink": "https://evil.example/odata/x"}
        )
    )
    source = _source(kind="rest", base_url=base, dialect="odata")
    async with httpx.AsyncClient() as http:
        with pytest.raises(ViewError, match="origin"):
            await ViewExecutor(SECRETS, http).execute(
                _view(query="/Orders"), source, {}, k_min=None
            )


@respx.mock
async def test_person_token_refusal_is_a_denial() -> None:
    base = "https://erp.corp.example/odata"
    respx.get(url__startswith=base).mock(return_value=httpx.Response(403))
    source = _source(kind="rest", base_url=base, dialect="odata", identity="user_token")
    async with httpx.AsyncClient() as http:
        with pytest.raises(ViewDeniedError):
            await ViewExecutor(SECRETS, http).execute(
                _view(query="/Orders"), source, {}, k_min=None, person=ViewPerson(token="t")
            )


async def test_user_token_sources_need_a_person_and_allowed_host() -> None:
    source = _source(kind="rest", base_url="https://erp.corp.example/api", identity="user_token")
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http, outbound=OutboundHostPolicy(("*.other.example",)))
        with pytest.raises(ViewError):
            await executor.execute(_view(query="/x"), source, {}, k_min=None)
        with pytest.raises(ViewOutboundRefusedError):
            await executor.execute(
                _view(query="/x"), source, {}, k_min=None, person=ViewPerson(token="t")
            )
        with pytest.raises(ViewError, match="PostgreSQL"):
            await executor.execute(
                _view(query="/x"),
                _source(kind="rest", base_url="https://a.example", identity="user_context"),
                {},
                k_min=None,
            )


# ---------------------------------------------------------------- Power BI


def test_dax_rendering_escapes_and_refuses_free_text() -> None:
    view = _view(
        query=(
            "EVALUATE FILTER('Sales', 'Sales'[Region] = :region "
            "&& 'Sales'[Year] = :year) // :ignored in a comment\n"
            "ORDER BY [Amount] -- ':region' stays"
        ),
        params={
            "region": {"type": "string", "enum": ["Nord", 'Sü"d']},
            "year": {"type": "integer"},
            "ignored": {"type": "string"},
        },
    )
    dax = powerbi.render_dax(view, {"region": 'Sü"d', "year": 2026})
    assert '= "Sü""d"' in dax and "= 2026" in dax
    assert "// :ignored" in dax and "':region' stays" in dax
    free = _view(query="EVALUATE FILTER(T, T[x] = :x)", params={"x": {"type": "string"}})
    with pytest.raises(powerbi.PowerBiError, match="enumerated"):
        powerbi.render_dax(free, {"x": "a"})
    with pytest.raises(powerbi.PowerBiError, match="undeclared"):
        powerbi.render_dax(_view(query="EVALUATE :y"), {})
    assert powerbi.render_dax(free, {"x": None}).endswith("BLANK())")
    assert powerbi.dax_literal("d", dt.date(2026, 3, 4), enumerated=False) == "DATE(2026, 3, 4)"


@respx.mock
async def test_powerbi_runs_with_the_persons_token() -> None:
    route = respx.post("https://pbi.mock/v1.0/myorg/groups/ws-1/datasets/ds-1/executeQueries").mock(
        return_value=httpx.Response(
            200,
            json={"results": [{"tables": [{"rows": [{"Sales[Region]": "Nord", "[Total]": 5}]}]}]},
        )
    )
    source = _source(kind="powerbi", identity="user_token", dataset_id="ds-1", workspace_id="ws-1")
    view = _view(query="EVALUATE SUMMARIZE(Sales, Sales[Region])")
    async with httpx.AsyncClient() as http:
        executor = ViewExecutor(SECRETS, http, powerbi_base_url="https://pbi.mock")
        result = await executor.execute(view, source, {}, k_min=None, person=ViewPerson(token="t"))
        with pytest.raises(ViewError):
            # Power BI never runs as the platform: a service identity is refused.
            await executor.execute(view, _source(kind="powerbi", dataset_id="ds-1"), {}, k_min=None)
    assert result.rows == [{"Sales[Region]": "Nord", "[Total]": 5}]
    sent = route.calls[0].request
    assert sent.headers["authorization"] == "Bearer t"
    assert b"EVALUATE SUMMARIZE" in sent.content


@respx.mock
async def test_powerbi_refusal_is_a_denial() -> None:
    respx.post(url__startswith="https://pbi.mock/").mock(return_value=httpx.Response(401))
    source = _source(kind="powerbi", identity="user_token", dataset_id="ds-1")
    async with httpx.AsyncClient() as http:
        with pytest.raises(ViewDeniedError):
            await ViewExecutor(SECRETS, http, powerbi_base_url="https://pbi.mock").execute(
                _view(query="EVALUATE T"), source, {}, k_min=None, person=ViewPerson(token="t")
            )
