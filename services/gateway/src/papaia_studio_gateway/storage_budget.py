"""Storage budgets per app: stored rows and file bytes (ADR-0118).

Administrators set limits per app and a default for all apps (policy bundle,
``budgets``; without a limit the platform defaults apply). The gateway refuses
an insert or a new photo or file that would take an app above its limit with
``quota_exceeded`` and the reason ``storage_quota_exceeded``.

What an app keeps is counted in the database, not by counting writes here:
retention, erasure and deletes by other replicas also change it. The count is
cached per app for :data:`MEASURE_TTL` seconds and raised by what this replica
writes in between, so concurrent writers on several replicas can overshoot a
limit by what they write within that time. Budgets are a cost and volume
control, not a security boundary.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from papaia_studio_gateway.controlplane import Budgets
from papaia_studio_gateway.errors import ErrorCode, RpcError, reason_error

__all__ = ["MEASURE_TTL", "STORAGE_REPORT_SECONDS", "StorageMeter"]

#: Seconds a measured count is trusted before it is counted again.
MEASURE_TTL = 60.0

#: How often the gateway tells the control plane what apps keep, after writes
#: (ADR-0118); without writes the regular usage report suffices.
STORAGE_REPORT_SECONDS = 60.0

Measure = Callable[[str, str], Awaitable[int | None]]


@dataclass(slots=True)
class _Count:
    rows: int | None
    file_bytes: int
    measured: float


class StorageMeter:
    """Counts what apps keep and refuses writes above their storage budget."""

    def __init__(
        self,
        *,
        rows: Measure,
        file_bytes: Measure,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._rows = rows
        self._file_bytes = file_bytes
        self._clock = clock
        self._counts: dict[tuple[str, str], _Count] = {}
        self._changed: set[tuple[str, str]] = set()

    async def _count(self, tenant: str, app_id: str) -> _Count:
        key = (tenant, app_id)
        count = self._counts.get(key)
        if count is None or self._clock() - count.measured > MEASURE_TTL:
            rows = await self._rows(tenant, app_id)
            file_bytes = await self._file_bytes(tenant, app_id) or 0
            count = _Count(rows, file_bytes, self._clock())
            self._counts[key] = count
        return count

    async def admit_rows(self, tenant: str, app_id: str, budgets: Budgets, added: int) -> None:
        """Refuse ``added`` new rows above the app's row budget."""
        limit = budgets.store_rows_limit(app_id)
        count = await self._count(tenant, app_id)
        if count.rows is not None and count.rows + added > limit:
            raise _refused("rows", count.rows, added, limit)

    async def admit_bytes(self, tenant: str, app_id: str, budgets: Budgets, added: int) -> None:
        """Refuse a photo or file of ``added`` bytes above the app's file budget."""
        limit = budgets.file_bytes_limit(app_id)
        count = await self._count(tenant, app_id)
        if count.file_bytes + added > limit:
            raise _refused("file bytes", count.file_bytes, added, limit)

    def wrote(self, tenant: str, app_id: str, *, rows: int = 0, file_bytes: int = 0) -> None:
        """Raise the cached count by what this replica just stored."""
        self._changed.add((tenant, app_id))
        count = self._counts.get((tenant, app_id))
        if count is None:
            return
        if count.rows is not None:
            count.rows += rows
        count.file_bytes += file_bytes

    def forget(self, tenant: str, app_id: str) -> None:
        """Count again on the next write (after deletes)."""
        self._changed.add((tenant, app_id))
        self._counts.pop((tenant, app_id), None)

    def take_changed(self) -> set[tuple[str, str]]:
        """Apps (tenant, app id) that stored or deleted something since the last call."""
        changed, self._changed = self._changed, set()
        return changed

    def changed_again(self, apps: set[tuple[str, str]]) -> None:
        """Keep apps whose report failed for the next one."""
        self._changed |= apps


def _refused(what: str, used: int, added: int, limit: int) -> RpcError:
    return reason_error(
        "storage_quota_exceeded",
        ErrorCode.QUOTA_EXCEEDED,
        f"storage budget of the app reached: {what} {used} + {added} > {limit}",
    )
