"""
run exposures: the `run_exposures` table (`fact.core.exposures.RunExposure`), that a run reached an experiment's branch.

Additive: a new table.

Revision ID: d4b8e2f6a1c3
Revises: 5b9d2f4a6c8e
Create Date: 2026-12-14 02:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4b8e2f6a1c3"
down_revision: str | None = "5b9d2f4a6c8e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_exposures",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("experiment", sa.String(length=100), nullable=False),
        sa.Column("variant", sa.String(length=100), nullable=False),
        sa.Column("stage", sa.String(length=100), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_run_exposures_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_exposures")),
        sa.UniqueConstraint("run_id", "experiment", name="uq_run_exposures_run_experiment"),
    )
    with op.batch_alter_table("run_exposures", schema=None) as batch:
        batch.create_index(batch.f("ix_run_exposures_experiment"), ["experiment"], unique=False)
        batch.create_index(batch.f("ix_run_exposures_run_id"), ["run_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("run_exposures", schema=None) as batch:
        batch.drop_index(batch.f("ix_run_exposures_run_id"))
        batch.drop_index(batch.f("ix_run_exposures_experiment"))
    op.drop_table("run_exposures")
