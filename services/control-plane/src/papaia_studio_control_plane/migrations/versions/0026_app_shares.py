"""Sharing outside the manifest (spec S-09 ``share``, S-13).

``app_shares`` holds who an app is shared with: only the owners, named
people (``sub``), groups of the platform directory (immutable group id) or
the whole organisation, each with a role and a state. Widening waits for a
review (``pending_review``); restricting and revoking act at once
(``revoked_at``, ``revoked_by``). An app without active or revoked rows keeps
the reach of its manifest; the first share copies that reach into rows
(S-09), so nothing is rewritten here and existing apps keep their audience.
``from_team`` marks the row copied from the team reach, which keeps
admitting the team's SCIM members. Open rows are unique per audience with
NULL principals counted as equal (PostgreSQL 15 or later; the stack runs 16).

The specification (S-09) numbers it 0023; that number went to the release
restore column first, so it follows 0025 here.

Revision ID: 0026
Revises: 0025
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_shares",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("audience_kind", sa.String(length=16), nullable=False),
        sa.Column("principal", sa.String(length=255), nullable=True),
        sa.Column("principal_label", sa.String(length=255), nullable=True),
        sa.Column("from_team", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("role", sa.String(length=8), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=255), nullable=True),
        sa.CheckConstraint(
            "audience_kind IN ('only_me', 'persons', 'idp_group', 'organisation')",
            name=op.f("ck_app_shares_audience_kind"),
        ),
        sa.CheckConstraint("role IN ('viewer', 'editor')", name=op.f("ck_app_shares_role")),
        sa.CheckConstraint(
            "state IN ('pending_review', 'active', 'revoked')", name=op.f("ck_app_shares_state")
        ),
        sa.CheckConstraint(
            "(audience_kind IN ('persons', 'idp_group')) = (principal IS NOT NULL)",
            name=op.f("ck_app_shares_principal"),
        ),
        sa.CheckConstraint(
            "(state = 'revoked') = (revoked_at IS NOT NULL)", name=op.f("ck_app_shares_revoked")
        ),
        sa.CheckConstraint(
            "NOT from_team OR audience_kind = 'idp_group'", name=op.f("ck_app_shares_from_team")
        ),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_app_shares_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_shares")),
    )
    op.create_index(op.f("ix_app_shares_tenant_id"), "app_shares", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_app_shares_app_id"), "app_shares", ["app_id"], unique=False)
    op.create_index(
        "uq_app_shares_open",
        "app_shares",
        ["tenant_id", "app_id", "audience_kind", "principal"],
        unique=True,
        postgresql_where=sa.text("state <> 'revoked'"),
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    op.drop_index("uq_app_shares_open", table_name="app_shares")
    op.drop_index(op.f("ix_app_shares_app_id"), table_name="app_shares")
    op.drop_index(op.f("ix_app_shares_tenant_id"), table_name="app_shares")
    op.drop_table("app_shares")
