"""
scorers: the `scorers` table (`fact.core.scorers.ScorerRow`) and `runs.scores_runs`, a scoring run's scored runs.

Additive: a new table and a nullable column.

Revision ID: c8e1f3a5b7d9
Revises: 3e7a9c1d5b2f
Create Date: 2026-12-14 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8e1f3a5b7d9"
down_revision: str | None = "3e7a9c1d5b2f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scorers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("task_key", sa.String(length=300), nullable=False),
        sa.Column("sample", sa.Float(), nullable=False),
        sa.Column("batch", sa.Integer(), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("ranges", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name=op.f("fk_scorers_project_id_projects")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scorers")),
        sa.UniqueConstraint("project_id", "name", name="uq_scorers_project_name"),
    )
    with op.batch_alter_table("scorers", schema=None) as batch:
        batch.create_index(batch.f("ix_scorers_project_id"), ["project_id"], unique=False)
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.add_column(sa.Column("scores_runs", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.drop_column("scores_runs")
    with op.batch_alter_table("scorers", schema=None) as batch:
        batch.drop_index(batch.f("ix_scorers_project_id"))
    op.drop_table("scorers")
