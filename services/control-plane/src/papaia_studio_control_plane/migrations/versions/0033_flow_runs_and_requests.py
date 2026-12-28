"""Flow runs people started from apps, and requests to enable Flow processes (ADR-0092).

``flow_run_starts`` keeps which run a person started from which app and
target, for 90 days; input, state and decision stay in Flow.
``flow_enable_requests`` holds one open request per workflow until a start
target is in force or an administrator declines it. The journal of the
personal area learns the category ``started_processes``.

Additive: no existing row changes.

Revision ID: 0033
Revises: 0032
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CATEGORY = "ck_me_erasures_category"


def upgrade() -> None:
    op.create_table(
        "flow_run_starts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("target", sa.String(length=128), nullable=False),
        sa.Column("run_id", sa.String(length=18), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_flow_run_starts_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_flow_run_starts")),
        sa.UniqueConstraint(
            "tenant_id",
            "sub",
            "app_id",
            "target",
            "run_id",
            name=op.f("uq_flow_run_starts_tenant_id_sub_app_id_target_run_id"),
        ),
    )
    op.create_index(
        "ix_flow_run_starts_own",
        "flow_run_starts",
        ["tenant_id", "sub", "app_id", "target", "started_at"],
        unique=False,
    )
    op.create_index(
        "ix_flow_run_starts_started_at", "flow_run_starts", ["started_at"], unique=False
    )
    op.create_table(
        "flow_enable_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("workflow", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.String(length=255), nullable=True),
        sa.CheckConstraint(
            "state IN ('open', 'fulfilled', 'declined')",
            name=op.f("ck_flow_enable_requests_state"),
        ),
        sa.CheckConstraint(
            "(state = 'open') = (closed_at IS NULL)", name=op.f("ck_flow_enable_requests_closed")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_flow_enable_requests")),
    )
    op.create_index(
        op.f("ix_flow_enable_requests_tenant_id"),
        "flow_enable_requests",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "uq_flow_enable_requests_open",
        "flow_enable_requests",
        ["tenant_id", "workflow"],
        unique=True,
        postgresql_where=sa.text("state = 'open'"),
    )
    op.drop_constraint(op.f(_CATEGORY), "me_erasures", type_="check")
    op.create_check_constraint(
        op.f(_CATEGORY),
        "me_erasures",
        "category IN ('favourites', 'recent_apps', 'started_processes')",
    )


def downgrade() -> None:
    # Receipts of the new category have no place in the older schema.
    op.execute("DELETE FROM me_erasures WHERE category = 'started_processes'")
    op.drop_constraint(op.f(_CATEGORY), "me_erasures", type_="check")
    op.create_check_constraint(
        op.f(_CATEGORY), "me_erasures", "category IN ('favourites', 'recent_apps')"
    )
    op.drop_index("uq_flow_enable_requests_open", table_name="flow_enable_requests")
    op.drop_index(op.f("ix_flow_enable_requests_tenant_id"), table_name="flow_enable_requests")
    op.drop_table("flow_enable_requests")
    op.drop_index("ix_flow_run_starts_started_at", table_name="flow_run_starts")
    op.drop_index("ix_flow_run_starts_own", table_name="flow_run_starts")
    op.drop_table("flow_run_starts")
