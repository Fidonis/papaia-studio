"""Stored position of the trail export to the SIEM (at-least-once, ADR-0068).

Revision ID: 0018
Revises: 0017
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "trail_export_positions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sink", sa.String(length=32), nullable=False),
        sa.Column("last_seq", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trail_export_positions")),
        sa.UniqueConstraint(
            "tenant_id", "sink", name=op.f("uq_trail_export_positions_tenant_id_sink")
        ),
    )
    op.create_index(
        op.f("ix_trail_export_positions_tenant_id"),
        "trail_export_positions",
        ["tenant_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_trail_export_positions_tenant_id"), table_name="trail_export_positions")
    op.drop_table("trail_export_positions")
