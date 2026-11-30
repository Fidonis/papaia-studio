"""App and catalog fields of release 0.2.

* ``apps.audit_relevant_forced`` / ``_by`` (S11): administration forces
  review of every change of an app;
* ``connectors.knowledge_source`` (KM-4): the knowledge-map source id;
* ``state`` on connectors, data sources and LLM models (B-4EYES, ADR-0035):
  ``pending_creation`` marks a placeholder that waits for a second person
  and is excluded from the policy bundle;
* ``data_sources.identity`` and ``data_sources.options`` (M7, S5, C3, C4,
  C9): which identity a source runs with and the kind-specific settings
  (user context, token exchange, REST dialect, file format, Power BI
  dataset). Secret references stay in their own columns.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATE_TABLES = ("connectors", "data_sources", "llm_models")


def upgrade() -> None:
    """Apply."""
    op.add_column(
        "apps",
        sa.Column("audit_relevant_forced", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("apps", sa.Column("audit_relevant_forced_by", sa.String(255), nullable=True))
    op.add_column("connectors", sa.Column("knowledge_source", sa.String(128), nullable=True))
    for table in _STATE_TABLES:
        op.add_column(
            table, sa.Column("state", sa.String(24), server_default="active", nullable=False)
        )
    op.add_column(
        "data_sources",
        sa.Column("identity", sa.String(16), server_default="service", nullable=False),
    )
    op.add_column(
        "data_sources",
        sa.Column(
            "options", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
    )


def downgrade() -> None:
    """Revert."""
    op.drop_column("data_sources", "options")
    op.drop_column("data_sources", "identity")
    for table in reversed(_STATE_TABLES):
        op.drop_column(table, "state")
    op.drop_column("connectors", "knowledge_source")
    op.drop_column("apps", "audit_relevant_forced_by")
    op.drop_column("apps", "audit_relevant_forced")
