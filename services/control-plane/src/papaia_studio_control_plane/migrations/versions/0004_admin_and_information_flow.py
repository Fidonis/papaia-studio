"""Administration, information-flow register and console support tables.

Adds the storage behind the administration API and the console routes that
release 0.1 lacked (ADR-0018, ADR-0020, ADR-0023):

* ``security_events``: denials, bridge observations and anomalies reported
  by the gateway (pseudonymous, no payloads), with acknowledgement state;
* ``flow_observations``: daily counts of labelled data reaching each sink
  (store, LLM, export, egress, share) per app, for the data-flow register;
* ``problem_reports``: "report problem" from the frame bar (message
  encrypted with the data key);
* ``config_documents`` and ``config_changes``: configuration as code for
  collections without a dedicated table, and the four-eyes queue;
* ``quotas``: LLM token budgets per app or team (sent to the gateway in the
  policy bundle);
* ``previews``: short-lived draft builds for the builder preview;
* columns: the observed definition of a drifted tool (so that an
  administrator can adopt it with one click), the kind and rejection of
  subject requests, and daily LLM token usage.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
    ]


def _created() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:  # noqa: PLR0915 - one statement per schema object
    """Apply."""
    op.create_table(
        "security_events",
        *_base(),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("reason_code", sa.String(length=48), nullable=True),
        sa.Column("app_id", sa.Uuid(), nullable=True),
        sa.Column("release_id", sa.String(length=128), nullable=True),
        sa.Column("scope", sa.String(length=300), nullable=True),
        sa.Column("data_class", sa.String(length=32), nullable=True),
        sa.Column("sink", sa.String(length=16), nullable=True),
        sa.Column("actor_pseudonym", sa.String(length=64), nullable=True),
        sa.Column("count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("response", sa.String(length=16), nullable=True),
        sa.Column("acknowledged_by", sa.String(length=255), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ack_note", sa.Text(), nullable=True),
        _created(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_security_events")),
    )
    op.create_index(
        "ix_security_events_tenant_occurred", "security_events", ["tenant_id", "occurred_at"]
    )
    op.create_index("ix_security_events_tenant_kind", "security_events", ["tenant_id", "kind"])

    op.create_table(
        "flow_observations",
        *_base(),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.String(length=128), nullable=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("source_class", sa.String(length=32), nullable=False),
        sa.Column("sink", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("allowed", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("denied", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["app_id"],
            ["apps.id"],
            name=op.f("fk_flow_observations_app_id_apps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_flow_observations")),
        sa.UniqueConstraint(
            "tenant_id",
            "app_id",
            "day",
            "sink",
            "target",
            "source_class",
            name=op.f("uq_flow_observations_tenant_id_app_id_day_sink_target_source_class"),
        ),
    )
    op.create_index("ix_flow_observations_tenant_id", "flow_observations", ["tenant_id"])

    op.create_table(
        "problem_reports",
        *_base(),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Uuid(), nullable=True),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("message_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("inner_path", sa.String(length=512), nullable=True),
        sa.Column("support_code", sa.String(length=24), nullable=False),
        sa.Column("reporter_pseudonym", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("resolved_by", sa.String(length=255), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        _created(),
        sa.ForeignKeyConstraint(
            ["app_id"], ["apps.id"], name=op.f("fk_problem_reports_app_id_apps"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_problem_reports")),
        sa.UniqueConstraint(
            "tenant_id", "support_code", name=op.f("uq_problem_reports_tenant_id_support_code")
        ),
    )
    op.create_index("ix_problem_reports_tenant_id", "problem_reports", ["tenant_id"])

    op.create_table(
        "config_documents",
        *_base(),
        sa.Column("collection", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("spec", postgresql.JSONB(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(length=255), nullable=False),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_config_documents")),
        sa.UniqueConstraint(
            "tenant_id",
            "collection",
            "name",
            name=op.f("uq_config_documents_tenant_id_collection_name"),
        ),
    )
    op.create_index("ix_config_documents_tenant_id", "config_documents", ["tenant_id"])

    op.create_table(
        "config_changes",
        *_base(),
        sa.Column("collection", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("spec", postgresql.JSONB(), nullable=False),
        sa.Column("diff", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("proposed_by", sa.String(length=255), nullable=False),
        sa.Column("decided_by", sa.String(length=255), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        _created(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_config_changes")),
    )
    op.create_index("ix_config_changes_tenant_status", "config_changes", ["tenant_id", "status"])

    op.create_table(
        "quotas",
        *_base(),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("limit_value", sa.BigInteger(), nullable=True),
        sa.Column("period", sa.String(length=8), nullable=False),
        sa.Column("updated_by", sa.String(length=255), nullable=False),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quotas")),
        sa.UniqueConstraint(
            "tenant_id",
            "scope",
            "target",
            "kind",
            name=op.f("uq_quotas_tenant_id_scope_target_kind"),
        ),
    )
    op.create_index("ix_quotas_tenant_id", "quotas", ["tenant_id"])

    op.create_table(
        "previews",
        *_base(),
        sa.Column("app_id", sa.Uuid(), nullable=False),
        sa.Column("draft", sa.String(length=64), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("manifest", postgresql.JSONB(), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["app_id"], ["apps.id"], name=op.f("fk_previews_app_id_apps"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_previews")),
    )
    op.create_index("ix_previews_tenant_id", "previews", ["tenant_id"])

    op.add_column(
        "connector_tools", sa.Column("observed_definition", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "subject_requests",
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="access"),
    )
    op.add_column("subject_requests", sa.Column("rejected_by", sa.String(255), nullable=True))
    op.add_column(
        "subject_requests", sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "app_usage_daily",
        sa.Column("llm_tokens", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    """Forward-only: downgrades are not supported."""
    raise NotImplementedError("Forward-only migrations; restore from backup instead.")
