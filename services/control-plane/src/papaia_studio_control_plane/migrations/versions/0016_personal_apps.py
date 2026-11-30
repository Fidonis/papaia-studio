"""Favourites and recently used apps per person (ADR-0063).

One table for both lists: ``kind`` is ``favourite`` or ``recent``. Rows hold
which apps a person starred or opened last, ordered by a per-person counter;
no timestamps, so the table is no usage log.

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "personal_apps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), server_default="0", nullable=False),
        sa.CheckConstraint("kind IN ('favourite', 'recent')", name=op.f("ck_personal_apps_kind")),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_personal_apps_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_personal_apps")),
        sa.UniqueConstraint(
            "tenant_id",
            "sub",
            "kind",
            "app_id",
            name=op.f("uq_personal_apps_tenant_id_sub_kind_app_id"),
        ),
    )
    op.create_index(
        op.f("ix_personal_apps_tenant_id"), "personal_apps", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_personal_apps_tenant_id"), table_name="personal_apps")
    op.drop_table("personal_apps")
