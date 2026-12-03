"""
pending instructions: `pending_instructions`, what a person said on Done, Reschedule or Run now for a task's next run.

Additive: one new table.

Revision ID: a1c3e5f7b9d2
Revises: f0b2d4e6a8c1
Create Date: 2026-12-03 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1c3e5f7b9d2"  # pragma: allowlist secret
down_revision: str | None = "f0b2d4e6a8c1"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pending_instructions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_key", sa.String(length=200), nullable=False),
        sa.Column("author", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_pending_instructions_project_id"), "pending_instructions", ["project_id"], unique=False)
    op.create_index(op.f("ix_pending_instructions_task_key"), "pending_instructions", ["task_key"], unique=False)
    op.create_index(op.f("ix_pending_instructions_run_id"), "pending_instructions", ["run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_pending_instructions_run_id"), table_name="pending_instructions")
    op.drop_index(op.f("ix_pending_instructions_task_key"), table_name="pending_instructions")
    op.drop_index(op.f("ix_pending_instructions_project_id"), table_name="pending_instructions")
    op.drop_table("pending_instructions")
