"""
notification task key: the task a notification is about (`notifications.task_key`), with or without a run.

Additive: a nullable column. Existing notifications keep showing their run's task.

Revision ID: f7b9d1e3a5c7
Revises: c3d5e7f9a1b2
Create Date: 2026-11-29 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f7b9d1e3a5c7"  # pragma: allowlist secret
down_revision: str | None = "c3d5e7f9a1b2"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.add_column(sa.Column("task_key", sa.String(length=300), nullable=True))
        batch_op.create_index(batch_op.f("ix_notifications_task_key"), ["task_key"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_notifications_task_key"))
        batch_op.drop_column("task_key")
