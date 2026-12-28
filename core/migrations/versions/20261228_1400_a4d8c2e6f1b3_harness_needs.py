"""
harness needs: what each project version's workflows need, and what a pool's machines lack of it.

`version_needs`: the harnesses the workflows of one version of a project need (`fact.core.harness_needs`).
`runner_heartbeats.secrets_missing`: the secrets the project's harness values reference that the machine lacks, by name.
`runs.choice`: the choice a chat's run started on. `tasks.routed_*`: the workflow `route` last chose for the task.

Additive: one table and nullable columns.

Revision ID: a4d8c2e6f1b3
Revises: f3b9d1c7e520
Create Date: 2026-12-28 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4d8c2e6f1b3"
down_revision: str | None = "f3b9d1c7e520"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "version_needs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.String(length=200), nullable=False),
        sa.Column("built_in", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("needs", sa.JSON(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name=op.f("fk_version_needs_project_id_projects")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_version_needs")),
        sa.UniqueConstraint("project_id", "version", name="uq_version_needs_project_version"),
    )
    op.add_column("runner_heartbeats", sa.Column("secrets_missing", sa.JSON(), nullable=True))
    op.add_column("runs", sa.Column("choice", sa.String(length=100), nullable=True))
    op.add_column("tasks", sa.Column("routed_workflow", sa.String(length=200), nullable=True))
    op.add_column("tasks", sa.Column("routed_build", sa.String(length=200), nullable=True))
    op.add_column("tasks", sa.Column("routed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for name in ("routed_at", "routed_build", "routed_workflow"):
        op.drop_column("tasks", name)
    op.drop_column("runs", "choice")
    op.drop_column("runner_heartbeats", "secrets_missing")
    op.drop_table("version_needs")
