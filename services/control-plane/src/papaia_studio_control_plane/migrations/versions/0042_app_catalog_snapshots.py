"""Fetched and imported app catalogs: the last good copy, its bundles and the fetch state.

``app_catalog_snapshots`` keeps one row per tenant and catalog source: the raw
index and signature of the last copy that verified (ADR-0119), its serial,
key and ETag, how it arrived, and the state of fetching (last attempt,
problem, next due time, lease of the gateway replica that fetches it).
``app_catalog_bundles`` keeps the bundles that copy pins, by SHA-256.

Additive: an earlier image neither reads nor writes the new tables.

Revision ID: 0042
Revises: 0041
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042"
down_revision: str | None = "0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply."""
    op.create_table(
        "app_catalog_snapshots",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=128), nullable=False),
        sa.Column("index_json", sa.LargeBinary(), nullable=True),
        sa.Column("signature", sa.LargeBinary(), nullable=True),
        sa.Column("index_sha256", sa.String(length=64), nullable=True),
        sa.Column("serial", sa.BigInteger(), nullable=True),
        sa.Column("key_id", sa.String(length=16), nullable=True),
        sa.Column("received_via", sa.String(length=8), nullable=True),
        sa.Column("etag", sa.String(length=256), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("problem", sa.String(length=64), nullable=True),
        sa.Column("problem_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_fetch_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "received_via IS NULL OR received_via IN ('fetch', 'import')",
            name=op.f("ck_app_catalog_snapshots_received_via"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "source", name=op.f("pk_app_catalog_snapshots")),
    )
    op.create_table(
        "app_catalog_bundles",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=128), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("stored_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint(
            "tenant_id", "source", "sha256", name=op.f("pk_app_catalog_bundles")
        ),
    )


def downgrade() -> None:
    """Revert."""
    op.drop_table("app_catalog_bundles")
    op.drop_table("app_catalog_snapshots")
