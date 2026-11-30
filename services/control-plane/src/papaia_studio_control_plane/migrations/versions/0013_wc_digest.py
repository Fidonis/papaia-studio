"""Works-council mail digest (M8, ADR-0056).

``wc_digest_subscriptions`` holds each member's digest settings and their
IdP-verified address, sealed with the data encryption key.
``wc_digest_mails`` is the outbox the gateway claims mails from; the unique
key ``(tenant_id, sub, period_key)`` makes composing idempotent across
replicas, and address and text are cleared once a mail is delivered or given
up.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, *, nullable: bool = True) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _now(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "wc_digest_subscriptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("address_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("address_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("idp_locale", sa.String(length=16), nullable=True),
        sa.Column("locale", sa.String(length=2), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("cadence", sa.String(length=8), server_default="weekly", nullable=False),
        sa.Column("immediate", sa.Boolean(), server_default=sa.true(), nullable=False),
        _ts("announced_until", nullable=False),
        _ts("last_sent_at"),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint(
            "cadence IN ('weekly', 'daily')", name=op.f("ck_wc_digest_subscriptions_cadence")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wc_digest_subscriptions")),
        sa.UniqueConstraint(
            "tenant_id", "sub", name=op.f("uq_wc_digest_subscriptions_tenant_id_sub")
        ),
    )
    op.create_index(
        "ix_wc_digest_subscriptions_tenant_id", "wc_digest_subscriptions", ["tenant_id"]
    )
    op.create_table(
        "wc_digest_mails",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("sub", sa.String(length=255), nullable=False),
        sa.Column("period_key", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("locale", sa.String(length=2), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("address_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("address_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        _ts("claimed_until"),
        _ts("delivered_at"),
        _ts("failed_at"),
        _now("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wc_digest_mails")),
        sa.UniqueConstraint(
            "tenant_id",
            "sub",
            "period_key",
            name=op.f("uq_wc_digest_mails_tenant_id_sub_period_key"),
        ),
    )
    op.create_index("ix_wc_digest_mails_tenant_id", "wc_digest_mails", ["tenant_id"])
    op.create_index("ix_wc_digest_mails_pending", "wc_digest_mails", ["delivered_at", "failed_at"])


def downgrade() -> None:
    """Revert."""
    op.drop_index("ix_wc_digest_mails_pending", table_name="wc_digest_mails")
    op.drop_index("ix_wc_digest_mails_tenant_id", table_name="wc_digest_mails")
    op.drop_table("wc_digest_mails")
    op.drop_index("ix_wc_digest_subscriptions_tenant_id", table_name="wc_digest_subscriptions")
    op.drop_table("wc_digest_subscriptions")
