"""
lost runs: the runs the task sync found gone from Temporal, and the run each one's task restarted as.

Additive: a new table.

Revision ID: d4f6b8c0e2a5
Revises: c3e5a7b9d1f4
Create Date: 2026-12-09 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4f6b8c0e2a5"
down_revision: str | None = "c3e5a7b9d1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lost_runs",
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("lost_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("restart_run_id", sa.String(length=32), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_lost_runs_run_id_runs")),
        sa.ForeignKeyConstraint(["restart_run_id"], ["runs.id"], name=op.f("fk_lost_runs_restart_run_id_runs")),
        sa.PrimaryKeyConstraint("run_id", name=op.f("pk_lost_runs")),
    )
    op.create_index(op.f("ix_lost_runs_restart_run_id"), "lost_runs", ["restart_run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_lost_runs_restart_run_id"), table_name="lost_runs")
    op.drop_table("lost_runs")
