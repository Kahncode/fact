"""
scheduled tasks in the task mirror: an internal task's own fields on its `tasks` row, and when it became due.

A scheduled task (`.fact/schedules/<name>.yaml`) is mirrored as `fact:<project>/<name>`; its row is its truth. Additive:
nullable columns only, so a previous generation's rows read None.

Revision ID: c6e8f0a2b4d7
Revises: b5d7f9a1c3e6
Create Date: 2026-12-01 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c6e8f0a2b4d7"  # pragma: allowlist secret
down_revision: str | None = "b5d7f9a1c3e6"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.add_column(sa.Column("body", sa.Text(), nullable=True))
        batch.add_column(sa.Column("prompt", sa.String(length=200), nullable=True))
        batch.add_column(sa.Column("complexity", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("cron", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("workflow", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("source_path", sa.String(length=300), nullable=True))
        batch.add_column(sa.Column("due_since", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        for name in ("due_since", "source_path", "workflow", "cron", "complexity", "prompt", "body"):
            batch.drop_column(name)
