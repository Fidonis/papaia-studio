"""Approver entries on reviews, reassignment rounds, self-approval and notices to groups (ADR-0109).

``reviews.entries`` freezes who may decide each entry (people, groups, roles, with
names); ``required_roles`` keeps the keys. ``round`` counts reassignments: only
decisions of the current round count. ``on_overdue`` is what the rule said about an
overdue check when the version was requested. ``releases.self_approved`` and
``review_decisions.self_approval`` mark an approval the author gave herself.

Additive: an earlier image neither reads nor writes the new columns, and reviews from
before have no entries and are read by their role names.

Revision ID: 0037
Revises: 0036
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "reviews",
        sa.Column(
            "entries",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column("reviews", sa.Column("round", sa.Integer(), server_default="0", nullable=False))
    op.add_column("reviews", sa.Column("on_overdue", sa.String(length=16), nullable=True))
    op.add_column(
        "review_decisions", sa.Column("round", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "review_decisions",
        sa.Column("self_approval", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "releases",
        sa.Column("self_approved", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "notifications", sa.Column("recipient_group", sa.String(length=255), nullable=True)
    )
    op.create_index("ix_notifications_recipient_group", "notifications", ["recipient_group"])


def downgrade() -> None:
    op.drop_index("ix_notifications_recipient_group", table_name="notifications")
    op.drop_column("notifications", "recipient_group")
    op.drop_column("releases", "self_approved")
    op.drop_column("review_decisions", "self_approval")
    op.drop_column("review_decisions", "round")
    op.drop_column("reviews", "on_overdue")
    op.drop_column("reviews", "round")
    op.drop_column("reviews", "entries")
