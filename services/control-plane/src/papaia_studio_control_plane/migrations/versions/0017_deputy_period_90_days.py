"""Deputy periods of at most 90 days: one limit for the suite (STUDIO-P04 step 1).

The new check is added ``NOT VALID``: entries named under the old limit of 180
days keep their end and run out as recorded; they are not shortened
retroactively. Every new entry is checked against 90 days. Deputy entries are
only inserted and deleted, never updated, so an old long entry cannot trip the
new check later. Downgrading restores the 180-day check, which every row meets.

Revision ID: 0017
Revises: 0016
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_reviewer_deputies_max_period"


def upgrade() -> None:
    op.drop_constraint(op.f(_NAME), "reviewer_deputies", type_="check")
    op.execute(
        f"ALTER TABLE reviewer_deputies ADD CONSTRAINT {_NAME}"
        " CHECK (valid_until - valid_from <= interval '90 days') NOT VALID"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(_NAME), "reviewer_deputies", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "reviewer_deputies", "valid_until - valid_from <= interval '180 days'"
    )
