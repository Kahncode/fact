"""
runs' manifest shape: a hash of the version each run is of, so one query reads a version's runs.

Additive: a nullable column and an index.

Revision ID: a7d3f9c15e62
Revises: c8d2f6a41b07
Create Date: 2026-12-25 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3f9c15e62"
down_revision: str | None = "c8d2f6a41b07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("manifest_shape", sa.String(length=64), nullable=True))
    op.create_index("ix_runs_project_workflow_shape", "runs", ["project_id", "workflow_type", "manifest_shape"])


def downgrade() -> None:
    op.drop_index("ix_runs_project_workflow_shape", "runs")
    op.drop_column("runs", "manifest_shape")
