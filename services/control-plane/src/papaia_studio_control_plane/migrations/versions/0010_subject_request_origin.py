"""Self-service data-subject requests (S10).

``origin`` tells requests a person filed about themselves (``self``) from
those the privacy coordinator filed (``coordinator``); ``subject_sub`` lets
the person see the status of their own requests without decrypting the
identifiers.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.add_column(
        "subject_requests",
        sa.Column("origin", sa.String(16), server_default="coordinator", nullable=False),
    )
    op.add_column("subject_requests", sa.Column("subject_sub", sa.String(255), nullable=True))
    op.add_column("subject_requests", sa.Column("note", sa.Text(), nullable=True))
    op.create_index(
        "ix_subject_requests_tenant_subject", "subject_requests", ["tenant_id", "subject_sub"]
    )


def downgrade() -> None:
    """Revert."""
    op.drop_index("ix_subject_requests_tenant_subject", table_name="subject_requests")
    op.drop_column("subject_requests", "note")
    op.drop_column("subject_requests", "subject_sub")
    op.drop_column("subject_requests", "origin")
