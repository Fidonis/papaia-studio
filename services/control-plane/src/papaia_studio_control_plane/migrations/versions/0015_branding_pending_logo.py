"""Proposed logo of a branding change.

A logo upload is a proposal like every other branding change (four eyes,
ADR-0059): the proposed file waits in the ``pending_logo*`` columns until a
second administrator approves it, and is discarded on rejection.

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenant_branding", sa.Column("pending_logo", sa.LargeBinary(), nullable=True))
    op.add_column(
        "tenant_branding", sa.Column("pending_logo_media_type", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "tenant_branding", sa.Column("pending_logo_sha256", sa.String(length=64), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("tenant_branding", "pending_logo_sha256")
    op.drop_column("tenant_branding", "pending_logo_media_type")
    op.drop_column("tenant_branding", "pending_logo")
