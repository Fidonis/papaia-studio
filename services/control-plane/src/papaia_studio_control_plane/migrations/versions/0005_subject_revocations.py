"""Revocation feed for identity deprovisioning (M6, ADR-0036).

``subject_revocations`` is an append-only feed the gateway polls together
with the kill-switch version: SCIM deactivations, deletions and group
changes, administrator "end all sessions", back-channel logouts reported by
the gateway and kiosk device revocations. ``seq`` comes from one global
sequence so a gateway serving several tenants keeps a single read position.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEQUENCE = "subject_revocations_seq"


def upgrade() -> None:
    """Apply."""
    op.execute(f"CREATE SEQUENCE {SEQUENCE} AS bigint START 1")
    op.create_table(
        "subject_revocations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column(
            "seq",
            sa.BigInteger(),
            server_default=sa.text(f"nextval('{SEQUENCE}')"),
            nullable=False,
        ),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("sid", sa.String(length=255), nullable=True),
        sa.Column("device_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subject_revocations")),
        sa.UniqueConstraint("seq", name=op.f("uq_subject_revocations_seq")),
    )
    op.create_index("ix_subject_revocations_tenant_id", "subject_revocations", ["tenant_id"])
    op.create_index(
        "ix_subject_revocations_tenant_sub", "subject_revocations", ["tenant_id", "sub"]
    )


def downgrade() -> None:
    """Revert (release 0.2 migrations are reversible; the feed is transient state)."""
    op.drop_index("ix_subject_revocations_tenant_sub", table_name="subject_revocations")
    op.drop_index("ix_subject_revocations_tenant_id", table_name="subject_revocations")
    op.drop_table("subject_revocations")
    op.execute(f"DROP SEQUENCE IF EXISTS {SEQUENCE}")
