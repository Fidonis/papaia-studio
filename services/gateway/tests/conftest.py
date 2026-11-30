"""Pytest configuration for the gateway tests.

Fixtures and helpers live in ``gateway_testkit`` so that test modules can import
the helpers explicitly (pytest runs with ``--import-mode=importlib``, which
does not put test directories on ``sys.path`` by itself).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from gateway_testkit import (  # noqa: E402
    control_plane,
    harness,
    mcp_fixture,
    postgres_dsn,
    redis_url,
)

__all__ = ["control_plane", "harness", "mcp_fixture", "postgres_dsn", "redis_url"]


def pytest_configure(config: pytest.Config) -> None:
    """Register custom markers (the root config runs with --strict-markers)."""
    config.addinivalue_line("markers", "postgres: needs a PostgreSQL database (Docker)")
    config.addinivalue_line("markers", "redis: needs a Redis server (Docker)")
    config.addinivalue_line(
        "markers", "mssql: needs PAPAIA_STUDIO_TEST_MSSQL_DSN (deploy MS SQL test profile)"
    )
