"""Kiosk and shift-terminal device registry (S9, ADR-0042).

Only hashes of the device secret and of the one-time enrolment code are
stored; the gateway keeps the secret in an HttpOnly device cookie.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "kiosk_devices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=False),
        sa.Column("allowed_app_ids", postgresql.JSONB(), nullable=False),
        sa.Column("idle_seconds", sa.Integer(), nullable=False),
        sa.Column("max_session_minutes", sa.Integer(), nullable=False),
        sa.Column("allow_export", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=True),
        sa.Column("enrolment_code_hash", sa.String(length=64), nullable=True),
        sa.Column("enrolment_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "idle_seconds >= 30 AND idle_seconds <= 600", name=op.f("ck_kiosk_devices_idle")
        ),
        sa.CheckConstraint(
            "max_session_minutes >= 5 AND max_session_minutes <= 720",
            name=op.f("ck_kiosk_devices_session"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kiosk_devices")),
    )
    op.create_index("ix_kiosk_devices_tenant_id", "kiosk_devices", ["tenant_id"])
    op.create_index(
        "ix_kiosk_devices_enrolment_code_hash", "kiosk_devices", ["enrolment_code_hash"]
    )


def downgrade() -> None:
    """Revert."""
    op.drop_index("ix_kiosk_devices_enrolment_code_hash", table_name="kiosk_devices")
    op.drop_index("ix_kiosk_devices_tenant_id", table_name="kiosk_devices")
    op.drop_table("kiosk_devices")
