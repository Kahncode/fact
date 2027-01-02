"""
day summaries: `day_summaries`, a day's runs per workflow version, and `project_days`, the days computed.

`docs/spec/ui-insights.md`, Computed once, up to yesterday. Additive: two new tables.

Revision ID: c8e2a4f6d1b3
Revises: b7f1d3a9c5e2
Create Date: 2027-01-02 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8e2a4f6d1b3"
down_revision: str | None = "b7f1d3a9c5e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "day_summaries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("workflow_type", sa.String(length=200), nullable=False),
        sa.Column("manifest_shape", sa.String(length=64), nullable=False),
        sa.Column("sums", sa.JSON(), nullable=False),
        sa.Column("run_values", sa.JSON(), nullable=False),
        sa.Column("moves", sa.JSON(), nullable=False),
        sa.Column("settled", sa.Boolean(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("definitions", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id", "day", "workflow_type", "manifest_shape", name="uq_day_summaries_day_version"
        ),
    )
    version = ["project_id", "workflow_type", "manifest_shape", "computed_at"]
    op.create_index("ix_day_summaries_version", "day_summaries", version, unique=False)
    op.create_table(
        "project_days",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("actions_opened", sa.Integer(), nullable=False),
        sa.Column("actions_resolved", sa.Integer(), nullable=False),
        sa.Column("actions_outstanding", sa.Integer(), nullable=False),
        sa.Column("settled", sa.Boolean(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("definitions", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "day", name="uq_project_days_project_day"),
    )


def downgrade() -> None:
    op.drop_table("project_days")
    op.drop_table("day_summaries")
