"""
runs forced: the experiment and variant forced on a run (`runs.forced_experiment`, `runs.forced_variant`).

`docs/spec/experiments.md`, Run on a task: a run of a variant a person picked, or Compare's, is marked as forced, so no
analysis counts it and fact's restarts force it again. Additive: nullable columns.

Revision ID: f2a4c6e8b0d1
Revises: c3f5a7b9d1e2
Create Date: 2026-12-23 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2a4c6e8b0d1"
down_revision: str | None = "c3f5a7b9d1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("forced_experiment", sa.String(length=100), nullable=True))
    op.add_column("runs", sa.Column("forced_variant", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "forced_variant")
    op.drop_column("runs", "forced_experiment")
