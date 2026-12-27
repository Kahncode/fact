"""
comparisons: a comparison is a thing of its own, no more points of the project's fill (`fact.core.comparisons`).

The points with a forced variant become comparisons, with the runs they have: those of the open fill of one experiment
become one that goes on, and leave the fill; the others become one per version, finished, or ended early when their
runs were never all done. Their points stay: a run references its point, and a comparison's runs are found through what
they ran.

Additive: new tables and a nullable column; the open fill's list of points loses the forced ones.

Revision ID: d3a6f8b1c9e5
Revises: b4e8c1d73f52
Create Date: 2026-12-25 13:00:00.000000
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "d3a6f8b1c9e5"
down_revision: str | None = "b4e8c1d73f52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ABANDONED = "Its runs were not all done when the benchmarks moved on to a new version."
_WHEN = sa.DateTime(timezone=True)

POINTS = sa.table(
    "benchmark_points",
    *(sa.column(name, sa.Integer) for name in ("id", "project_id", "repetitions")),
    *(sa.column(name, sa.String) for name in ("task_key", "config_version", "fact_version", "experiment", "variant")),
    sa.column("created_at", _WHEN),
)
FILLS = sa.table(
    "benchmark_fills",
    sa.column("id", sa.Integer),
    sa.column("points", sa.JSON),
    sa.column("scorers", sa.JSON),
    sa.column("ended_at", _WHEN),
)
BENCHMARK_RUNS = sa.table(
    "benchmark_runs",
    sa.column("run_id", sa.String),
    sa.column("point_id", sa.Integer),
    sa.column("scorers", sa.JSON),
    sa.column("comparison_id", sa.Integer),
)
RUNS = sa.table(
    "runs",
    *(sa.column(name, sa.String) for name in ("id", "status", "outcome")),
    *(sa.column(name, _WHEN) for name in ("created_at", "started_at", "ended_at")),
)
COMPARISONS = sa.table(
    "comparisons",
    *(sa.column(name, sa.Integer) for name in ("id", "project_id", "runs_each")),
    *(sa.column(name, sa.String) for name in ("experiment", "config_version", "fact_version", "ending", "end_reason")),
    *(sa.column(name, sa.JSON) for name in ("variants", "scorers")),
    *(sa.column(name, _WHEN) for name in ("started_at", "ended_at")),
)
TASKS = sa.table("comparison_tasks", sa.column("comparison_id", sa.Integer), sa.column("task_key", sa.String))


def upgrade() -> None:
    op.create_table(
        "comparisons",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("experiment", sa.String(length=100), nullable=False),
        sa.Column("variants", sa.JSON(), nullable=False),
        sa.Column("runs_each", sa.Integer(), nullable=False),
        sa.Column("scorers", sa.JSON(), nullable=False),
        sa.Column("config_version", sa.String(length=64), nullable=False),
        sa.Column("fact_version", sa.String(length=32), nullable=False),
        sa.Column("started_by_user", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ending", sa.String(length=20), nullable=True),
        sa.Column("end_reason", sa.Text(), nullable=True),
        sa.Column("stopped_by_user", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name=op.f("fk_comparisons_project_id_projects")),
        sa.ForeignKeyConstraint(["started_by_user"], ["users.id"], name=op.f("fk_comparisons_started_by_user_users")),
        sa.ForeignKeyConstraint(["stopped_by_user"], ["users.id"], name=op.f("fk_comparisons_stopped_by_user_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comparisons")),
    )
    op.create_index(op.f("ix_comparisons_project_id"), "comparisons", ["project_id"], unique=False)
    op.create_table(
        "comparison_tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("comparison_id", sa.Integer(), nullable=False),
        sa.Column("task_key", sa.String(length=300), nullable=False),
        sa.Column("left_out", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["comparison_id"], ["comparisons.id"], name=op.f("fk_comparison_tasks_comparison_id_comparisons")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comparison_tasks")),
        sa.UniqueConstraint("comparison_id", "task_key", name="uq_comparison_tasks_comparison_task"),
    )
    op.create_index(op.f("ix_comparison_tasks_task_key"), "comparison_tasks", ["task_key"], unique=False)
    with op.batch_alter_table("benchmark_runs", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "comparison_id",
                sa.Integer(),
                sa.ForeignKey("comparisons.id", name="fk_benchmark_runs_comparison_id_comparisons"),
                nullable=True,
            )
        )
    _carry_over(op.get_bind())


def _carry_over(bind: sa.Connection) -> None:
    """Make the comparisons of the points with a forced variant, and take those points out of the open fills."""
    points = bind.execute(sa.select(POINTS).where(POINTS.c.experiment.is_not(None)).order_by(POINTS.c.id)).all()
    fills = bind.execute(sa.select(FILLS).where(FILLS.c.ended_at.is_(None))).all()
    filling = {point_id: fill for fill in fills for point_id in fill.points}
    grouped: dict[tuple[Any, ...], list[Any]] = {}
    for point in points:
        version = () if point.id in filling else (point.config_version, point.fact_version)
        grouped.setdefault((point.project_id, point.experiment, *version), []).append(point)
    for group in grouped.values():
        fill = filling.get(group[0].id)
        _comparison(bind, group, fill.scorers if fill is not None else None)
    forced = {point.id for point in points}
    for fill in fills:
        kept = [point_id for point_id in fill.points if point_id not in forced]
        if kept != fill.points:
            bind.execute(sa.update(FILLS).where(FILLS.c.id == fill.id).values(points=kept))


def _comparison(bind: sa.Connection, points: list[Any], scorers: list[str] | None) -> None:
    """Make one comparison of `points`; `scorers`, its open fill's, None when no fill runs them any more."""
    ids = [point.id for point in points]
    of_points = sa.select(RUNS, BENCHMARK_RUNS.c.point_id, BENCHMARK_RUNS.c.scorers).join(
        BENCHMARK_RUNS, BENCHMARK_RUNS.c.run_id == RUNS.c.id
    )
    runs = bind.execute(of_points.where(BENCHMARK_RUNS.c.point_id.in_(ids)).order_by(RUNS.c.created_at)).all()
    whole = _whole(points, runs)
    # one whose last runs still go ends as any other, once they do (`fact.api.comparison_steps`)
    going = scorers is not None or (whole and any(run.status != "finished" for run in runs))
    ending = None if going else ("finished" if whole else "ended_early")
    listed = scorers if scorers is not None else next((run.scorers for run in reversed(runs)), [])
    newest = max(points, key=lambda point: point.id)
    started: datetime = min(point.created_at for point in points)
    comparison_id = bind.scalar(
        sa.insert(COMPARISONS)
        .values(
            project_id=newest.project_id,
            experiment=newest.experiment,
            variants=list(dict.fromkeys(point.variant for point in points if point.variant != "default")),
            runs_each=max(point.repetitions for point in points),
            scorers=listed,
            config_version=newest.config_version,
            fact_version=newest.fact_version,
            started_at=started,
            ended_at=None if going else max([started, *(run.ended_at for run in runs if run.ended_at is not None)]),
            ending=ending,
            end_reason=ABANDONED if ending == "ended_early" else None,
        )
        .returning(COMPARISONS.c.id)
    )
    tasks = dict.fromkeys(point.task_key for point in points)
    bind.execute(sa.insert(TASKS), [{"comparison_id": comparison_id, "task_key": key} for key in tasks])
    bind.execute(
        sa.update(BENCHMARK_RUNS).where(BENCHMARK_RUNS.c.point_id.in_(ids)).values(comparison_id=comparison_id)
    )


def _whole(points: list[Any], runs: list[Any]) -> bool:
    """Whether each task ran each variant as often as asked, the runs stopped or never started left out."""
    count = {point.id: 0 for point in points}
    for run in runs:
        started = run.status != "finished" or run.started_at is not None or run.ended_at is not None
        if started and run.outcome != "stopped":
            count[run.point_id] += 1
    return all(count[point.id] >= point.repetitions for point in points)


def downgrade() -> None:
    with op.batch_alter_table("benchmark_runs", schema=None) as batch:
        batch.drop_column("comparison_id")
    op.drop_index(op.f("ix_comparison_tasks_task_key"), table_name="comparison_tasks")
    op.drop_table("comparison_tasks")
    op.drop_index(op.f("ix_comparisons_project_id"), table_name="comparisons")
    op.drop_table("comparisons")
