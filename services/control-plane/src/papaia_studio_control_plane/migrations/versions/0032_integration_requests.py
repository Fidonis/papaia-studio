"""Integration requests (STU-31-A8): "Freischaltung anfragen" from the builder.

One row per person and day; it is a task for everyone who may enable
connections until a connection becomes active after it. Only the subject is
stored, never a name or a reason.

Revision ID: 0032
Revises: 0031
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integration_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_requests")),
        sa.UniqueConstraint(
            "tenant_id", "sub", "day", name=op.f("uq_integration_requests_tenant_id_sub_day")
        ),
    )
    op.create_index(
        op.f("ix_integration_requests_tenant_id"),
        "integration_requests",
        ["tenant_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_integration_requests_tenant_id"), table_name="integration_requests")
    op.drop_table("integration_requests")
