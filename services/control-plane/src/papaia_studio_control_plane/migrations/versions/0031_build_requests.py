"""Build requests (S-15 Nr. 2, RE-77): "Baurecht anfragen" from papaia Data.

One row per person and day; an open row is a task for every person with the
administrator role. Only the subject is stored, never a name or a reason.

Revision ID: 0031
Revises: 0030
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "build_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('open', 'closed')",
            name=op.f("ck_build_requests_state"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_build_requests")),
        sa.UniqueConstraint(
            "tenant_id", "sub", "day", name=op.f("uq_build_requests_tenant_id_sub_day")
        ),
    )
    op.create_index(
        op.f("ix_build_requests_tenant_id"), "build_requests", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_build_requests_tenant_id"), table_name="build_requests")
    op.drop_table("build_requests")
