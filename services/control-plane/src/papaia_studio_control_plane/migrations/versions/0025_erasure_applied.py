"""The sequence number of the erasure journal the database has applied (sicherheit §4.9).

Every deletion writes one journal line at the backup target first and stores
its ``seq`` here in the same transaction. After a restore the database is as
old as its backup, so this number is lower than the journal end: the start
check keeps the control plane from serving until ``erasure-replay`` has
applied every later line again (RE-06, RE-65). One row per journal module;
the number only rises.

Revision ID: 0025
Revises: 0024
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "erasure_applied",
        sa.Column("module", sa.String(40), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("seq >= 0", name=op.f("ck_erasure_applied_seq")),
        sa.PrimaryKeyConstraint("module", name=op.f("pk_erasure_applied")),
    )


def downgrade() -> None:
    op.drop_table("erasure_applied")
