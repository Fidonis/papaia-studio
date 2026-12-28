"""What a late approval and a copy need to know (ADR-0109).

``reviews.running_release_id`` is the version that ran when the review was opened: an
approval puts its version live only while that one still runs. ``apps.origin`` keeps with a
copy whose work it contains (pseudonyms of the trail) and whether an uploaded file is in
it, so that a copy can be decided after the app it came from was erased.

Additive: an earlier image neither reads nor writes the new columns.

Revision ID: 0038
Revises: 0037
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("reviews", sa.Column("running_release_id", sa.Uuid(), nullable=True))
    op.add_column(
        "apps", sa.Column("origin", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("apps", "origin")
    op.drop_column("reviews", "running_release_id")
