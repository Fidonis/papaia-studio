"""Origin and data owner of a connector.

``origin`` names where a connector came from: ``platform:<addon>/<id>@<version>``
for an entry connected from the platform services catalogue, absent for one
an administrator registered by hand. ``data_owner`` names who decides about
the source's data (``person:<sub>`` or ``group:<name>``); weakenings of the
source need that party's approval.

Revision ID: 0019
Revises: 0018
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("connectors", sa.Column("origin", sa.String(length=255), nullable=True))
    op.add_column("connectors", sa.Column("data_owner", sa.String(length=300), nullable=True))
    op.create_index("ix_connectors_tenant_origin", "connectors", ["tenant_id", "origin"])


def downgrade() -> None:
    op.drop_index("ix_connectors_tenant_origin", table_name="connectors")
    op.drop_column("connectors", "data_owner")
    op.drop_column("connectors", "origin")
