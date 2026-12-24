"""
tasks_to_read: the issues to read again, one row each; and each task repository's place in its daily comparison.

`docs/spec/task-mirror.md`, The to-read list and The sync job. Additive: a new table and nullable columns. The
comparison replaces the crawl, whose columns of `task_cursors` are left in place, unused.

Revision ID: c8d2f6a41b07
Revises: 5a1c8e3b7d94
Create Date: 2026-12-24 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8d2f6a41b07"
down_revision: str | None = "5a1c8e3b7d94"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tasks_to_read",
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("repo", sa.String(length=300), nullable=False),
        sa.Column("mark", sa.String(length=32), nullable=False),
        sa.Column("by_comparison", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("read_after", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_tasks_to_read")),
    )
    op.create_index(op.f("ix_tasks_to_read_repo"), "tasks_to_read", ["repo"], unique=False)
    with op.batch_alter_table("task_cursors", schema=None) as batch:
        batch.add_column(sa.Column("compare_started_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("compare_after", sa.String(length=500), nullable=True))
        batch.add_column(sa.Column("compare_created_after", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("compared_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("task_cursors", schema=None) as batch:
        batch.drop_column("compared_at")
        batch.drop_column("compare_created_after")
        batch.drop_column("compare_after")
        batch.drop_column("compare_started_at")
    op.drop_table("tasks_to_read")
