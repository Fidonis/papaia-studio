"""Works-council feed with objection period (M8, ADR-0040).

``wc_feed_items`` holds one item per release that touches the categories the
works council agreed to be informed about, with its state machine
(``open``, ``objected``, ``awaiting_decision``, ``deemed_consented``,
``agreed``). ``wc_objections`` records objections and their withdrawal. The
summary carries no personal data about individual employees.

``deadline_notified_at`` is notification state ("deadline near" is sent
once); it is not part of the contract schema but needed so the job does not
repeat the notice every five minutes.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, *, nullable: bool = True) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "wc_feed_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("purpose_category", sa.String(length=64), nullable=False),
        sa.Column("summary", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        _ts("objection_deadline"),
        sa.Column("carried_from", sa.Uuid(), nullable=True),
        _ts("published_at", nullable=False),
        _ts("decided_at"),
        sa.Column("agreement_ref", sa.String(length=200), nullable=True),
        _ts("deadline_notified_at"),
        sa.ForeignKeyConstraint(
            ["app_id"], ["apps.id"], name=op.f("fk_wc_feed_items_app_id_apps"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["release_id"],
            ["releases.id"],
            name=op.f("fk_wc_feed_items_release_id_releases"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wc_feed_items")),
        sa.UniqueConstraint(
            "tenant_id", "release_id", name=op.f("uq_wc_feed_items_tenant_id_release_id")
        ),
    )
    op.create_index("ix_wc_feed_items_tenant_id", "wc_feed_items", ["tenant_id"])
    op.create_index("ix_wc_feed_items_tenant_status", "wc_feed_items", ["tenant_id", "status"])
    op.create_table(
        "wc_objections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("raised_by", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        _ts("raised_at", nullable=False),
        _ts("withdrawn_at"),
        sa.Column("withdrawn_by", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["wc_feed_items.id"],
            name=op.f("fk_wc_objections_item_id_wc_feed_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wc_objections")),
    )
    op.create_index("ix_wc_objections_tenant_id", "wc_objections", ["tenant_id"])


def downgrade() -> None:
    """Revert."""
    op.drop_index("ix_wc_objections_tenant_id", table_name="wc_objections")
    op.drop_table("wc_objections")
    op.drop_index("ix_wc_feed_items_tenant_status", table_name="wc_feed_items")
    op.drop_index("ix_wc_feed_items_tenant_id", table_name="wc_feed_items")
    op.drop_table("wc_feed_items")
