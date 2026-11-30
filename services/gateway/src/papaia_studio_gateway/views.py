"""Data views executor (ADR-0006, ADR-0039, spec sections 5.2 and 6.2).

A data view is an administrator-curated, parameterised, read-only query with a
fixed result shape. Apps can only pick the view and supply declared
parameters; they never send query text.

**SQL views** (``postgres``, ``mssql``) run through a driver per source
(:mod:`papaia_studio_gateway.sql`): the statement guard refuses anything but
one read-only query before every run, parameters are bound by the driver,
never formatted into the text, and at most ``max_rows + 1`` rows are read.
Operators should still connect with a login that has only read rights on the
objects the view needs.

**REST views** issue a ``GET`` to a path below the source's base URL with the
parameters as query string; ``dialect: odata`` reads an OData entity set
(:mod:`papaia_studio_gateway.odata`). **File views** read a CSV or DATEV file
from the drop folder (:mod:`papaia_studio_gateway.file_views`). **Power BI
views** run a DAX query against one dataset (:mod:`papaia_studio_gateway.powerbi`).

**Identity** (S5). ``service`` sources use the platform's own credential;
``user_context`` sources (PostgreSQL) receive the person for row-level
security; ``user_token`` sources (REST, OData, Power BI) receive the person's
exchanged token. The executor refuses a view whose source asks for a person
when the call does not carry one, so a source configured for the person's
rights never silently falls back to the platform's.

**Aggregation.** For aggregating views (and whenever the policy decision
carries ``aggregate_min_k``), every row must carry a group size in
``k_column``; rows whose group is smaller than ``k`` are suppressed. A view
without that column fails closed. Complementary disclosure (subtracting two
overlapping aggregates) is out of scope of the gateway and must be prevented
by view design; see docs/security/threat-model.md.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import math
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from papaia_studio_gateway import odata, powerbi
from papaia_studio_gateway.allowlist import OutboundHostPolicy, OutboundRefusedError, dsn_host
from papaia_studio_gateway.controlplane import DataSourceConfig, ViewConfig, ViewParamSpec
from papaia_studio_gateway.file_views import FileViewError, read_file_view
from papaia_studio_gateway.outbound import ResponseTooLargeError, capped_request
from papaia_studio_gateway.secrets import SecretResolutionError, SecretResolver
from papaia_studio_gateway.sql import (
    Dialect,
    RlsBypassError,
    SqlDriver,
    SqlDriverError,
    SqlGuardError,
    UserContext,
    compile_view,
)
from papaia_studio_gateway.sql.mssql import MssqlDriver, parse_mssql_dsn
from papaia_studio_gateway.sql.postgres import PoolFactory, PostgresDriver, default_pool_factory

__all__ = [
    "PoolFactory",
    "ViewDeniedError",
    "ViewError",
    "ViewExecutor",
    "ViewParamError",
    "ViewPerson",
    "ViewQueryRejectedError",
    "ViewResult",
    "ViewRlsBypassError",
    "enforce_k_min",
    "json_value",
    "validate_view_params",
]


class ViewError(RuntimeError):
    """The view is misconfigured or its source failed (reported as unavailable)."""


class ViewQueryRejectedError(ViewError):
    """The statement guard refused the view's SQL (``view_query_rejected``).

    The control plane applies the same guard when the view is saved, so this
    should never happen; when it does, the catalog was changed past validation.
    """

    def __init__(self, construct: str) -> None:
        super().__init__(f"view query rejected: {construct}")
        self.construct = construct


class ViewRlsBypassError(ViewError):
    """A ``user_context`` source logs in with a role that bypasses row-level security."""


class ViewDeniedError(ViewError):
    """The source refused the person's token (``downstream_denied``)."""


class ViewOutboundRefusedError(ViewError):
    """The source's host is outside ``PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS``."""


@dataclass(frozen=True, slots=True)
class ViewPerson:
    """What a person-bound source receives: the RLS context or an exchanged token."""

    user_context: UserContext | None = None
    token: str | None = None


class ViewParamError(ValueError):
    """The app supplied parameters the view does not accept."""


def json_value(value: Any) -> Any:  # noqa: PLR0911 - one return per type
    """Convert a database value into JSON (decimals as strings to keep precision)."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        # JSON has no NaN or infinity; the strict encoder would fail later.
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return base64.b64encode(bytes(value)).decode("ascii")

    if isinstance(value, list | tuple):
        return [json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    return str(value)


def _check_param(name: str, spec: ViewParamSpec, value: Any) -> Any:
    if spec.type == "string":
        ok = isinstance(value, str) and len(value) <= spec.max_length
    elif spec.type == "integer":
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif spec.type == "number":
        ok = isinstance(value, int | float) and not isinstance(value, bool)
    elif spec.type == "boolean":
        ok = isinstance(value, bool)
    else:
        ok = isinstance(value, str)
        if ok:
            try:
                value = dt.date.fromisoformat(value)
            except ValueError:
                ok = False
    if not ok:
        raise ViewParamError(f"parameter {name} has the wrong type")
    if spec.enum is not None and value not in spec.enum:
        raise ViewParamError(f"parameter {name} is not one of the allowed values")
    return value


def validate_view_params(
    view: ViewConfig, supplied: Mapping[str, Any], bound: Mapping[str, Any]
) -> dict[str, Any]:
    """Merge app parameters with manifest bindings and validate against the view.

    ``bound`` holds values fixed by the manifest (``from_claim`` resolved to the
    caller's claim, or a constant). They win over app input; the policy already
    denied calls in which the app tried to supply a different value.
    """
    unknown = set(supplied) - set(view.params)
    if unknown:
        raise ViewParamError("unknown view parameter")
    merged = {**supplied, **bound}
    unknown_bound = set(merged) - set(view.params)
    if unknown_bound:
        raise ViewError("manifest binds a parameter the view does not declare")
    result: dict[str, Any] = {}
    for name, spec in view.params.items():
        if name not in merged or merged[name] is None:
            if spec.required:
                raise ViewParamError(f"parameter {name} is required")
            result[name] = None
            continue
        result[name] = _check_param(name, spec, merged[name])
    return result


def enforce_k_min(rows: list[dict[str, Any]], *, k: int, k_column: str) -> list[dict[str, Any]]:
    """Drop rows whose group size is below ``k``; fail closed without a count column."""
    kept = []
    for row in rows:
        count = row.get(k_column)
        if isinstance(count, str):
            try:
                count = int(count)
            except ValueError:
                count = None
        if not isinstance(count, int) or isinstance(count, bool):
            raise ViewError("aggregating view row lacks a group size")
        if count >= k:
            kept.append(row)
    return kept


class ViewResult:
    """Rows, column names, truncation flag and (file views) the data's age."""

    __slots__ = ("as_of", "columns", "rows", "truncated")

    def __init__(
        self,
        columns: list[str],
        rows: list[dict[str, Any]],
        truncated: bool,
        as_of: dt.datetime | None = None,
    ) -> None:
        self.columns = columns
        self.rows = rows
        self.truncated = truncated
        self.as_of = as_of

    def to_json(self) -> dict[str, Any]:
        """Wire form for the app."""
        return {"columns": self.columns, "rows": self.rows, "truncated": self.truncated}


class ViewExecutor:
    """Runs data views against their sources."""

    def __init__(
        self,
        secrets: SecretResolver,
        http: httpx.AsyncClient,
        *,
        pool_factory: PoolFactory = default_pool_factory,
        outbound: OutboundHostPolicy | None = None,
        file_sources_dir: Path | None = None,
        mssql_connect: Callable[..., Any] | None = None,
        mssql_ca_file: str | None = None,
        powerbi_base_url: str = powerbi.DEFAULT_BASE_URL,
    ) -> None:
        self._secrets = secrets
        self._http = http
        self._pool_factory = pool_factory
        self._outbound = outbound or OutboundHostPolicy()
        self._file_dir = file_sources_dir
        self._mssql_connect = mssql_connect
        self._mssql_ca_file = mssql_ca_file
        self._powerbi_base = powerbi_base_url
        self._drivers: dict[tuple[str, str], SqlDriver] = {}

    async def close(self) -> None:
        """Close all source drivers."""
        drivers, self._drivers = self._drivers, {}
        for driver in drivers.values():
            await driver.close()

    def _check_host(self, host: str | None) -> None:
        try:
            self._outbound.check_host(host)
        except OutboundRefusedError as exc:
            raise ViewOutboundRefusedError(str(exc)) from exc

    def _check_url(self, url: str) -> None:
        try:
            self._outbound.check_url(url)
        except OutboundRefusedError as exc:
            raise ViewOutboundRefusedError(str(exc)) from exc

    async def _driver(self, source: DataSourceConfig) -> SqlDriver:
        if source.dsn_ref is None:
            raise ViewError(f"{source.kind} data source has no DSN reference")
        reference = source.dsn_ref
        try:
            dsn = (
                reference if reference.startswith("mssql://") else self._secrets.resolve(reference)
            )
            credential = (
                self._secrets.resolve(source.credential_ref) if source.credential_ref else ""
            )
            host = parse_mssql_dsn(dsn).host if source.kind == "mssql" else dsn_host(dsn)
        except SqlDriverError as exc:
            raise ViewError(str(exc)) from exc
        self._check_host(host)
        # A rotated credential or DSN gets a new driver; the old one is closed
        # so connections with the revoked credential go away.
        material = "\x00".join((source.kind, source.identity, dsn, credential))
        key = (source.id, hashlib.sha256(material.encode("utf-8")).hexdigest())
        driver = self._drivers.get(key)
        if driver is None:
            for old_key in [k for k in self._drivers if k[0] == source.id]:
                await self._drivers.pop(old_key).close()
            driver = (
                MssqlDriver(connect=self._mssql_connect, ca_file=self._mssql_ca_file)
                if source.kind == "mssql"
                else PostgresDriver(pool_factory=self._pool_factory)
            )
            try:
                await driver.open(source, self._secrets)
            except RlsBypassError as exc:
                raise ViewRlsBypassError(str(exc)) from exc
            except SqlDriverError as exc:
                raise ViewError(str(exc)) from exc
            self._drivers[key] = driver
        return driver

    async def execute(
        self,
        view: ViewConfig,
        source: DataSourceConfig,
        params: dict[str, Any],
        *,
        k_min: int | None,
        person: ViewPerson | None = None,
    ) -> ViewResult:
        """Execute ``view`` with validated ``params`` (and the person, if the source needs one)."""
        person = person or ViewPerson()
        _check_identity(source, person)
        as_of: dt.datetime | None = None
        if source.kind in {"postgres", "mssql"}:
            columns, rows, truncated = await self._run_sql(view, source, params, person)
        elif source.kind == "file":
            columns, rows, truncated, as_of = await self._run_file(view, source, params)
        elif source.kind == "powerbi":
            columns, rows, truncated = await self._run_powerbi(view, source, params, person)
        elif source.dialect == "odata":
            columns, rows, truncated = await self._run_odata(view, source, params, person)
        else:
            columns, rows, truncated = await self._run_rest(view, source, params, person)
        if view.columns:
            missing = [c for c in view.columns if c not in columns]
            if missing:
                raise ViewError("view result lacks declared columns")
            columns = list(view.columns)
            rows = [{c: row.get(c) for c in columns} for row in rows]
        if view.aggregating and k_min is None:
            raise ViewError("aggregating view executed without a k minimum")
        if k_min is not None:
            rows = enforce_k_min(rows, k=k_min, k_column=view.k_column)
        return ViewResult(columns, rows, truncated, as_of)

    async def _run_sql(
        self,
        view: ViewConfig,
        source: DataSourceConfig,
        params: dict[str, Any],
        person: ViewPerson,
    ) -> tuple[list[str], list[dict[str, Any]], bool]:
        dialect: Dialect = "mssql" if source.kind == "mssql" else "postgres"
        try:
            # The query text is administrator configuration from the policy
            # bundle, never app input; app input only travels as bound values.
            query = compile_view(view.query, params, dialect)
        except SqlGuardError as exc:
            raise ViewQueryRejectedError(exc.construct) from exc
        driver = await self._driver(source)
        try:
            result = await driver.fetch(
                query,
                timeout_ms=source.statement_timeout_ms,
                max_rows=view.max_rows,
                user_context=person.user_context if source.identity == "user_context" else None,
            )
        except RlsBypassError as exc:
            raise ViewRlsBypassError(str(exc)) from exc
        except SqlDriverError as exc:
            raise ViewError(str(exc)) from exc
        names = list(result.columns)
        rows = [
            {name: json_value(value) for name, value in zip(names, row, strict=True)}
            for row in result.rows
        ]
        return names, rows, result.truncated

    async def _run_file(
        self, view: ViewConfig, source: DataSourceConfig, params: dict[str, Any]
    ) -> tuple[list[str], list[dict[str, Any]], bool, dt.datetime]:
        if view.file_view is None:
            raise ViewError("file view has no definition")
        try:
            result = await read_file_view(
                self._file_dir, source, view.file_view, params, max_rows=view.max_rows
            )
        except FileViewError as exc:
            raise ViewError(str(exc)) from exc
        return result.columns, result.rows, result.truncated, result.as_of

    def _auth_header(self, source: DataSourceConfig, person: ViewPerson) -> dict[str, str]:
        if source.identity == "user_token":
            if person.token is None:  # pragma: no cover - _check_identity refuses first
                raise ViewError("source needs the person's token")
            return {"Authorization": f"Bearer {person.token}"}
        if source.credential_ref is not None:
            return {"Authorization": f"Bearer {self._secrets.resolve(source.credential_ref)}"}
        return {}

    async def _get_json(
        self, url: str, *, headers: dict[str, str], params: Any, timeout_s: float
    ) -> Any:
        self._check_url(url)
        try:
            response = await capped_request(
                self._http,
                "GET",
                url,
                params=params,
                headers={"Accept": "application/json", **headers},
                timeout=timeout_s,
                follow_redirects=False,
            )
        except ResponseTooLargeError as exc:
            raise ViewError("view answer is too large") from exc
        except httpx.HTTPError as exc:
            raise ViewError(f"view source failed: {type(exc).__name__}") from exc
        if response.status_code in {401, 403}:
            raise ViewDeniedError("the source refused the request")
        if response.status_code != 200:  # noqa: PLR2004
            raise ViewError(f"view source answered {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise ViewError("view source answered with invalid JSON") from exc

    async def _run_rest(
        self,
        view: ViewConfig,
        source: DataSourceConfig,
        params: dict[str, Any],
        person: ViewPerson,
    ) -> tuple[list[str], list[dict[str, Any]], bool]:
        if source.base_url is None:
            raise ViewError("rest data source has no base URL")
        path = view.query
        if not path.startswith("/") or path.startswith("//") or "\\" in path or ".." in path:
            raise ViewError("rest view path must be an absolute path below the base URL")
        url = source.base_url.rstrip("/") + path
        query = {k: json_value(v) for k, v in params.items() if v is not None}
        data = await self._get_json(
            url,
            headers=self._auth_header(source, person),
            params={k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in query.items()},
            timeout_s=source.statement_timeout_ms / 1000,
        )
        for part in (view.rows_path or "").split("."):
            if not part:
                continue
            if not isinstance(data, dict) or part not in data:
                raise ViewError("rest view answer lacks the rows path")
            data = data[part]
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ViewError("rest view answer is not a list of objects")
        truncated = len(data) > view.max_rows
        rows = [{str(k): json_value(v) for k, v in r.items()} for r in data[: view.max_rows]]
        columns = sorted({k for r in rows for k in r})
        return columns, rows, truncated

    async def _run_odata(
        self,
        view: ViewConfig,
        source: DataSourceConfig,
        params: dict[str, Any],
        person: ViewPerson,
    ) -> tuple[list[str], list[dict[str, Any]], bool]:
        if source.base_url is None:
            raise ViewError("odata data source has no base URL")
        try:
            path = odata.check_entity_path(view.query)
            first = (
                source.base_url.rstrip("/")
                + path
                + "?"
                + odata.query_string(
                    view.columns,
                    params,
                    top=view.max_rows + 1,
                    version=source.odata_version,
                )
            )
        except odata.ODataError as exc:
            raise ViewError(str(exc)) from exc
        headers = self._auth_header(source, person)
        collected: list[dict[str, Any]] = []
        url: str | None = first
        for _ in range(odata.MAX_PAGES):
            if url is None or len(collected) > view.max_rows:
                break
            document = await self._get_json(
                url, headers=headers, params=None, timeout_s=source.statement_timeout_ms / 1000
            )
            try:
                collected.extend(odata.rows_of(document))
                url = odata.next_link(document, base_url=source.base_url)
            except odata.ODataError as exc:
                raise ViewError(str(exc)) from exc
        truncated = len(collected) > view.max_rows or url is not None
        rows = [{k: json_value(v) for k, v in r.items()} for r in collected[: view.max_rows]]
        columns = list(view.columns) or sorted({k for r in rows for k in r})
        return columns, rows, truncated

    async def _run_powerbi(
        self,
        view: ViewConfig,
        source: DataSourceConfig,
        params: dict[str, Any],
        person: ViewPerson,
    ) -> tuple[list[str], list[dict[str, Any]], bool]:
        if source.dataset_id is None:
            raise ViewError("power bi data source has no dataset")
        if person.token is None:  # pragma: no cover - _check_identity refuses first
            raise ViewError("power bi needs the person's token")
        try:
            dax = powerbi.render_dax(view, params)
        except powerbi.PowerBiError as exc:
            raise ViewError(str(exc)) from exc
        url = powerbi.endpoint(
            source.base_url or self._powerbi_base, source.dataset_id, source.workspace_id
        )
        self._check_url(url)
        try:
            response = await capped_request(
                self._http,
                "POST",
                url,
                json={
                    "queries": [{"query": dax}],
                    "serializerSettings": {"includeNulls": True},
                },
                headers={"Authorization": f"Bearer {person.token}", "Accept": "application/json"},
                timeout=source.statement_timeout_ms / 1000,
                follow_redirects=False,
            )
        except ResponseTooLargeError as exc:
            raise ViewError("power bi answer is too large") from exc
        except httpx.HTTPError as exc:
            raise ViewError(f"power bi failed: {type(exc).__name__}") from exc
        if response.status_code in {401, 403}:
            raise ViewDeniedError("power bi refused the person's token")
        if response.status_code != 200:  # noqa: PLR2004
            raise ViewError(f"power bi answered {response.status_code}")
        try:
            data = powerbi.rows_of(response.json())
        except (ValueError, powerbi.PowerBiError) as exc:
            raise ViewError(str(exc)) from exc
        truncated = len(data) > view.max_rows
        rows = [{k: json_value(v) for k, v in r.items()} for r in data[: view.max_rows]]
        columns: list[str] = []
        for row in rows:
            columns.extend(k for k in row if k not in columns)
        return columns, rows, truncated


def _check_identity(source: DataSourceConfig, person: ViewPerson) -> None:
    """Refuse identity modes the source kind cannot honour, and calls without a person."""
    if source.identity == "user_context":
        if source.kind != "postgres":
            raise ViewError("user_context is only supported for PostgreSQL sources")
        if person.user_context is None:
            raise ViewError("source needs the person's context")
    elif source.identity == "user_token":
        if source.kind not in {"rest", "powerbi"}:
            raise ViewError("user_token is only supported for REST, OData and Power BI sources")
        if person.token is None:
            raise ViewError("source needs the person's token")
    elif source.kind == "powerbi":
        # The dataset's row-level security must see the person (C9).
        raise ViewError("power bi sources need identity user_token")


__all__ += ["SecretResolutionError", "ViewOutboundRefusedError"]
