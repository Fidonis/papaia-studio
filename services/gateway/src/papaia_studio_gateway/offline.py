"""Idempotent receipt of inserts the shell may send twice (C2, ADR-0042, ADR-0057).

The shell keeps inserts into tables the app declares in ``spec.offline`` in an
encrypted queue while the device has no connection and sends them once a
session of the same person exists. An answer can be lost after the gateway
stored the rows, both on the first (online) attempt and during a flush; the
shell then sends the same entry again. The shell therefore chooses the
entry id *before* the first attempt and sends it as ``idempotency_key``
online and as ``offline.entry_id`` on a replay. The gateway records it in
``gateway.offline_receipts`` (primary key tenant, app, entry id) in the same
transaction as the rows (``AppStore.insert_once``): a second delivery of the
same id answers with the first delivery's ids and stores nothing.

This module holds the retention side: receipts are kept for
:data:`RECEIPT_TTL`, longer than the shell may hold an entry.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg_pool import AsyncConnectionPool

__all__ = [
    "MAX_QUEUE_AGE",
    "RECEIPT_TTL",
    "MemoryOfflineReceipts",
    "OfflineReceipts",
    "PostgresOfflineReceipts",
]

#: Entries older than this are discarded by the shell; the gateway refuses them too.
MAX_QUEUE_AGE = timedelta(hours=72)
#: Receipts are kept past the queue age (clock skew, late resends), then purged.
RECEIPT_TTL = timedelta(days=7)


class OfflineReceipts(Protocol):
    """Retention of the idempotency receipts (written by ``AppStore.insert_once``)."""

    async def purge(self, now: datetime) -> int:
        """Drop receipts older than :data:`RECEIPT_TTL`."""
        ...


class MemoryOfflineReceipts:
    """Process-local stand-in for tests and development (the store needs PostgreSQL)."""

    def __init__(self) -> None:
        self.seen: dict[tuple[str, str, uuid.UUID], datetime] = {}

    async def purge(self, now: datetime) -> int:
        """Drop old receipts."""
        old = [k for k, at in self.seen.items() if at < now - RECEIPT_TTL]
        for key in old:
            del self.seen[key]
        return len(old)


class PostgresOfflineReceipts:
    """Table ``gateway.offline_receipts`` (migrations 4 and 6)."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def purge(self, now: datetime) -> int:
        """Drop old receipts."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.offline_receipts WHERE received_at < %s",
                (now - RECEIPT_TTL,),
            )
            return int(result.rowcount)
