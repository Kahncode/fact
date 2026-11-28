"""
notification rules: who started each run, each notification's severity and project.

Existing runs count as started by a person; existing notifications get their kind's default severity and their run's
project.

Additive: columns with a server default, and a nullable `notifications.project_id`.

Revision ID: e8b3c5d27f19
Revises: a4781e504925
Create Date: 2026-11-29 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8b3c5d27f19"  # pragma: allowlist secret
down_revision: str | None = "a4781e504925"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("started_by", sa.String(length=20), server_default="person", nullable=False))
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.add_column(sa.Column("severity", sa.String(length=10), server_default="info", nullable=False))
        batch_op.add_column(
            sa.Column(
                "project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", name="fk_notifications_project_id_projects"),
                nullable=True,
            )
        )
        batch_op.create_index(batch_op.f("ix_notifications_project_id"), ["project_id"], unique=False)
    op.execute("UPDATE notifications SET severity = 'error' WHERE kind IN ('run_failed', 'error')")
    op.execute("UPDATE notifications SET severity = 'warning' WHERE kind IN ('gate_waiting', 'task_held')")
    op.execute(
        "UPDATE notifications SET project_id = (SELECT runs.project_id FROM runs WHERE runs.id = notifications.run_id)"
        " WHERE run_id IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_notifications_project_id"))
        batch_op.drop_column("project_id")
        batch_op.drop_column("severity")
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.drop_column("started_by")
