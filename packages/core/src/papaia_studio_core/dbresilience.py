"""Shared rules for database resilience (ADR-0067).

Every service talks to PostgreSQL with bounded waits: each session carries a
``statement_timeout`` and a ``lock_timeout``, migrations wait a bounded time
for their locks and are retried, and connecting at startup is retried with a
jittered, doubling backoff until a deadline, so a database fail-over or a
restart of the database does not take the services down with it.

This module holds only the driver-independent parts: validation of the
limits, the backoff schedule and the detection of a multi-host connection
string. The drivers (asyncpg in the control plane, psycopg in the gateway)
apply them in the services.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

__all__ = [
    "LOCK_NOT_AVAILABLE",
    "NOT_RETRIED_SQLSTATES",
    "DatabaseLimits",
    "backoff_delays",
    "has_session_attrs",
    "is_multi_host",
    "migration_backoff",
]

#: SQLSTATE of ``lock_timeout`` expiring (``lock_not_available``).
LOCK_NOT_AVAILABLE = "55P03"
#: SQLSTATE classes and codes never retried at connect: a refused login or an
#: unknown database does not heal by waiting.
NOT_RETRIED_SQLSTATES = ("28000", "28P01", "3D000", "42501")


@dataclass(frozen=True, slots=True)
class DatabaseLimits:
    """Time limits of the database sessions of one service (all in ms, deadline in s)."""

    statement_timeout_ms: int = 30_000
    lock_timeout_ms: int = 5_000
    connect_deadline_s: float = 120.0
    migration_lock_timeout_ms: int = 5_000
    migration_statement_timeout_ms: int = 1_800_000
    migration_attempts: int = 5

    def __post_init__(self) -> None:
        if self.lock_timeout_ms < 1:
            raise ValueError("the lock timeout must be at least 1 ms")
        if self.statement_timeout_ms and self.lock_timeout_ms > self.statement_timeout_ms:
            raise ValueError("the lock timeout must not exceed the statement timeout")
        if self.migration_lock_timeout_ms < 1:
            raise ValueError("the migration lock timeout must be at least 1 ms")
        if self.migration_lock_timeout_ms > self.migration_statement_timeout_ms:
            raise ValueError("the migration lock timeout must not exceed its statement timeout")
        if not 1 <= self.migration_attempts <= 20:  # noqa: PLR2004 - documented bound
            raise ValueError("migration attempts must be between 1 and 20")
        if self.connect_deadline_s < 0:
            raise ValueError("the connect deadline must not be negative")

    def session_options(self) -> dict[str, str]:
        """Server settings every session of the service starts with."""
        return {
            "statement_timeout": str(self.statement_timeout_ms),
            "lock_timeout": str(self.lock_timeout_ms),
        }


def backoff_delays(
    *, first: float = 0.5, cap: float = 10.0, rng: random.Random | None = None
) -> Iterator[float]:
    """Endless jittered, doubling delays: half to all of 0.5, 1, 2, ... s, capped."""
    return _Backoff(first, cap, rng or random.Random())  # noqa: S311 - jitter only


def migration_backoff(attempt: int, *, rng: random.Random | None = None) -> float:
    """Delay before migration attempt ``attempt + 1``: half to all of 1, 2, 4, ... s (<= 30 s)."""
    base = min(30.0, float(2 ** max(0, attempt - 1)))
    chooser = rng or random.Random()  # noqa: S311 - jitter only
    return base / 2 + chooser.random() * base / 2


class _Backoff(Iterator[float]):
    """Iterator of jittered delays (see :func:`backoff_delays`)."""

    def __init__(self, first: float, cap: float, rng: random.Random) -> None:
        self._next = first
        self._cap = cap
        self._rng = rng

    def __iter__(self) -> _Backoff:
        return self

    def __next__(self) -> float:
        base = self._next
        self._next = min(self._cap, self._next * 2)
        return base / 2 + self._rng.random() * base / 2


def is_multi_host(dsn: str) -> bool:
    """True when a libpq-style URL names more than one host.

    Both spellings count: ``postgresql://h1:5432,h2:5432/db`` and repeated or
    comma-separated ``host=`` query parameters.
    """
    parts = urlsplit(dsn)
    netloc_hosts = parts.netloc.rpartition("@")[2]
    if "," in netloc_hosts:
        return True
    hosts = [v for k, v in parse_qsl(parts.query, keep_blank_values=True) if k == "host"]
    return len(hosts) > 1 or any("," in h for h in hosts)


def has_session_attrs(dsn: str) -> bool:
    """True when the operator chose ``target_session_attrs`` in the URL."""
    return any(
        k == "target_session_attrs"
        for k, _ in parse_qsl(urlsplit(dsn).query, keep_blank_values=True)
    )
