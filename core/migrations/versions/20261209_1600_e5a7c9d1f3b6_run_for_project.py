"""
run for project: `runs.for_project_id`, the project a factory run works for (AI edit): its pool, its cost, its access.

Additive: one nullable column on `runs`, with its foreign key and index.

Revision ID: e5a7c9d1f3b6
Revises: d4f6b8c0e2a5
Create Date: 2026-12-09 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5a7c9d1f3b6"
down_revision: str | None = "d4f6b8c0e2a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "for_project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", name="fk_runs_for_project_id_projects"),
                nullable=True,
            )
        )
    op.create_index(op.f("ix_runs_for_project_id"), "runs", ["for_project_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_runs_for_project_id"), table_name="runs")
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.drop_column("for_project_id")
