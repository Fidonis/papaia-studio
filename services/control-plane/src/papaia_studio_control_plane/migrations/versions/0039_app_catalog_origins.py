"""Where an app taken over from an app catalog came from (ADR-0116).

One row per app: catalog, app id in the catalog, version, bundle hash and the
commit the catalog's files arrived in.

Additive: an earlier image neither reads nor writes the new table.

Revision ID: 0039
Revises: 0038
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "app_catalog_origins",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.String(length=64), nullable=False),
        sa.Column("catalog_name", sa.String(length=120), nullable=False),
        sa.Column("entry_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("bundle_sha256", sa.String(length=64), nullable=False),
        sa.Column("base_commit", sa.String(length=64), nullable=False),
        sa.Column("installed_by", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_app_catalog_origins_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_catalog_origins")),
        sa.UniqueConstraint("app_id", name=op.f("uq_app_catalog_origins_app_id")),
    )
    op.create_index("ix_app_catalog_origins_tenant_id", "app_catalog_origins", ["tenant_id"])


def downgrade() -> None:
    """Revert."""
    op.drop_index("ix_app_catalog_origins_tenant_id", table_name="app_catalog_origins")
    op.drop_table("app_catalog_origins")
