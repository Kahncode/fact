"""
analysis requests and scoring run targets: the analyses that wait for their scorers, and the runs a scoring run scores.

Additive: two new tables.

Revision ID: 6f2a8c4e0b79
Revises: 4b8d1f7a3e62
Create Date: 2026-12-24 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6f2a8c4e0b79"
down_revision: str | None = "4b8d1f7a3e62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("experiment", sa.String(length=100), nullable=False),
        sa.Column("scorers", sa.JSON(), nullable=False),
        sa.Column("requested_by", sa.Integer(), nullable=True),
        sa.Column("by_cron", sa.Boolean(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name=op.f("fk_analysis_requests_project_id_projects")),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], name=op.f("fk_analysis_requests_requested_by_users")),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_analysis_requests_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analysis_requests")),
    )
    op.create_index(op.f("ix_analysis_requests_project_id"), "analysis_requests", ["project_id"])
    op.create_index(
        "uq_analysis_requests_waiting",
        "analysis_requests",
        ["project_id", "experiment"],
        unique=True,
        sqlite_where=sa.text("run_id IS NULL"),
        postgresql_where=sa.text("run_id IS NULL"),
    )
    op.create_table(
        "scoring_run_targets",
        sa.Column("scoring_run_id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["scoring_run_id"], ["runs.id"], name=op.f("fk_scoring_run_targets_scoring_run_id_runs")
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_scoring_run_targets_run_id_runs")),
        sa.PrimaryKeyConstraint("scoring_run_id", "run_id", name=op.f("pk_scoring_run_targets")),
    )
    op.create_index(op.f("ix_scoring_run_targets_run_id"), "scoring_run_targets", ["run_id"])


def downgrade() -> None:
    op.drop_table("scoring_run_targets")
    op.drop_table("analysis_requests")
