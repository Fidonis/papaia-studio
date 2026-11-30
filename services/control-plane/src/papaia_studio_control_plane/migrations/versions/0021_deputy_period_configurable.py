"""The longest deputy period is a customer setting (ADR-0074).

``PAPAIA_DEPUTY_MAX_DAYS`` (suite-wide, shared with papaia-flow) or
``PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS`` sets it, from 1 to 1095 days (parental
leave up to three years). The API checks it when a deputy is named, so the
fixed 90-day check added ``NOT VALID`` by 0017 is dropped: a constraint with a
number would refuse what the customer allowed. Existing entries are never
shortened; nothing is rewritten. Downgrading restores the 90-day check as
``NOT VALID``, so entries recorded under a longer limit stay as they are.

Revision ID: 0021
Revises: 0020
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_reviewer_deputies_max_period"


def upgrade() -> None:
    op.execute(f"ALTER TABLE reviewer_deputies DROP CONSTRAINT IF EXISTS {_NAME}")


def downgrade() -> None:
    op.execute(
        f"ALTER TABLE reviewer_deputies ADD CONSTRAINT {_NAME}"
        " CHECK (valid_until - valid_from <= interval '90 days') NOT VALID"
    )
