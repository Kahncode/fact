"""
task created at: `tasks.created_at`, when the task was created in its tracker (or by fact, for an internal task).

Read by the product analytics' task events (`fact.api.analytics_tasks`: the time since the task was created).
Additive: one nullable column, None for a row written before it until the tracker is read again.

Revision ID: f1a3c5e7b9d2
Revises: e7f9a1b3c5d7
Create Date: 2026-12-14 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1a3c5e7b9d2"
down_revision: str | None = "e7f9a1b3c5d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.drop_column("created_at")
