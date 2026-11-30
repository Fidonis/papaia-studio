"""Notices of review results and shares for the gateway (S-14 no. 5, 6; ADR-0080).

``studio_notices`` is the outbox of one notice per event: the review result
for the author, and the people and group ids a share newly reached. The
payload never holds a group's member list or a rejection's reason and is
emptied once the gateway reported the outcome. ``app_shares.from_manifest``
marks rows copied from the manifest reach (no notice, no task). ``shared_app_views`` records
that a person opened an app shared with them, so the task "App ansehen" in
"Meine Aufgaben" is done; rows older than 14 days are removed.

Revision ID: 0030
Revises: 0029
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "app_shares",
        sa.Column("from_manifest", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    # Rows copied from the manifest reach before this revision: active from
    # the moment they were made, by nobody's share request.
    op.execute(
        "UPDATE app_shares SET from_manifest = true "
        "WHERE state <> 'pending_review' AND activated_at = created_at "
        "AND audience_kind <> 'only_me'"
    )
    op.create_table(
        "studio_notices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('review_result', 'app_shared')", name=op.f("ck_studio_notices_kind")
        ),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_studio_notices_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_studio_notices")),
    )
    op.create_index(
        op.f("ix_studio_notices_tenant_id"), "studio_notices", ["tenant_id"], unique=False
    )
    op.create_index(op.f("ix_studio_notices_app_id"), "studio_notices", ["app_id"], unique=False)
    op.create_index(
        "ix_studio_notices_pending", "studio_notices", ["done_at", "claimed_until"], unique=False
    )
    op.create_table(
        "shared_app_views",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_shared_app_views_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shared_app_views")),
        sa.UniqueConstraint(
            "tenant_id", "app_id", "sub", name=op.f("uq_shared_app_views_tenant_id_app_id_sub")
        ),
    )
    op.create_index(
        op.f("ix_shared_app_views_tenant_id"), "shared_app_views", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_shared_app_views_tenant_id"), table_name="shared_app_views")
    op.drop_table("shared_app_views")
    op.drop_index("ix_studio_notices_pending", table_name="studio_notices")
    op.drop_index(op.f("ix_studio_notices_app_id"), table_name="studio_notices")
    op.drop_index(op.f("ix_studio_notices_tenant_id"), table_name="studio_notices")
    op.drop_table("studio_notices")
    op.drop_column("app_shares", "from_manifest")
