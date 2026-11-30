"""Handovers from papaia Data (S-15): a versioned reference, never a copy of data.

One row per person and idempotency key. ``object`` is the handover object
exactly as Data sent it and Studio validated it against the pinned schema
``papaia.data-handover/1``: identifiers, versions, chart proposals, data
class, review status and the way back, no result values, no query text, no
credentials. ``draft_id`` is reserved when the handover arrives and becomes
the id of the private draft app once the person opens the landing page and
Data confirms the analysis for them (``received -> checked -> drafted``, or
``refused`` with Data's refusal code).

Numbered 0024 as in the specification (S-15); it follows 0023.

Revision ID: 0024
Revises: 0023
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "data_handovers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("contract_version", sa.String(length=64), nullable=False),
        sa.Column("object", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("refusal_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "contract_version = 'papaia.data-handover/1'",
            name=op.f("ck_data_handovers_contract_version"),
        ),
        sa.CheckConstraint(
            "state IN ('received', 'checked', 'refused', 'drafted')",
            name=op.f("ck_data_handovers_state"),
        ),
        sa.CheckConstraint(
            "(state = 'refused') = (refusal_code IS NOT NULL)",
            name=op.f("ck_data_handovers_refusal"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_handovers")),
        sa.UniqueConstraint("draft_id", name=op.f("uq_data_handovers_draft_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "sub",
            "idempotency_key",
            name=op.f("uq_data_handovers_tenant_id_sub_idempotency_key"),
        ),
    )
    op.create_index(
        op.f("ix_data_handovers_tenant_id"), "data_handovers", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_data_handovers_tenant_id"), table_name="data_handovers")
    op.drop_table("data_handovers")
