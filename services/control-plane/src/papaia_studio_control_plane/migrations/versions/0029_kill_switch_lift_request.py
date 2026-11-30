"""Lifting a kill switch needs a second person (spec S-06 no. 1, KE-15).

Triggering stays a one-person action. Lifting becomes two steps: one person
requests it with a reason, a different person completes it. The request is
kept on the switch: ``lift_requested_by``, ``lift_requested_at`` and
``lift_request_reason``. Existing switches have no open request (``NULL``).

Revision ID: 0029
Revises: 0028
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("kill_switches", sa.Column("lift_requested_by", sa.String(255), nullable=True))
    op.add_column(
        "kill_switches",
        sa.Column("lift_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("kill_switches", sa.Column("lift_request_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("kill_switches", "lift_request_reason")
    op.drop_column("kill_switches", "lift_requested_at")
    op.drop_column("kill_switches", "lift_requested_by")
