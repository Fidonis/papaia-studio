"""Co-authors of an app (spec S-14 Nr. 2).

An owner invites co-authors ("Mitautor einladen"). Every commit made while
they are listed names them in ``commits.co_author_subs``, so separation of
duties keeps them from reviewing that version while four eyes are on. The
table grants nothing.

Revision ID: 0028
Revises: 0027
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_co_authors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("added_by", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_app_co_authors_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_co_authors")),
        sa.UniqueConstraint(
            "tenant_id", "app_id", "sub", name=op.f("uq_app_co_authors_tenant_id_app_id_sub")
        ),
    )
    op.create_index(op.f("ix_app_co_authors_sub"), "app_co_authors", ["sub"], unique=False)
    op.create_index(
        op.f("ix_app_co_authors_tenant_id"), "app_co_authors", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_app_co_authors_tenant_id"), table_name="app_co_authors")
    op.drop_index(op.f("ix_app_co_authors_sub"), table_name="app_co_authors")
    op.drop_table("app_co_authors")
