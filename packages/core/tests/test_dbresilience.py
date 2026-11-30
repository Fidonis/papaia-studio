"""Driver-independent database resilience rules (ADR-0067)."""

from __future__ import annotations

import random
from itertools import islice

import pytest

from papaia_studio_core.dbresilience import (
    DatabaseLimits,
    backoff_delays,
    has_session_attrs,
    is_multi_host,
    migration_backoff,
)


def test_defaults_and_session_options() -> None:
    limits = DatabaseLimits()
    assert limits.session_options() == {"statement_timeout": "30000", "lock_timeout": "5000"}
    assert limits.connect_deadline_s == 120.0
    assert limits.migration_attempts == 5


@pytest.mark.parametrize(
    "kwargs",
    [
        {"lock_timeout_ms": 0},
        {"statement_timeout_ms": 1_000, "lock_timeout_ms": 2_000},
        {"migration_lock_timeout_ms": 0},
        {"migration_statement_timeout_ms": 100, "migration_lock_timeout_ms": 200},
        {"migration_attempts": 0},
        {"migration_attempts": 21},
        {"connect_deadline_s": -1},
    ],
)
def test_inconsistent_limits_are_refused(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - message varies
        DatabaseLimits(**kwargs)  # type: ignore[arg-type]


def test_statement_timeout_zero_keeps_the_lock_limit() -> None:
    assert DatabaseLimits(statement_timeout_ms=0).session_options()["lock_timeout"] == "5000"


def test_backoff_doubles_with_jitter_and_is_capped() -> None:
    rng = random.Random(1)  # noqa: S311 - jitter only
    delays = list(islice(backoff_delays(rng=rng), 8))
    bases = [0.5, 1, 2, 4, 8, 10, 10, 10]
    for delay, base in zip(delays, bases, strict=True):
        assert base / 2 <= delay <= base
    for attempt, base in ((1, 1), (2, 2), (3, 4), (7, 30), (10, 30)):
        assert base / 2 <= migration_backoff(attempt, rng=rng) <= base


@pytest.mark.parametrize(
    ("dsn", "multi"),
    [
        ("postgresql://u:p@db/studio", False),
        ("postgresql://u:p@db-a:5432,db-b:5432/studio", True),
        ("postgresql+asyncpg://u:p@/studio?host=db-a:5432&host=db-b:5432", True),
        ("postgresql+asyncpg://u:p@/studio?host=db-a,db-b", True),
        ("postgresql+asyncpg://u:p@/studio?host=/run/postgresql", False),
    ],
)
def test_multi_host_detection(dsn: str, multi: bool) -> None:
    assert is_multi_host(dsn) is multi


def test_session_attrs_detection() -> None:
    assert has_session_attrs("postgresql://h1,h2/db?target_session_attrs=any")
    assert not has_session_attrs("postgresql://h1,h2/db")
