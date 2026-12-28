"""Audit rows of the gateway in ``papaia.audit/1``, written through the kit's writer.

The gateway is the calling side (``role: caller``) of every write, send and
delete an app makes, and it records every refused call into a connection
(governance GV-01, STU-05, PLT-19). One row per call: who (``sub``), as which
client (``azp``), what (``catalog_id``, ``operation``, ``effect``), the outcome
(``result``, ``error_code``) and the request's correlation id, which the target
server writes into its own row. Never a token, an argument value, a title or
a display name.

Rows go into the outbox of the gateway's database (``gateway.audit_outbox``,
kit ``AsyncAuditWriter``), right after the target answered and before the
gateway answers the app; the effect happens in the target, so it cannot share
the transaction (the residual risk named for ``FileAuditWriter``). A delivery
loop sends the outbox to ``papaia-audit`` over mutual TLS with the audit client
certificate the core issues for the source ``papaia-studio`` from the ingest CA
of papaia-audit (``AuditClientTransport``, ``PAPAIA_STUDIO_AUDIT_CLIENT_DIR``);
papaia-audit takes no certificate of the platform PKI. Without a usable
certificate the rows wait in the outbox; the module keeps working. Without a
database (development) rows are validated and kept in memory.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, Protocol
from urllib.parse import urlsplit

import psycopg
from papaia_kit.audit import AUDIT_FORMAT, AuditEventError
from papaia_kit.audit.outbox import OutboxStatus, prepare_row
from papaia_kit.audit.transport import AsyncIngestTransport, HttpsIngestTransport, IngestError
from papaia_kit.audit.writer import AsyncAuditWriter
from psycopg_pool import AsyncConnectionPool

__all__ = [
    "AUDIT_CLIENT_FILES",
    "AUDIT_SOURCE",
    "CLIENT_MISSING",
    "CLIENT_UNUSABLE",
    "OUTBOX_MIGRATION",
    "WRITER",
    "AuditClientTransport",
    "AuditRecorder",
    "AuditTarget",
    "Effect",
    "MemoryAuditRecorder",
    "PostgresAuditRecorder",
    "Result",
    "frame_event",
    "object_ref",
    "operation_event",
    "record_quietly",
    "safe_catalog_id",
    "safe_operation",
]

_LOG = logging.getLogger(__name__)

#: The module's audit source at papaia-audit: the common name of the client
#: certificate the core issues for it. papaia-audit takes the source from that
#: certificate and stores a row only when the part of its writer before the first
#: "/" is the same source.
AUDIT_SOURCE: Final = "papaia-studio"
#: ``writer`` of every row: source ``papaia-studio``, component ``gateway``.
WRITER = f"{AUDIT_SOURCE}/gateway"
#: The copy of the folder the core writes for the source
#: (``infra/audit/clients/papaia-studio``): the client certificate and key of the
#: ingest CA, and that CA, against which the server is checked.
AUDIT_CLIENT_FILES: Final = ("ca.crt", "client.crt", "client.key")
#: The detail of a delivery that cannot open TLS for want of these files
#: (``IngestError`` "tls"); the kit's writer logs it at every attempt.
CLIENT_MISSING: Final = "audit_client_missing"
CLIENT_UNUSABLE: Final = "audit_client_unusable"
#: The state of a transport that has not looked at its folder yet.
_UNCHECKED: Final = "unchecked"

Effect = Literal["read", "write", "send", "delete"]
Result = Literal["allowed", "denied", "error"]

#: The kit's outbox tables in the gateway's own schema (gateway migration 8), written
#: out: a released migration never changes. The kit's ``outbox_ddl`` also lists the
#: tables of the quarantine since kit 0.4, which only a writer with the option
#: ``source`` needs. The gateway's writer does not set it (a refused row holds the
#: outbox, as before); setting it needs a new migration with both tables.
OUTBOX_MIGRATION: Final = (
    "CREATE TABLE IF NOT EXISTS gateway.audit_outbox_state ("
    " id smallint PRIMARY KEY CHECK (id = 1),"
    " last_source_seq bigint NOT NULL CHECK (last_source_seq >= 0));\n"
    "INSERT INTO gateway.audit_outbox_state (id, last_source_seq) VALUES (1, 0)"
    " ON CONFLICT (id) DO NOTHING;\n"
    "CREATE TABLE IF NOT EXISTS gateway.audit_outbox ("
    " source_seq bigint PRIMARY KEY CHECK (source_seq >= 1),"
    " created_at text NOT NULL, body text NOT NULL)"
)

_CATALOG = re.compile(r"[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*)*")
_OPERATION = re.compile(r"[a-z][a-z0-9_]*")
_OBJECT_TYPE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_OBJECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}")


def safe_operation(name: str) -> str:
    """An operation name in the schema's alphabet (``set-tag`` becomes ``set_tag``)."""
    value = re.sub(r"[^a-z0-9_]", "_", name.lower()).lstrip("_0123456789")[:64]
    return value if _OPERATION.fullmatch(value) else "unnamed"


def safe_catalog_id(value: str) -> str | None:
    """``value`` if it is a catalog id of the schema, otherwise ``None``."""
    return value if len(value) <= 128 and _CATALOG.fullmatch(value) else None  # noqa: PLR2004


def object_ref(kind: str, value: object) -> dict[str, str] | None:
    """``{type, id}`` for identifiers only: names chosen by an administrator, never content."""
    if isinstance(value, str) and _OBJECT_TYPE.fullmatch(kind) and _OBJECT_ID.fullmatch(value):
        return {"type": kind, "id": value}
    return None


@dataclass(frozen=True, slots=True)
class AuditTarget:
    """What a call acts on, known before it runs."""

    catalog_id: str
    operation: str
    effect: Effect
    azp: str
    object_ref: dict[str, str] | None = None
    data_class: str | None = None


def _time(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def operation_event(  # noqa: PLR0913 - the fields of one row
    *,
    target: AuditTarget,
    correlation_id: str,
    sub: str,
    app_id: str,
    result: Result,
    error_code: str | None,
    now: datetime,
) -> dict[str, Any]:
    """The ``operation`` row of the calling side (submission form, no ``source_seq``)."""
    event: dict[str, Any] = {
        "format": AUDIT_FORMAT,
        "time": _time(now),
        "correlation_id": correlation_id,
        "writer": WRITER,
        "role": "caller",
        "sub": sub,
        "identity_kind": "person",
        "azp": target.azp,
        "context": {"app": app_id},
        "catalog_id": target.catalog_id,
        "operation": target.operation,
        "effect": target.effect,
        "result": result,
        "event": "operation",
    }
    if target.object_ref is not None:
        event["object_ref"] = target.object_ref
    if target.data_class is not None:
        event["data_class"] = target.data_class
    if error_code is not None:
        event["error_code"] = error_code[:64]
    return event


#: ``catalog_id`` of the console's own settings (the kit frame's forms).
CONSOLE_CATALOG = "studio.console"


def frame_event(
    *, operation: str, setting: str, correlation_id: str, sub: str, azp: str, now: datetime
) -> dict[str, Any]:
    """The row of a frame form the gateway itself carries out (``role: server``).

    It names the setting, never the chosen value (interface spec 3.3).
    """
    return {
        "format": AUDIT_FORMAT,
        "time": _time(now),
        "correlation_id": correlation_id,
        "writer": WRITER,
        "role": "server",
        "sub": sub,
        "identity_kind": "person",
        "azp": azp,
        "catalog_id": CONSOLE_CATALOG,
        "operation": operation,
        "effect": "write",
        "object_ref": {"type": "console_setting", "id": setting},
        "result": "allowed",
        "event": "operation",
    }


class AuditRecorder(Protocol):
    """Writes one submission; raises ``AuditEventError`` for an invalid event."""

    async def record(self, event: Mapping[str, Any]) -> None: ...


class MemoryAuditRecorder:
    """Validated rows in memory (a gateway without database: development and tests)."""

    def __init__(self, capacity: int = 10_000) -> None:
        self._events: list[dict[str, Any]] = []
        self._capacity = capacity
        self._seq = 0

    @property
    def events(self) -> list[dict[str, Any]]:
        """Rows in the order written."""
        return list(self._events)

    async def record(self, event: Mapping[str, Any]) -> None:
        """Number, validate and keep ``event`` like the outbox does."""
        self._seq += 1
        try:
            _, body = prepare_row(event, self._seq)
        except Exception:
            self._seq -= 1
            raise
        self._events.append(json.loads(body))
        del self._events[: -self._capacity]


class _NoIngest:
    """Transport of a gateway without a configured ingest: rows stay in the outbox."""

    async def send(self, body: bytes) -> bytes:
        raise IngestError("unreachable", "no ingest configured")


def _ingest_url(url: str) -> str:
    """The kit transport's rules for the address, checked when the transport is made,
    while the certificate may still be missing: https only, a host, no user
    information, no query or fragment."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise ValueError("audit ingest requires an https URL; plaintext is refused")
    if not parts.hostname or parts.username or parts.password:
        raise ValueError("audit ingest URL needs a host and no user information")
    if parts.query or parts.fragment:
        raise ValueError("audit ingest URL must not carry a query or fragment")
    return url


def _stamp(path: Path) -> tuple[int, int, int]:
    """What changes when a file is replaced or rewritten."""
    found = path.stat()
    return found.st_ino, found.st_mtime_ns, found.st_size


class AuditClientTransport:
    """The transport to the ingest of papaia-audit with the audit client folder of
    the source ``papaia-studio`` (``PAPAIA_STUDIO_AUDIT_CLIENT_DIR``).

    The kit's transport makes the call: https only, the server checked against
    ``ca.crt`` of the folder (the core's ingest CA) with its host name,
    ``client.crt`` always presented. The files are read at the first delivery and
    again whenever one of them changes, so a certificate the core issues or
    replaces later is used as soon as papaia-studio-audit-init has copied it, at
    the next start of the add-on, without restarting the gateway. Without usable
    files a delivery fails with ``IngestError`` "tls" and the detail
    ``CLIENT_MISSING`` or ``CLIENT_UNUSABLE``: the kit keeps the rows in the
    outbox and logs the reason at every attempt. Neither ever stops the gateway.
    """

    def __init__(self, directory: Path, url: str) -> None:
        self.directory = directory
        self.url = _ingest_url(url)
        self._loaded: tuple[tuple[int, int, int], ...] | None = None
        self._transport: HttpsIngestTransport | None = None
        self._reported: str | None = _UNCHECKED

    def _paths(self) -> list[Path]:
        return [self.directory / name for name in AUDIT_CLIENT_FILES]

    def _failed(self, detail: str) -> IngestError:
        self._loaded, self._transport = None, None
        self._report(detail)
        return IngestError("tls", detail)

    def _current(self) -> HttpsIngestTransport:
        ca, cert, key = self._paths()
        try:
            stamp = (_stamp(ca), _stamp(cert), _stamp(key))
        except OSError:
            raise self._failed(CLIENT_MISSING) from None
        if self._transport is None or stamp != self._loaded:
            try:
                self._transport = HttpsIngestTransport(
                    cert_file=cert, key_file=key, ca_file=ca, url=self.url
                )
            except ValueError:
                # The kit's message names no file content; this one names none either.
                raise self._failed(CLIENT_UNUSABLE) from None
            self._loaded = stamp
        self._report(None)
        return self._transport

    def _report(self, problem: str | None) -> None:
        """One line per change of the state, so the log of a long wait names the
        cause once and the kit's lines name it at every attempt."""
        if problem == self._reported:
            return
        self._reported = problem
        if problem is None:
            _LOG.info("audit rows go to %s with the certificate in %s", self.url, self.directory)
        elif problem == CLIENT_MISSING:
            missing = [path.name for path in self._paths() if not path.is_file()]
            _LOG.warning(
                "audit client certificate of %s missing (%s in %s): the audit rows wait in"
                " the outbox until the core issues it",
                AUDIT_SOURCE,
                ", ".join(missing) or "folder unreadable",
                self.directory,
            )
        else:
            _LOG.warning(
                "audit client certificate of %s in %s cannot be loaded: the audit rows wait"
                " in the outbox",
                AUDIT_SOURCE,
                self.directory,
            )

    def check(self) -> str | None:
        """Read the folder now: ``None`` when the certificate can be used, else the
        detail a delivery would fail with."""
        try:
            self._current()
        except IngestError as error:
            return error.detail
        return None

    def send_now(self, body: bytes) -> bytes:
        """One batch, blocking; the files are read again when one changed."""
        return self._current().send(body)

    async def send(self, body: bytes) -> bytes:
        return await asyncio.to_thread(self.send_now, body)


class PostgresAuditRecorder:
    """Outbox ``gateway.audit_outbox`` with the kit's async writer and its delivery loop."""

    def __init__(
        self,
        pool: AsyncConnectionPool[Any],
        transport: AsyncIngestTransport | None = None,
        *,
        idle_interval: float = 1.0,
    ) -> None:
        self._pool = pool
        self.delivers = transport is not None
        self._writer = AsyncAuditWriter(
            self._connect,
            transport if transport is not None else _NoIngest(),
            dialect="postgres",
            idle_interval=idle_interval,
        )

    @contextlib.asynccontextmanager
    async def _connect(self) -> AsyncIterator[psycopg.AsyncConnection[Any]]:
        # The kit's statements name the tables without a schema.
        async with self._pool.connection() as conn:
            await conn.execute("SET search_path TO gateway")
            try:
                yield conn
            finally:
                with contextlib.suppress(psycopg.Error):
                    await conn.execute("RESET search_path")

    async def record(self, event: Mapping[str, Any]) -> None:
        """Add ``event`` to the outbox in a transaction of its own."""
        async with self._connect() as conn, conn.transaction():
            await self._writer.write(conn, event)

    async def status(self) -> OutboxStatus:
        """Depth and oldest row of the outbox (``papaia_audit_outbox_depth``)."""
        return await self._writer.status()

    async def run(self, stop: asyncio.Event) -> None:
        """Deliver until ``stop`` is set (one loop per replica; repeats are dropped at ingest)."""
        await self._writer.run(stop)


async def record_quietly(recorder: AuditRecorder, event: Mapping[str, Any]) -> None:
    """Write ``event``; a failure is logged by class only and never fails the call."""
    try:
        await recorder.record(event)
    except AuditEventError as exc:
        # Problems name fields and rules, never values.
        _LOG.error("audit row rejected: %s", "; ".join(exc.problems))
    except Exception as exc:
        _LOG.error("audit row not written (%s)", type(exc).__name__)
