"""The level of a person's last console sign-in (ADR-0091).

Tokens other modules exchange name no level, so a reviewer's tasks were missing
in the personal area and in the workplace. Additive: the column stays empty until
the person's next sign-in.

Revision ID: 0035
Revises: 0034
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("principals", sa.Column("qualification", sa.SmallInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("principals", "qualification")
