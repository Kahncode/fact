"""
runs built in: a run records that its workflow is one of fact's built-in workflows (`runs.built_in`).

`docs/adr/2026-12-23-fact-never-computes-for-a-project.md`: AI edit, an analysis and a gate's chat are runs of the
project they work on, on its runner and in its namespace, so no run works for another project. `runs.for_project_id`,
`runs.factory_pool` and a task's subject (`tasks.subject`) go; no data is kept.

Breaking (it drops columns): an older generation's worker and API read them.

Revision ID: a1c3e5b7d9f2
Revises: a7c9e1b3d5f6
Create Date: 2026-12-23 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1c3e5b7d9f2"
down_revision: str | None = "a7c9e1b3d5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
breaking = True


def upgrade() -> None:
    op.drop_index(op.f("ix_runs_for_project_id"), table_name="runs")
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.drop_column("for_project_id")
        batch.drop_column("factory_pool")
        batch.add_column(sa.Column("built_in", sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.drop_column("subject")


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.add_column(sa.Column("subject", sa.String(length=200), nullable=True))
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.drop_column("built_in")
        batch.add_column(sa.Column("factory_pool", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.add_column(
            sa.Column(
                "for_project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", name="fk_runs_for_project_id_projects"),
                nullable=True,
            )
        )
    op.create_index(op.f("ix_runs_for_project_id"), "runs", ["for_project_id"], unique=False)
