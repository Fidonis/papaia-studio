"""Tenant branding of the console (ADR-0059).

``tenant_branding`` holds one row per tenant: display name, tagline, accent
colour and the logo (inline, at most 512 KiB). No row means the defaults.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "tenant_branding",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=True),
        sa.Column("tagline", sa.String(length=60), nullable=True),
        sa.Column("accent", sa.String(length=8), server_default="gold", nullable=False),
        sa.Column("accent_custom", sa.String(length=7), nullable=True),
        sa.Column("logo", sa.LargeBinary(), nullable=True),
        sa.Column("logo_media_type", sa.String(length=32), nullable=True),
        sa.Column("logo_sha256", sa.String(length=64), nullable=True),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated_by", sa.String(length=255), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "accent IN ('gold', 'blue', 'custom')", name=op.f("ck_tenant_branding_accent")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenant_branding")),
        sa.UniqueConstraint("tenant_id", name=op.f("uq_tenant_branding_tenant_id")),
    )


def downgrade() -> None:
    """Revert."""
    op.drop_table("tenant_branding")
