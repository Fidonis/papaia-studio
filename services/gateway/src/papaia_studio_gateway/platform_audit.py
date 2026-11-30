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
loop sends the outbox to ``papaia-audit`` over mutual TLS. Without a
configured ingest the rows wait in the outbox; the module keeps working.
Without a database (development) rows are validated and kept in memory.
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
from typing import Any, Literal, Protocol

import psycopg
from papaia_kit.audit import AUDIT_FORMAT, AuditEventError
from papaia_kit.audit.outbox import OutboxStatus, outbox_ddl, prepare_row
from papaia_kit.audit.transport import AsyncIngestTransport, IngestError
from papaia_kit.audit.writer import AsyncAuditWriter
from psycopg_pool import AsyncConnectionPool

__all__ = [
    "OUTBOX_MIGRATION",
    "WRITER",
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

#: ``writer`` of every row: source ``papaia-studio``, component ``gateway``.
WRITER = "papaia-studio/gateway"

Effect = Literal["read", "write", "send", "delete"]
Result = Literal["allowed", "denied", "error"]

#: The kit's outbox tables in the gateway's own schema (gateway migration 8).
OUTBOX_MIGRATION = ";\n".join(
    statement.replace("audit_outbox", "gateway.audit_outbox")
    for statement in outbox_ddl("postgres")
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
