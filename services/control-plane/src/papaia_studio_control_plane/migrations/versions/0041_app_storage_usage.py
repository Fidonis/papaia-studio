"""How much an app keeps: stored rows and file bytes, as the gateway reports them.

One row per app with the latest absolute numbers; the quotas page shows them
beside the storage budgets (``store_rows``, ``file_bytes`` in ``quotas``).

Additive: an earlier image neither reads nor writes the new table.

Revision ID: 0041
Revises: 0040
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: str | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "app_storage_usage",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("store_rows", sa.BigInteger(), nullable=False),
        sa.Column("file_bytes", sa.BigInteger(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_app_storage_usage_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("app_id", name=op.f("pk_app_storage_usage")),
    )
    op.create_index("ix_app_storage_usage_tenant_id", "app_storage_usage", ["tenant_id"])


def downgrade() -> None:
    """Revert."""
    op.drop_index("ix_app_storage_usage_tenant_id", table_name="app_storage_usage")
    op.drop_table("app_storage_usage")
