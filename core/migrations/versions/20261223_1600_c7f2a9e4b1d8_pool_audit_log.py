"""
pool audit log: what fact did to a runner pool by itself (`pool_audit_log`), such as a runner configuration error's pause.

`docs/spec/runner-pools.md`, A runner configuration error pauses its pool: recorded as the pool's, with the machine and
the step. Additive: a new table.

Revision ID: c7f2a9e4b1d8
Revises: a1c3e5b7d9f2
Create Date: 2026-12-23 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7f2a9e4b1d8"
down_revision: str | None = "a1c3e5b7d9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXED = ("pool", "project_id", "run_id")


def upgrade() -> None:
    op.create_table(
        "pool_audit_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("detail", sa.JSON(), server_default="{}", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name=op.f("fk_pool_audit_log_project_id_projects")),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_pool_audit_log_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pool_audit_log")),
    )
    for column in INDEXED:
        op.create_index(op.f(f"ix_pool_audit_log_{column}"), "pool_audit_log", [column], unique=False)


def downgrade() -> None:
    for column in reversed(INDEXED):
        op.drop_index(op.f(f"ix_pool_audit_log_{column}"), table_name="pool_audit_log")
    op.drop_table("pool_audit_log")
