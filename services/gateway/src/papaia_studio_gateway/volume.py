"""Volume budgets, anomaly detection and automatic app freeze (ADR-0020).

Rate limits stop request floods; they do not stop an app that pages through a
whole HR table at an inconspicuous pace. The volume guard counts *rows*
served to apps per user and app and calendar day (UTC):

* **Budgets.** When a user's or an app's daily rows reach the configured
  budget, further data reads are refused with ``quota_exceeded`` and reason
  ``volume_budget``. The call that crosses the line is still answered; the
  budget is checked before the next one.
* **Anomalies.** A day whose volume exceeds ``factor`` times the mean of the
  previous seven days (and at least ``min_rows``) raises one
  ``volume_anomaly`` security event per user or app and day. Without history
  only the absolute ``min_rows`` threshold applies.
* **Automatic freeze** (optional, ``PAPAIA_STUDIO_VOLUME_AUTO_FREEZE``): an app
  anomaly also freezes the app in the gateway. Every further call is refused
  with reason ``volume_frozen`` until an administrator lifts the freeze in
  the admin UI (``POST /gw/v1/admin/freezes/{app_id}:lift``). The freeze is
  stored, shared by all replicas and reported to the control plane.

Counters are keyed by the access-log pseudonym, never by the subject.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from psycopg_pool import AsyncConnectionPool

__all__ = [
    "AppFreeze",
    "MemoryVolumeStore",
    "PostgresVolumeStore",
    "VolumeGuard",
    "VolumeSettings",
    "VolumeStore",
    "VolumeVerdict",
]

APP_TOTAL = "*"
_HISTORY_DAYS = 7
_KEEP_DAYS = 35


@dataclass(frozen=True, slots=True)
class VolumeSettings:
    """Budgets and anomaly thresholds (``0`` disables a budget)."""

    user_daily_rows: int = 100_000
    app_daily_rows: int = 1_000_000
    anomaly_factor: float = 10.0
    anomaly_min_rows: int = 5_000
    auto_freeze: bool = False


@dataclass(frozen=True, slots=True)
class AppFreeze:
    """An automatic freeze of one app."""

    tenant: str
    app_id: str
    reason: str
    since: datetime
    rows_today: int
    baseline: float

    def to_json(self) -> dict[str, Any]:
        """API form."""
        return {
            "tenant": self.tenant,
            "app_id": self.app_id,
            "reason": self.reason,
            "since": self.since.isoformat(),
            "rows_today": self.rows_today,
            "baseline": round(self.baseline, 1),
        }


class VolumeStore(Protocol):
    """Daily counters and freezes."""

    async def add(self, tenant: str, app_id: str, subject: str, day: date, rows: int) -> int:
        """Add rows; returns the day's total afterwards."""
        ...

    async def total(self, tenant: str, app_id: str, subject: str, day: date) -> int:
        """The day's total so far."""
        ...

    async def history(self, tenant: str, app_id: str, subject: str, day: date) -> list[int]:
        """Totals of the previous days (up to seven, missing days count as 0)."""
        ...

    async def freeze(self, freeze: AppFreeze) -> bool:
        """Record a freeze; ``False`` if the app is already frozen."""
        ...

    async def frozen(self, tenant: str, app_id: str) -> AppFreeze | None:
        """The active freeze of an app, if any."""
        ...

    async def freezes(self, tenant: str) -> list[AppFreeze]:
        """All active freezes of a tenant."""
        ...

    async def lift(self, tenant: str, app_id: str) -> bool:
        """Lift a freeze; ``False`` if none was active."""
        ...

    async def purge(self, today: date) -> None:
        """Drop counters older than five weeks."""
        ...


class MemoryVolumeStore:
    """Process-local counters for tests and development."""

    def __init__(self) -> None:
        self._counts: dict[tuple[str, str, str, date], int] = defaultdict(int)
        self._freezes: dict[tuple[str, str], AppFreeze] = {}

    async def add(self, tenant: str, app_id: str, subject: str, day: date, rows: int) -> int:
        """Add rows."""
        key = (tenant, app_id, subject, day)
        self._counts[key] += rows
        return self._counts[key]

    async def total(self, tenant: str, app_id: str, subject: str, day: date) -> int:
        """Day total."""
        return self._counts.get((tenant, app_id, subject, day), 0)

    async def history(self, tenant: str, app_id: str, subject: str, day: date) -> list[int]:
        """Previous days."""
        return [
            self._counts.get((tenant, app_id, subject, day - timedelta(days=i)), 0)
            for i in range(1, _HISTORY_DAYS + 1)
        ]

    async def freeze(self, freeze: AppFreeze) -> bool:
        """Record a freeze."""
        key = (freeze.tenant, freeze.app_id)
        if key in self._freezes:
            return False
        self._freezes[key] = freeze
        return True

    async def frozen(self, tenant: str, app_id: str) -> AppFreeze | None:
        """Active freeze."""
        return self._freezes.get((tenant, app_id))

    async def freezes(self, tenant: str) -> list[AppFreeze]:
        """Active freezes."""
        return sorted(
            (f for f in self._freezes.values() if f.tenant == tenant), key=lambda f: f.since
        )

    async def lift(self, tenant: str, app_id: str) -> bool:
        """Lift a freeze."""
        return self._freezes.pop((tenant, app_id), None) is not None

    async def purge(self, today: date) -> None:
        """Drop old counters."""
        for key in [k for k in self._counts if k[3] < today - timedelta(days=_KEEP_DAYS)]:
            del self._counts[key]


class PostgresVolumeStore:
    """Counters in ``gateway.volume_daily``, freezes in ``gateway.app_freezes``."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def add(self, tenant: str, app_id: str, subject: str, day: date, rows: int) -> int:
        """Upsert and return the new total."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                INSERT INTO gateway.volume_daily (tenant_id, app_id, subject, day, rows)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, app_id, subject, day)
                DO UPDATE SET rows = gateway.volume_daily.rows + EXCLUDED.rows
                RETURNING rows
                """,
                (tenant, app_id, subject, day, rows),
            )
            row = await result.fetchone()
        return int(row[0]) if row is not None else rows

    async def total(self, tenant: str, app_id: str, subject: str, day: date) -> int:
        """Day total."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT rows FROM gateway.volume_daily
                WHERE tenant_id = %s AND app_id = %s AND subject = %s AND day = %s
                """,
                (tenant, app_id, subject, day),
            )
            row = await result.fetchone()
        return int(row[0]) if row is not None else 0

    async def history(self, tenant: str, app_id: str, subject: str, day: date) -> list[int]:
        """Previous seven days, zero-filled."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT day, rows FROM gateway.volume_daily
                WHERE tenant_id = %s AND app_id = %s AND subject = %s
                  AND day >= %s AND day < %s
                """,
                (tenant, app_id, subject, day - timedelta(days=_HISTORY_DAYS), day),
            )
            found = {r[0]: int(r[1]) for r in await result.fetchall()}
        return [found.get(day - timedelta(days=i), 0) for i in range(1, _HISTORY_DAYS + 1)]

    async def freeze(self, freeze: AppFreeze) -> bool:
        """Insert unless already frozen."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                INSERT INTO gateway.app_freezes
                    (tenant_id, app_id, reason, since, rows_today, baseline)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, app_id) DO NOTHING
                """,
                (
                    freeze.tenant,
                    freeze.app_id,
                    freeze.reason,
                    freeze.since,
                    freeze.rows_today,
                    freeze.baseline,
                ),
            )
            return bool(result.rowcount)

    async def frozen(self, tenant: str, app_id: str) -> AppFreeze | None:
        """Active freeze."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT reason, since, rows_today, baseline FROM gateway.app_freezes
                WHERE tenant_id = %s AND app_id = %s
                """,
                (tenant, app_id),
            )
            row = await result.fetchone()
        if row is None:
            return None
        return AppFreeze(tenant, app_id, row[0], row[1], int(row[2]), float(row[3]))

    async def freezes(self, tenant: str) -> list[AppFreeze]:
        """Active freezes."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT app_id, reason, since, rows_today, baseline FROM gateway.app_freezes
                WHERE tenant_id = %s ORDER BY since
                """,
                (tenant,),
            )
            rows = await result.fetchall()
        return [AppFreeze(tenant, r[0], r[1], r[2], int(r[3]), float(r[4])) for r in rows]

    async def lift(self, tenant: str, app_id: str) -> bool:
        """Delete the freeze."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.app_freezes WHERE tenant_id = %s AND app_id = %s",
                (tenant, app_id),
            )
            return bool(result.rowcount)

    async def purge(self, today: date) -> None:
        """Drop old counters."""
        async with self._pool.connection() as conn:
            await conn.execute(
                "DELETE FROM gateway.volume_daily WHERE day < %s",
                (today - timedelta(days=_KEEP_DAYS),),
            )


@dataclass(frozen=True, slots=True)
class VolumeVerdict:
    """What :meth:`VolumeGuard.check` found."""

    frozen: AppFreeze | None = None
    budget_exhausted: bool = False


@dataclass(frozen=True, slots=True)
class Anomaly:
    """A detected spike."""

    subject: str
    rows_today: int
    baseline: float


class VolumeGuard:
    """Checks budgets before and accounts rows after each data read."""

    def __init__(self, store: VolumeStore, settings: VolumeSettings) -> None:
        self._store = store
        self._settings = settings
        self._reported: set[tuple[str, str, str, date]] = set()

    @property
    def store(self) -> VolumeStore:
        """The backing store (admin API)."""
        return self._store

    @property
    def settings(self) -> VolumeSettings:
        """Active thresholds."""
        return self._settings

    async def check(self, *, tenant: str, app_id: str, user: str, now: datetime) -> VolumeVerdict:
        """Refuse when the app is frozen or a budget is already used up."""
        freeze = await self._store.frozen(tenant, app_id)
        if freeze is not None:
            return VolumeVerdict(frozen=freeze)
        day = now.astimezone(UTC).date()
        limits = (
            (user, self._settings.user_daily_rows),
            (APP_TOTAL, self._settings.app_daily_rows),
        )
        for subject, limit in limits:
            if limit and await self._store.total(tenant, app_id, subject, day) >= limit:
                return VolumeVerdict(budget_exhausted=True)
        return VolumeVerdict()

    def _spike(self, today: int, history: list[int]) -> float | None:
        """Baseline when ``today`` is a spike, else ``None``."""
        settings = self._settings
        if today < settings.anomaly_min_rows:
            return None
        active = [h for h in history if h > 0]
        baseline = sum(active) / len(active) if active else 0.0
        if baseline and today < settings.anomaly_factor * baseline:
            return None
        return baseline

    async def account(
        self, *, tenant: str, app_id: str, user: str, rows: int, now: datetime
    ) -> list[Anomaly]:
        """Add ``rows``; returns newly detected anomalies (each reported once a day)."""
        if rows <= 0:
            return []
        day = now.astimezone(UTC).date()
        anomalies: list[Anomaly] = []
        for subject in (user, APP_TOTAL):
            total = await self._store.add(tenant, app_id, subject, day, rows)
            key = (tenant, app_id, subject, day)
            if key in self._reported:
                continue
            baseline = self._spike(total, await self._store.history(tenant, app_id, subject, day))
            if baseline is not None:
                self._reported.add(key)
                anomalies.append(Anomaly(subject, total, baseline))
        if len(self._reported) > 100_000:  # noqa: PLR2004 - memory bound
            self._reported.clear()
        return anomalies

    async def freeze(self, *, tenant: str, app_id: str, anomaly: Anomaly, now: datetime) -> bool:
        """Freeze the app after an anomaly when auto-freeze is on."""
        if not self._settings.auto_freeze:
            return False
        return await self._store.freeze(
            AppFreeze(
                tenant=tenant,
                app_id=app_id,
                reason="volume_anomaly",
                since=now,
                rows_today=anomaly.rows_today,
                baseline=anomaly.baseline,
            )
        )
