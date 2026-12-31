"""Storage budgets per app: stored rows and file bytes (ADR-0118).

Administrators set limits per app and a default for all apps (policy bundle,
``budgets``; without a limit the platform defaults apply). The gateway refuses
an insert or a new photo or file that would take an app above its limit with
``quota_exceeded`` and the reason ``storage_quota_exceeded``.

What an app keeps is counted in the database, not by counting writes alone:
retention, erasure and deletes by other replicas also change it. The count is
taken again after :data:`MEASURE_TTL` seconds and after a delete.

Between two counts, writes reserve their size:

* With PostgreSQL (every replica), the count lives in ``gateway.app_storage``
  and a write reserves its rows or bytes there with one conditional
  ``UPDATE … SET used = used + n WHERE used + n <= limit``. Replicas therefore
  share one count, and concurrent writers cannot pass a limit together. A count
  taken while other writes are reserved but not yet committed misses those
  rows, so the bound is what is in flight at the moment of a count, not what is
  written in a minute (security review 2026-12-30).
* Without a database (one process, development and tests), the count is kept
  in memory and writes reserve on it the same way.

A reservation that ends without a stored row (a refused insert, a duplicate, a
refused or infected file) is released. Budgets are a cost and volume control,
not a security boundary.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from psycopg_pool import AsyncConnectionPool

from papaia_studio_gateway.controlplane import Budgets
from papaia_studio_gateway.errors import ErrorCode, RpcError, reason_error

__all__ = [
    "MEASURE_TTL",
    "STORAGE_REPORT_SECONDS",
    "PostgresStorageLedger",
    "Reservation",
    "StorageFullError",
    "StorageLedger",
    "StorageMeter",
]

#: Seconds a measured count is trusted before it is counted again.
MEASURE_TTL = 60.0

#: How often the gateway tells the control plane what apps keep, after writes
#: (ADR-0118); without writes the regular usage report suffices.
STORAGE_REPORT_SECONDS = 60.0

Measure = Callable[[str, str], Awaitable[int | None]]
Kind = Literal["rows", "file_bytes"]

#: Attempts to reserve while other replicas count at the same moment.
_ATTEMPTS = 3


class StorageFullError(Exception):
    """The reservation would take the app above its limit; ``used`` is the current count."""

    def __init__(self, used: int) -> None:
        super().__init__(used)
        self.used = used


class StorageLedger(Protocol):
    """A count per app that every replica shares, with atomic reservations."""

    async def reserve(
        self,
        tenant: str,
        app_id: str,
        kind: Kind,
        amount: int,
        *,
        limit: int,
        measure: Callable[[], Awaitable[tuple[int | None, int]]],
    ) -> None:
        """Add ``amount`` unless that passes ``limit``; raises :class:`StorageFullError`.

        ``measure`` counts rows (``None``: no store) and file bytes when the
        shared count is missing or older than :data:`MEASURE_TTL`.
        """
        ...

    async def release(self, tenant: str, app_id: str, kind: Kind, amount: int) -> None:
        """Give back a reservation that stored nothing."""
        ...

    async def outdate(self, tenant: str, app_id: str) -> None:
        """Count again before the next reservation (after deletes)."""
        ...


# Fixed statements per counted column; a NULL row count means the app has no
# store, so there is nothing to limit or give back.
_RESERVE: dict[Kind, str] = {
    "rows": (
        "UPDATE gateway.app_storage SET rows = rows + %(n)s "
        "WHERE tenant_id = %(tenant)s AND app_id = %(app)s "
        "AND measured_at > now() - make_interval(secs => %(ttl)s) "
        "AND (rows IS NULL OR rows + %(n)s <= %(limit)s) RETURNING 1"
    ),
    "file_bytes": (
        "UPDATE gateway.app_storage SET file_bytes = file_bytes + %(n)s "
        "WHERE tenant_id = %(tenant)s AND app_id = %(app)s "
        "AND measured_at > now() - make_interval(secs => %(ttl)s) "
        "AND file_bytes + %(n)s <= %(limit)s RETURNING 1"
    ),
}
_CURRENT: dict[Kind, str] = {
    "rows": (
        "SELECT rows, measured_at > now() - make_interval(secs => %(ttl)s) "
        "FROM gateway.app_storage WHERE tenant_id = %(tenant)s AND app_id = %(app)s"
    ),
    "file_bytes": (
        "SELECT file_bytes, measured_at > now() - make_interval(secs => %(ttl)s) "
        "FROM gateway.app_storage WHERE tenant_id = %(tenant)s AND app_id = %(app)s"
    ),
}
_RELEASE: dict[Kind, str] = {
    "rows": (
        "UPDATE gateway.app_storage SET rows = greatest(rows - %(n)s, 0) "
        "WHERE tenant_id = %(tenant)s AND app_id = %(app)s AND rows IS NOT NULL"
    ),
    "file_bytes": (
        "UPDATE gateway.app_storage SET file_bytes = greatest(file_bytes - %(n)s, 0) "
        "WHERE tenant_id = %(tenant)s AND app_id = %(app)s"
    ),
}


class PostgresStorageLedger:
    """The shared count in ``gateway.app_storage`` (migration 10)."""

    def __init__(self, pool: AsyncConnectionPool[Any], *, ttl: float = MEASURE_TTL) -> None:
        self._pool = pool
        self._ttl = ttl

    async def reserve(
        self,
        tenant: str,
        app_id: str,
        kind: Kind,
        amount: int,
        *,
        limit: int,
        measure: Callable[[], Awaitable[tuple[int | None, int]]],
    ) -> None:
        """See :meth:`StorageLedger.reserve`; the admitted path is one ``UPDATE``."""
        params = {"n": amount, "tenant": tenant, "app": app_id, "ttl": self._ttl, "limit": limit}
        used: int | None = None
        for _ in range(_ATTEMPTS):
            async with self._pool.connection() as conn:
                answer = await conn.execute(_RESERVE[kind], params)
                if await answer.fetchone() is not None:
                    return
                answer = await conn.execute(_CURRENT[kind], params)
                found = await answer.fetchone()
            if found is not None and found[1]:
                used = found[0]
                if used is None:
                    return
                raise StorageFullError(int(used))
            rows, file_bytes = await measure()
            async with self._pool.connection() as conn:
                # Only one replica's count replaces a stale one; the others reserve on it.
                await conn.execute(
                    "INSERT INTO gateway.app_storage "
                    "(tenant_id, app_id, rows, file_bytes, measured_at) "
                    "VALUES (%s, %s, %s, %s, now()) "
                    "ON CONFLICT (tenant_id, app_id) DO UPDATE SET rows = EXCLUDED.rows, "
                    "file_bytes = EXCLUDED.file_bytes, measured_at = EXCLUDED.measured_at "
                    "WHERE gateway.app_storage.measured_at "
                    "<= now() - make_interval(secs => %s)",
                    (tenant, app_id, rows, file_bytes, self._ttl),
                )
        # Counts kept being replaced under this call: refuse rather than guess.
        raise StorageFullError(int(used or 0))

    async def release(self, tenant: str, app_id: str, kind: Kind, amount: int) -> None:
        """See :meth:`StorageLedger.release`."""
        async with self._pool.connection() as conn:
            await conn.execute(_RELEASE[kind], {"n": amount, "tenant": tenant, "app": app_id})

    async def outdate(self, tenant: str, app_id: str) -> None:
        """See :meth:`StorageLedger.outdate`."""
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE gateway.app_storage SET measured_at = '-infinity' "
                "WHERE tenant_id = %s AND app_id = %s",
                (tenant, app_id),
            )


@dataclass(slots=True)
class _Count:
    rows: int | None
    file_bytes: int
    measured: float


@dataclass(slots=True)
class Reservation:
    """Rows or bytes reserved for one write; ``unused`` gives them back."""

    kind: Kind
    amount: int
    released: bool = False


class StorageMeter:
    """Counts what apps keep and refuses writes above their storage budget."""

    def __init__(
        self,
        *,
        rows: Measure,
        file_bytes: Measure,
        clock: Callable[[], float] = time.monotonic,
        ledger: StorageLedger | None = None,
    ) -> None:
        self._rows = rows
        self._file_bytes = file_bytes
        self._clock = clock
        self._ledger = ledger
        self._counts: dict[tuple[str, str], _Count] = {}
        self._changed: set[tuple[str, str]] = set()

    async def _measure(self, tenant: str, app_id: str) -> tuple[int | None, int]:
        rows = await self._rows(tenant, app_id)
        file_bytes = await self._file_bytes(tenant, app_id) or 0
        return rows, file_bytes

    async def _count(self, tenant: str, app_id: str) -> _Count:
        key = (tenant, app_id)
        count = self._counts.get(key)
        if count is None or self._clock() - count.measured > MEASURE_TTL:
            rows, file_bytes = await self._measure(tenant, app_id)
            count = _Count(rows, file_bytes, self._clock())
            self._counts[key] = count
        return count

    async def _take(self, tenant: str, app_id: str, kind: Kind, amount: int, limit: int) -> None:
        """Reserve ``amount`` on the shared or the cached count; raises the refusal."""
        if self._ledger is not None:
            try:
                await self._ledger.reserve(
                    tenant,
                    app_id,
                    kind,
                    amount,
                    limit=limit,
                    measure=lambda: self._measure(tenant, app_id),
                )
            except StorageFullError as exc:
                raise _refused(_WORDS[kind], exc.used, amount, limit) from None
            return
        count = await self._count(tenant, app_id)
        used = count.rows if kind == "rows" else count.file_bytes
        if used is not None and used + amount > limit:
            raise _refused(_WORDS[kind], used, amount, limit)
        self._raise_cached(tenant, app_id, kind, amount)

    async def _check(self, tenant: str, app_id: str, kind: Kind, amount: int, limit: int) -> None:
        await self._take(tenant, app_id, kind, amount, limit)
        # A check only: the write takes its own reservation right before it runs.
        await self._give_back(tenant, app_id, Reservation(kind, amount))

    async def admit_rows(self, tenant: str, app_id: str, budgets: Budgets, added: int) -> None:
        """Refuse ``added`` new rows above the app's row budget (a check, nothing reserved)."""
        await self._check(tenant, app_id, "rows", added, budgets.store_rows_limit(app_id))

    async def admit_bytes(self, tenant: str, app_id: str, budgets: Budgets, added: int) -> None:
        """Refuse a photo or file of ``added`` bytes above the app's file budget (a check)."""
        await self._check(tenant, app_id, "file_bytes", added, budgets.file_bytes_limit(app_id))

    @asynccontextmanager
    async def reserved(
        self, tenant: str, app_id: str, kind: Kind, amount: int, limit: int
    ) -> AsyncIterator[Reservation]:
        """Reserve ``amount`` for one write; released when the block raises or calls ``unused``.

        Raises ``storage_quota_exceeded`` when the write would pass ``limit``.
        On success the app is marked for the next storage report.
        """
        await self._take(tenant, app_id, kind, amount, limit)
        reservation = Reservation(kind, amount)
        try:
            yield reservation
        except BaseException:
            await self._give_back(tenant, app_id, reservation)
            raise
        if reservation.released:
            return
        self._changed.add((tenant, app_id))

    def rows_reserved(
        self, tenant: str, app_id: str, budgets: Budgets, added: int
    ) -> AbstractAsyncContextManager[Reservation]:
        """:meth:`reserved` for ``added`` rows under the app's row budget."""
        return self.reserved(tenant, app_id, "rows", added, budgets.store_rows_limit(app_id))

    def bytes_reserved(
        self, tenant: str, app_id: str, budgets: Budgets, added: int
    ) -> AbstractAsyncContextManager[Reservation]:
        """:meth:`reserved` for a photo or file of ``added`` bytes under the file budget."""
        return self.reserved(tenant, app_id, "file_bytes", added, budgets.file_bytes_limit(app_id))

    async def unused(self, tenant: str, app_id: str, reservation: Reservation) -> None:
        """Give back a reservation whose write stored nothing new (a duplicate)."""
        await self._give_back(tenant, app_id, reservation)

    async def _give_back(self, tenant: str, app_id: str, reservation: Reservation) -> None:
        if reservation.released:
            return
        reservation.released = True
        if self._ledger is not None:
            await self._ledger.release(tenant, app_id, reservation.kind, reservation.amount)
        else:
            self._raise_cached(tenant, app_id, reservation.kind, -reservation.amount)

    def _raise_cached(self, tenant: str, app_id: str, kind: Kind, amount: int) -> None:
        count = self._counts.get((tenant, app_id))
        if count is None:
            return
        if kind == "rows":
            if count.rows is not None:
                count.rows += amount
        else:
            count.file_bytes += amount

    def wrote(self, tenant: str, app_id: str, *, rows: int = 0, file_bytes: int = 0) -> None:
        """Raise the cached count by what this replica just stored outside a reservation."""
        self._changed.add((tenant, app_id))
        if rows:
            self._raise_cached(tenant, app_id, "rows", rows)
        if file_bytes:
            self._raise_cached(tenant, app_id, "file_bytes", file_bytes)

    async def forget(self, tenant: str, app_id: str) -> None:
        """Count again on the next write (after deletes), on every replica."""
        self._changed.add((tenant, app_id))
        self._counts.pop((tenant, app_id), None)
        if self._ledger is not None:
            await self._ledger.outdate(tenant, app_id)

    def take_changed(self) -> set[tuple[str, str]]:
        """Apps (tenant, app id) that stored or deleted something since the last call."""
        changed, self._changed = self._changed, set()
        return changed

    def changed_again(self, apps: set[tuple[str, str]]) -> None:
        """Keep apps whose report failed for the next one."""
        self._changed |= apps


_WORDS: dict[Kind, str] = {"rows": "rows", "file_bytes": "file bytes"}


def _refused(what: str, used: int, added: int, limit: int) -> RpcError:
    return reason_error(
        "storage_quota_exceeded",
        ErrorCode.QUOTA_EXCEEDED,
        f"storage budget of the app reached: {what} {used} + {added} > {limit}",
    )
