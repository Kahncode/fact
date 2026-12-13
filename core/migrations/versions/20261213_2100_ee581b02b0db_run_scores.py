"""
run scores: named numbers about a run, written by scorers or anything with the right credential.

Additive: a new table.

Revision ID: b6d8f0a2c4e7
Revises: a5c7e9b1d3f6
Create Date: 2026-12-13 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d8f0a2c4e7"
down_revision: str | None = "a5c7e9b1d3f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_scores",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("scorer", sa.String(length=100), nullable=True),
        sa.Column("scorer_version", sa.String(length=64), nullable=True),
        sa.Column("scoring_run_id", sa.String(length=32), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_run_scores_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_scores")),
        sa.UniqueConstraint("run_id", "name", "scorer", "scorer_version", name="uq_run_scores_run_name_scorer_version"),
    )
    with op.batch_alter_table("run_scores", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_run_scores_run_id"), ["run_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("run_scores", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_run_scores_run_id"))
    op.drop_table("run_scores")
