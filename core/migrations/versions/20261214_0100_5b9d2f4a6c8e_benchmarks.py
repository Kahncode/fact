"""
benchmarks: benchmark tasks, their points, runs and fills, and each project's current key (`fact.core.benchmarks`).

Additive: new tables only.

Revision ID: 5b9d2f4a6c8e
Revises: c8e1f3a5b7d9
Create Date: 2026-12-14 01:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5b9d2f4a6c8e"
down_revision: str | None = "c8e1f3a5b7d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _project_id(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name=op.f(f"fk_{table}_project_id_projects"))


def _index(table: str, column: str) -> None:
    with op.batch_alter_table(table, schema=None) as batch:
        batch.create_index(batch.f(f"ix_{table}_{column}"), [column], unique=False)


def upgrade() -> None:
    op.create_table(
        "benchmark_tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_key", sa.String(length=300), nullable=False),
        sa.Column("base_sha", sa.JSON(), nullable=False),
        sa.Column("copied_from", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        _project_id("benchmark_tasks"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_tasks")),
        sa.UniqueConstraint("task_key", name=op.f("uq_benchmark_tasks_task_key")),
    )
    _index("benchmark_tasks", "project_id")
    op.create_table(
        "benchmark_points",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_key", sa.String(length=300), nullable=False),
        sa.Column("config_version", sa.String(length=64), nullable=False),
        sa.Column("fact_version", sa.String(length=32), nullable=False),
        sa.Column("experiment", sa.String(length=100), nullable=True),
        sa.Column("variant", sa.String(length=100), nullable=True),
        sa.Column("repetitions", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        _project_id("benchmark_points"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_points")),
    )
    _index("benchmark_points", "project_id")
    _index("benchmark_points", "task_key")
    op.create_table(
        "benchmark_runs",
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("point_id", sa.Integer(), nullable=False),
        sa.Column("scorers", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_benchmark_runs_run_id_runs")),
        sa.ForeignKeyConstraint(
            ["point_id"], ["benchmark_points.id"], name=op.f("fk_benchmark_runs_point_id_benchmark_points")
        ),
        sa.PrimaryKeyConstraint("run_id", name=op.f("pk_benchmark_runs")),
    )
    _index("benchmark_runs", "point_id")
    op.create_table(
        "benchmark_fills",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("points", sa.JSON(), nullable=False),
        sa.Column("triggers", sa.JSON(), nullable=False),
        sa.Column("scorers", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        _project_id("benchmark_fills"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_fills")),
    )
    _index("benchmark_fills", "project_id")
    op.create_table(
        "benchmark_states",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("config_version", sa.String(length=64), nullable=True),
        sa.Column("fact_version", sa.String(length=32), nullable=True),
        sa.Column("current_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("drift_at", sa.DateTime(timezone=True), nullable=True),
        _project_id("benchmark_states"),
        sa.PrimaryKeyConstraint("project_id", name=op.f("pk_benchmark_states")),
    )


def downgrade() -> None:
    op.drop_table("benchmark_states")
    for table, columns in (
        ("benchmark_fills", ["project_id"]),
        ("benchmark_runs", ["point_id"]),
        ("benchmark_points", ["project_id", "task_key"]),
        ("benchmark_tasks", ["project_id"]),
    ):
        with op.batch_alter_table(table, schema=None) as batch:
            for column in columns:
                batch.drop_index(batch.f(f"ix_{table}_{column}"))
        op.drop_table(table)
