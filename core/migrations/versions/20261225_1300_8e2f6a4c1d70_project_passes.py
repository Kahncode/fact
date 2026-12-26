"""
project passes: when each project's next sync pass is due, who holds the one going, and its task repository.

`docs/spec/task-mirror.md`, The sync job. Additive: nullable columns and an index. `sync_leases` keeps the to-read
list's leases and a row of the daily work; the passes' rows and columns and `projects.first_sync_retry_at` are left in place, unused.

Revision ID: 8e2f6a4c1d70
Revises: b4e8c1d73f52
Create Date: 2026-12-25 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8e2f6a4c1d70"
down_revision: str | None = "b4e8c1d73f52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("sync_due_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("sync_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("sync_holder", sa.String(length=100), nullable=True))
    op.add_column("projects", sa.Column("sync_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("task_repo", sa.String(length=300), nullable=True))
    op.create_index("ix_projects_sync_due_at", "projects", ["sync_due_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_projects_sync_due_at", table_name="projects")
    op.drop_column("projects", "task_repo")
    op.drop_column("projects", "sync_expires_at")
    op.drop_column("projects", "sync_holder")
    op.drop_column("projects", "sync_started_at")
    op.drop_column("projects", "sync_due_at")
