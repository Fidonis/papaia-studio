"""Releases record which earlier release they restore (spec S-09, S-12).

Restoring version n creates a new release with n's bundle and manifest; the
new column ``restored_from_release_id`` names n. Existing releases keep
``NULL``. Nothing is rewritten.

Revision ID: 0023
Revises: 0022
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("releases", sa.Column("restored_from_release_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("releases", "restored_from_release_id")
