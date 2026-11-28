"""
task mirror: the tasks fact knows from its trackers, each task repository's sync cursor, and each run's task row.

Additive: new tables, and a nullable `runs.task_id`.

Revision ID: b4e0f6a82c95
Revises: a3d9e5c71b84
Create Date: 2026-11-28 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4e0f6a82c95"  # pragma: allowlist secret
down_revision: str | None = "a3d9e5c71b84"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("project", sa.String(length=200), nullable=True),
        sa.Column("repo", sa.String(length=300), nullable=True),
        sa.Column("node_id", sa.String(length=100), nullable=True),
        sa.Column("minimal", sa.Boolean(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=True),
        sa.Column("close_reason", sa.String(length=30), nullable=True),
        sa.Column("labels", sa.JSON(), nullable=False),
        sa.Column("priority", sa.String(length=10), nullable=False),
        sa.Column("work_type", sa.String(length=20), nullable=True),
        sa.Column("parent", sa.String(length=300), nullable=True),
        sa.Column("sub_issues", sa.JSON(), nullable=False),
        sa.Column("blockers", sa.JSON(), nullable=False),
        sa.Column("depends_on", sa.JSON(), nullable=False),
        sa.Column("effective_priority", sa.String(length=10), nullable=False),
        sa.Column("waiting_on", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("relations_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("held_for", sa.String(length=300), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tasks")),
        sa.UniqueConstraint("key", name=op.f("uq_tasks_key")),
    )
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_tasks_project"), ["project"], unique=False)
        batch_op.create_index(batch_op.f("ix_tasks_repo"), ["repo"], unique=False)
    op.create_table(
        "task_cursors",
        sa.Column("repo", sa.String(length=300), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("etag", sa.String(length=200), nullable=True),
        sa.Column("budgets", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("repo", name=op.f("pk_task_cursors")),
    )
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("tasks.id", name="fk_runs_task_id_tasks"), nullable=True)
        )
        batch_op.create_index(batch_op.f("ix_runs_task_id"), ["task_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_runs_task_id"))
        batch_op.drop_column("task_id")
    op.drop_table("task_cursors")
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tasks_repo"))
        batch_op.drop_index(batch_op.f("ix_tasks_project"))
    op.drop_table("tasks")
