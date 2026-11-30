"""Offered sources follow the kit's platform catalog (S-03, V-10 steps 7 and 8).

The catalog names the add-on or core profile as ``provider`` (``paperless`` or
``core:rag``, up to 69 characters) and identifies each entry by its
``content_hash`` (``sha256:`` plus 64 hex digits). Rows written from the
earlier draft cannot be mapped to an entry of the shared contract; no core
ever rendered that draft, so the table is emptied and refilled by the next
catalog read.

Revision ID: 0022
Revises: 0021
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM offered_sources")
    op.alter_column(
        "offered_sources",
        "addon",
        new_column_name="provider",
        type_=sa.String(length=70),
        existing_nullable=False,
    )
    op.alter_column(
        "offered_sources",
        "digest",
        new_column_name="content_hash",
        type_=sa.String(length=71),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.execute("DELETE FROM offered_sources")
    op.alter_column(
        "offered_sources",
        "content_hash",
        new_column_name="digest",
        type_=sa.String(length=64),
        existing_nullable=False,
    )
    op.alter_column(
        "offered_sources",
        "provider",
        new_column_name="addon",
        type_=sa.String(length=64),
        existing_nullable=False,
    )
