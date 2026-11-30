"""Studio in the personal area: settings per person and the erasure journal (S-23).

``me_preferences`` holds the settings Studio serves to the personal area (one
row per person, created on the first change; ``version`` is the ETag).
``me_erasures`` keeps the receipt of every deletion a person made there and
which list entries it removed, so the deletion is applied again after a
backup restore.

Revision ID: 0027
Revises: 0026
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "me_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("remember_recent", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_me_preferences")),
        sa.UniqueConstraint("tenant_id", "sub", name=op.f("uq_me_preferences_tenant_id_sub")),
    )
    op.create_index(
        op.f("ix_me_preferences_tenant_id"), "me_preferences", ["tenant_id"], unique=False
    )
    op.create_table(
        "me_erasures",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("receipt_id", sa.String(length=64), nullable=False),
        sa.Column("operation_id", sa.String(length=64), nullable=False),
        sa.Column("deleted", sa.Integer(), nullable=False),
        sa.Column("app_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reapplied_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "category IN ('favourites', 'recent_apps')", name=op.f("ck_me_erasures_category")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_me_erasures")),
        sa.UniqueConstraint("receipt_id", name=op.f("uq_me_erasures_receipt_id")),
    )
    op.create_index(op.f("ix_me_erasures_tenant_id"), "me_erasures", ["tenant_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_me_erasures_tenant_id"), table_name="me_erasures")
    op.drop_table("me_erasures")
    op.drop_index(op.f("ix_me_preferences_tenant_id"), table_name="me_preferences")
    op.drop_table("me_preferences")
