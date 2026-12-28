"""The answer to a data subject request, and a person's lists it covers (ADR-0100).

``answer`` is the reason a coordinator gave when closing or rejecting a request;
the person reads it in "My data". ``own_lists`` names the rows of the platform's
own lists the search found (``[{"table", "ids"}]``), so an erasure removes exactly
those. ``matched_accounts`` counts the accounts the identifiers of a search named:
with none, the lists were not covered. Additive: requests from before have no answer,
name no lists and do not know the number of accounts.

Revision ID: 0036
Revises: 0035
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("subject_requests", sa.Column("answer", sa.Text(), nullable=True))
    op.add_column(
        "subject_requests",
        sa.Column(
            "own_lists",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column("subject_requests", sa.Column("matched_accounts", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("subject_requests", "matched_accounts")
    op.drop_column("subject_requests", "own_lists")
    op.drop_column("subject_requests", "answer")
