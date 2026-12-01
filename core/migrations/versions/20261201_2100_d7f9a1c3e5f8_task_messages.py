"""
task messages: the task's conversation, each message with its author and source, recorded by run and key.

Additive: a new table only.

Revision ID: d7f9a1c3e5f8
Revises: c6e8f0a2b4d7
Create Date: 2026-12-01 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7f9a1c3e5f8"  # pragma: allowlist secret
down_revision: str | None = "c6e8f0a2b4d7"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_key", sa.String(length=200), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("stage_id", sa.String(length=100), nullable=True),
        sa.Column("author_kind", sa.String(length=20), nullable=False),
        sa.Column("author", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "key", name="uq_task_messages_run_key"),
    )
    op.create_index("ix_task_messages_project_id", "task_messages", ["project_id"])
    op.create_index("ix_task_messages_task_key", "task_messages", ["task_key"])
    op.create_index("ix_task_messages_run_id", "task_messages", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_task_messages_run_id", table_name="task_messages")
    op.drop_index("ix_task_messages_task_key", table_name="task_messages")
    op.drop_index("ix_task_messages_project_id", table_name="task_messages")
    op.drop_table("task_messages")
