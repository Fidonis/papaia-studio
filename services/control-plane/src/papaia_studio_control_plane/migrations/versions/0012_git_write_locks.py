"""Placeholder for single-writer git locks (C1).

Git writes per app are serialised with a transaction-scoped PostgreSQL
advisory lock and the jobs runner with a session lock; neither needs a
table. The revision is kept so the numbers reserved for release 0.2 stay
stable (contract section 0.4).

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Nothing to apply: advisory locks need no schema."""


def downgrade() -> None:
    """Nothing to revert."""
