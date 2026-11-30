"""Reviewer deputies and review escalation state (S2).

``reviewer_deputies`` lets a person name deputies per approver role for a
period of at most 180 days. ``reviews.escalated_at`` records the second
escalation stage (``review_fallback.after_working_days`` after ``due_at``),
so the job notifies the fallback roles once.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "reviewer_deputies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("principal_sub", sa.String(length=255), nullable=False),
        sa.Column("deputy_sub", sa.String(length=255), nullable=False),
        sa.Column("roles", postgresql.JSONB(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "principal_sub <> deputy_sub", name=op.f("ck_reviewer_deputies_distinct")
        ),
        sa.CheckConstraint("valid_until > valid_from", name=op.f("ck_reviewer_deputies_order")),
        sa.CheckConstraint(
            "valid_until - valid_from <= interval '180 days'",
            name=op.f("ck_reviewer_deputies_max_period"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviewer_deputies")),
    )
    op.create_index("ix_reviewer_deputies_tenant_id", "reviewer_deputies", ["tenant_id"])
    op.create_index(
        "ix_reviewer_deputies_tenant_principal",
        "reviewer_deputies",
        ["tenant_id", "principal_sub"],
    )
    op.add_column("reviews", sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Revert."""
    op.drop_column("reviews", "escalated_at")
    op.drop_index("ix_reviewer_deputies_tenant_principal", table_name="reviewer_deputies")
    op.drop_index("ix_reviewer_deputies_tenant_id", table_name="reviewer_deputies")
    op.drop_table("reviewer_deputies")
