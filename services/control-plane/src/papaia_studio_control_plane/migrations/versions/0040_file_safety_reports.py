"""What the gateway reports about its handling of picked files (ADR-0117).

One row per tenant: the largest file, the groups of permitted types, whether a
malware scanner is configured and whether the security profile requires one.
The app's security sheet reads it.

Additive: an earlier image neither reads nor writes the new table.

Revision ID: 0040
Revises: 0039
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "file_safety_reports",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("max_bytes", sa.BigInteger(), nullable=False),
        sa.Column("kinds", postgresql.JSONB(), nullable=False),
        sa.Column("scanner", sa.String(length=32), nullable=True),
        sa.Column("scanner_required", sa.Boolean(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_file_safety_reports")),
    )


def downgrade() -> None:
    """Revert."""
    op.drop_table("file_safety_reports")
