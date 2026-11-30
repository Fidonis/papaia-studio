"""Record why an app is frozen.

Each freeze cause (administrator, rejected review, expired handover,
expired recertification) is lifted only by its own resolution; the app
stays frozen while any reason remains. Apps frozen before this revision get
the reason ``unknown``, which only an administrator's explicit unfreeze
lifts (fail closed).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.add_column(
        "apps",
        sa.Column(
            "freeze_reasons",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.execute("UPDATE apps SET freeze_reasons = '[\"unknown\"]'::jsonb WHERE state = 'frozen'")


def downgrade() -> None:
    """Forward-only: downgrades are not supported."""
    raise NotImplementedError("Forward-only migrations; restore from backup instead.")
