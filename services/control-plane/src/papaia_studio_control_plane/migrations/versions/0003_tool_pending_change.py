"""Pending weakening of a pinned tool's protection (four eyes).

A lower data class, fewer required groups or broader access of a pinned
tool takes effect for every approved release at once. Such a change is
stored as ``pending_change`` until a data owner other than the proposer
approves it.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.add_column("connector_tools", sa.Column("pending_change", postgresql.JSONB(), nullable=True))
    op.add_column("connector_tools", sa.Column("pending_by", sa.String(255), nullable=True))
    op.add_column(
        "connector_tools", sa.Column("pending_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    """Forward-only: downgrades are not supported."""
    raise NotImplementedError("Forward-only migrations; restore from backup instead.")
