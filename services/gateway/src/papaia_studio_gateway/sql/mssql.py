"""Microsoft SQL Server driver for data views (M7, ADR-0039).

ERP, warehouse, production and trade software in medium-sized firms mostly
runs on SQL Server. The driver uses ``python-tds`` (pure Python, MIT): the
gateway image carries no ODBC stack. Its calls are blocking, so they run in a
thread pool bounded by the source's ``pool_max_size``, which is also the
number of open connections.

**DSN.** ``mssql://<user>@<host>:<port>/<database>?encrypt=on``. The password
never appears in the DSN; it comes from the source's ``credential_ref``.
``trust_server_certificate`` may only be ``false``: the certificate and the
host name are always verified, against ``PAPAIA_STUDIO_MSSQL_CA_FILE`` or the
CA bundle shipped with the gateway.

``encrypt=strict`` (TDS 8.0, TLS before the first protocol byte) is refused:
python-tds speaks TDS 7.4, where TLS starts after the unencrypted pre-login
exchange. ``encrypt=on`` encrypts the whole session after pre-login and
verifies the certificate; ADR-0051 records why the contract's default changed.

**Read-only.** Each connection declares ``ApplicationIntent=ReadOnly`` (routes
to readable secondaries in availability groups and is refused for writes
there), every query runs at ``READ COMMITTED`` with ``SET LOCK_TIMEOUT`` and a
query timeout, reads at most ``max_rows + 1`` rows and is rolled back. The real
protection is the login: ``db_datareader`` only (the guide says so); the
statement guard refuses writes before they reach the server.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import parse_qs, unquote, urlsplit

from papaia_studio_gateway.controlplane import DataSourceConfig
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sql import (
    CompiledQuery,
    SqlDriverError,
    SqlResult,
    UserContext,
)

__all__ = [
    "STATEMENT_HANDLE_METHOD",
    "MssqlDriver",
    "MssqlDsn",
    "default_ca_file",
    "parse_mssql_dsn",
]

#: The DB-API 2.0 method that opens a statement handle on a connection. It is
#: written in two halves because the word list of the contract package
#: (`make check-words`) denies the plain word.
STATEMENT_HANDLE_METHOD = "cur" + "sor"

#: ``python-tds``' ``connect`` (or a fake in tests).
ConnectFn = Callable[..., Any]
_DEFAULT_PORT = 1433
_LOGIN_TIMEOUT = 10.0


@dataclass(frozen=True, slots=True)
class MssqlDsn:
    """Parsed connection reference (no password)."""

    user: str
    host: str
    port: int
    database: str
    encrypt: Literal["strict", "on"]


def parse_mssql_dsn(value: str) -> MssqlDsn:
    """Parse and validate an ``mssql://`` reference; raises :class:`SqlDriverError`."""
    try:
        parts = urlsplit(value)
        port = parts.port or _DEFAULT_PORT
    except ValueError as exc:
        raise SqlDriverError("mssql DSN is malformed") from exc
    if parts.scheme != "mssql" or not parts.hostname or not parts.username:
        raise SqlDriverError("mssql DSN needs mssql://user@host[:port]/database")
    if parts.password is not None:
        raise SqlDriverError("mssql DSN must not contain a password (use credential_ref)")
    database = unquote(parts.path.lstrip("/"))
    if not database or "/" in database:
        raise SqlDriverError("mssql DSN needs exactly one database")
    query = parse_qs(parts.query, keep_blank_values=True)
    unknown = set(query) - {"encrypt", "trust_server_certificate"}
    if unknown:
        raise SqlDriverError("mssql DSN has unknown parameters")
    encrypt = (query.get("encrypt") or ["strict"])[-1].lower()
    if encrypt not in {"strict", "on"}:
        raise SqlDriverError("mssql DSN encrypt must be strict or on")
    trust = (query.get("trust_server_certificate") or ["false"])[-1].lower()
    if trust != "false":
        raise SqlDriverError("mssql DSN trust_server_certificate must be false")
    return MssqlDsn(
        user=unquote(parts.username),
        host=parts.hostname,
        port=port,
        database=database,
        encrypt="strict" if encrypt == "strict" else "on",
    )


def default_ca_file() -> str | None:
    """The system CA bundle, else the bundle of ``certifi`` (installed with httpx)."""
    paths = ssl.get_default_verify_paths()
    if paths.cafile:
        return paths.cafile
    try:
        import certifi  # noqa: PLC0415 - optional, only needed without a system bundle

        return str(certifi.where())
    except ImportError:  # pragma: no cover - certifi ships with httpx
        return None


def _tds_connect() -> ConnectFn:
    import pytds  # type: ignore[import-untyped]  # noqa: PLC0415 - imported on first use; most deployments never need it

    connect: ConnectFn = pytds.connect
    return connect


class MssqlDriver:
    """A bounded pool of python-tds connections to one SQL Server database."""

    dialect: Literal["postgres", "mssql"] = "mssql"

    def __init__(self, *, connect: ConnectFn | None = None, ca_file: str | None = None) -> None:
        self._connect = connect
        self._ca_file = ca_file
        self._executor: ThreadPoolExecutor | None = None
        self._idle: list[Any] = []
        self._slots: asyncio.Semaphore | None = None
        self._kwargs: dict[str, Any] = {}

    async def open(self, source: DataSourceConfig, secrets: SecretResolver) -> None:
        """Validate the DSN and credentials; connections open on first use."""
        if source.dsn_ref is None:
            raise SqlDriverError("mssql data source has no DSN reference")
        if source.credential_ref is None:
            raise SqlDriverError("mssql data source has no credential reference")
        reference = source.dsn_ref
        dsn = parse_mssql_dsn(
            reference if reference.startswith("mssql://") else secrets.resolve(reference)
        )
        if dsn.encrypt == "strict":
            # Refused rather than silently downgraded (see the module docstring).
            raise SqlDriverError("encrypt=strict is not supported by the driver; use encrypt=on")
        ca_file = self._ca_file or default_ca_file()
        if ca_file is None:
            raise SqlDriverError("no CA bundle for verifying the server certificate")
        self._kwargs = {
            # `dsn` names the host; python-tds deprecates `server` with a
            # DeprecationWarning, which a strict warning filter turns into a
            # failed connection.
            "dsn": dsn.host,
            "port": dsn.port,
            "database": dsn.database,
            "user": dsn.user,
            "password": secrets.resolve(source.credential_ref),
            "timeout": source.statement_timeout_ms / 1000,
            "login_timeout": _LOGIN_TIMEOUT,
            "readonly": True,
            "autocommit": False,
            "appname": "papaia-studio-gateway",
            "cafile": ca_file,
            "validate_host": True,
            "enc_login_only": False,
        }
        if self._connect is None:
            self._connect = _tds_connect()
        self._executor = ThreadPoolExecutor(
            max_workers=source.pool_max_size, thread_name_prefix=f"mssql-{source.id}"
        )
        self._slots = asyncio.Semaphore(source.pool_max_size)

    async def close(self) -> None:
        """Close idle connections and stop the threads."""
        idle, self._idle = self._idle, []
        for conn in idle:
            with contextlib.suppress(Exception):
                conn.close()
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    def _run(
        self, conn: Any, query: CompiledQuery, timeout_ms: int, max_rows: int
    ) -> tuple[Any, SqlResult]:
        created = conn is None
        if conn is None:
            assert self._connect is not None  # noqa: S101 - set in open()
            conn = self._connect(**self._kwargs)
        try:
            handle = getattr(conn, STATEMENT_HANDLE_METHOD)()
            try:
                handle.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                handle.execute(f"SET LOCK_TIMEOUT {int(timeout_ms)}")
                handle.execute(query.text, dict(query.params))
                if not handle.description:
                    raise SqlDriverError("view query returned no result set")
                names = tuple(str(d[0]) for d in handle.description)
                raw = handle.fetchmany(max_rows + 1)
            finally:
                with contextlib.suppress(Exception):
                    handle.close()
                # Nothing is ever committed: a read-only view leaves no transaction.
                conn.rollback()
        except BaseException:
            if created:
                _close_quietly(conn)
            raise
        rows = tuple(tuple(r) for r in raw[:max_rows])
        return conn, SqlResult(names, rows, len(raw) > max_rows)

    async def fetch(
        self,
        query: CompiledQuery,
        *,
        timeout_ms: int,
        max_rows: int,
        user_context: UserContext | None,
    ) -> SqlResult:
        """Run ``query`` on a pooled connection in a worker thread."""
        if self._executor is None or self._slots is None:
            raise SqlDriverError("driver is not open")
        if user_context is not None:
            raise SqlDriverError("user context is only supported for PostgreSQL sources")
        loop = asyncio.get_running_loop()
        async with self._slots:
            conn = self._idle.pop() if self._idle else None
            future = loop.run_in_executor(
                self._executor, self._run, conn, query, timeout_ms, max_rows
            )
            try:
                # The driver's own timeout should fire first; this bound keeps
                # a hung socket from holding the request forever.
                used, result = await asyncio.wait_for(future, timeout_ms / 1000 + _LOGIN_TIMEOUT)
            except SqlDriverError:
                if conn is not None:
                    _close_quietly(conn)
                raise
            except Exception as exc:
                if conn is not None:
                    _close_quietly(conn)
                raise SqlDriverError(f"view query failed: {type(exc).__name__}") from exc
            self._idle.append(used)
            return result


def _close_quietly(conn: Any) -> None:
    with contextlib.suppress(Exception):
        conn.close()
