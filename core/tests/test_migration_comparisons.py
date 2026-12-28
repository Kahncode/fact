"""The `comparisons` migration makes comparisons of the points with a forced variant, and leaves the fill the others."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import sqlalchemy as sa
from fact.core.benchmarks import BenchmarkFill, BenchmarkPoint, BenchmarkRun
from fact.core.comparison_data import ComparisonReport
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.db import database_url, render
from fact.core.migrate import upgrade
from fact.core.models import RunOutputRow
from fact.core.settings import Settings
from sqlalchemy.orm import Session

BEFORE = "b4e8c1d73f52"
COMPARISONS = "d3a6f8b1c9e5"
BEFORE_SETUPS, SETUPS = "a4d8c2e6f1b3", "a4c7e1b9d350"
NOW = datetime(2026, 12, 25, tzinfo=UTC)
TASK = "fact:acme/bench-2"


def _point(conn: sa.Connection, id_: int, config: str, variant: str | None, *, task: str = TASK) -> None:
    values = {"id": id_, "project_id": 1, "task_key": task, "config_version": config, "fact_version": "0.40.0"}
    values |= {"experiment": "tool" if variant else None, "variant": variant, "repetitions": 3}
    conn.execute(sa.insert(BenchmarkPoint).values(**values, created_at=NOW + timedelta(hours=id_)))


def _run(
    conn: sa.Connection, run_id: str, point: int, status: str = "finished", outcome: str | None = "succeeded"
) -> None:
    ended = NOW + timedelta(hours=point, minutes=30) if status == "finished" else None
    runs = sa.Table("runs", sa.MetaData(), autoload_with=conn)
    values = {"id": run_id, "workflow_id": run_id, "project_id": 1, "task_key": TASK, "workflow_type": "standard"}
    values |= {"status": status, "outcome": outcome, "created_at": NOW + timedelta(hours=point), "ended_at": ended}
    values |= {"machine_seconds": 0, "human_wait_seconds": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0}
    conn.execute(runs.insert().values(**values, human_touches=0))
    benched = sa.table("benchmark_runs", sa.column("run_id"), sa.column("point_id"), sa.column("scorers", sa.JSON))
    conn.execute(sa.insert(benched).values(run_id=run_id, point_id=point, scorers=["judge"]))


def _seed(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO organizations (id, name) VALUES (1, 'o')"))
    projects = sa.Table("projects", sa.MetaData(), autoload_with=conn)
    named = {"id": 1, "name": "acme", "home_repo": "o/acme", "organization_id": 1}
    fill = {
        column.name: NOW if isinstance(column.type, sa.DateTime) else 0
        for column in projects.columns
        if not column.nullable and column.server_default is None and column.name not in named
    }
    conn.execute(projects.insert().values(**named, **fill))
    # an older comparison left behind by a new version, then the timeline's point and the comparison going
    for id_, config, variant in ((1, "old", "on"), (2, "old", "default"), (3, "new", None), (4, "new", "on")):
        _point(conn, id_, config, variant)
    _point(conn, 5, "new", "default")
    _point(conn, 6, "new", None, task="fact:acme/bench-1")
    _run(conn, "old", 1)
    _run(conn, "done", 4)
    _run(conn, "going", 5, "running", None)
    conn.execute(
        sa.insert(BenchmarkFill).values(id=1, project_id=1, points=[3, 4, 5, 6], scorers=["judge"], started_at=NOW)
    )


def test_forced_points_become_comparisons_that_keep_their_runs_and_the_open_one_goes_on(tmp_path: Path) -> None:
    url = database_url(Settings(data_dir=tmp_path))
    upgrade(url, BEFORE)
    engine = sa.create_engine(render(url.set(drivername="sqlite")))
    try:
        with engine.begin() as conn:
            _seed(conn)

        upgrade(url, COMPARISONS)

        with Session(engine) as session:
            comparisons = sa.Table("comparisons", sa.MetaData(), autoload_with=engine)  # as that revision had it
            left, going = session.execute(sa.select(comparisons).order_by(comparisons.c.config_version.desc()))
            for each in (left, going):
                assert (each.experiment, each.variants, each.runs_each, each.scorers) == ("tool", ["on"], 3, ["judge"])
            assert (left.config_version, left.ending, going.config_version, going.ended_at) == (
                "old",
                "ended_early",
                "new",
                None,
            )
            assert left.end_reason
            tasks = session.execute(sa.select(ComparisonTask.comparison_id, ComparisonTask.task_key))
            assert sorted(tuple(row) for row in tasks) == sorted([(left.id, TASK), (going.id, TASK)])
            runs = dict(session.execute(sa.select(BenchmarkRun.run_id, BenchmarkRun.comparison_id)).all())
            assert runs == {"old": left.id, "done": going.id, "going": going.id}
            assert session.scalars(sa.select(BenchmarkFill.points)).one() == [3, 6]  # the timeline's alone
    finally:
        engine.dispose()


def test_a_comparison_made_before_setups_keeps_its_runs_and_its_report(tmp_path: Path) -> None:
    url = database_url(Settings(data_dir=tmp_path))
    upgrade(url, BEFORE)
    engine = sa.create_engine(render(url.set(drivername="sqlite")))
    report = {"next_step": "ship", "summary": "s", "report": "r"}
    old = {"best_variant": "on", "ranking": [{"variant": "on", "reason": "Cheaper."}]}
    try:
        with engine.begin() as conn:
            _seed(conn)
        upgrade(url, BEFORE_SETUPS)
        with engine.begin() as conn:
            conn.execute(sa.text("UPDATE runs SET pool = 'acme/cloud' WHERE id = 'old'"))
            conn.execute(sa.text("UPDATE runs SET pool = 'acme/studio' WHERE id != 'old'"))
            outputs = sa.Table("run_outputs", sa.MetaData(), autoload_with=conn)
            values = {"run_id": "old", "key": "report", "output_type": "report", "pushed": True, "created_at": NOW}
            conn.execute(outputs.insert().values(**values, updated_at=NOW, data=report | old))

        upgrade(url, SETUPS)

        with Session(engine) as session:
            rows = session.scalars(sa.select(Comparison).order_by(Comparison.config_version.desc()))
            assert [([(each.variant, each.pool) for each in row.setups], row.reference) for row in rows] == [
                ([("on", "acme/cloud"), ("default", "acme/cloud")], 1),
                ([("on", "acme/studio"), ("default", "acme/studio")], 1),
            ]
            stored = session.scalars(sa.select(RunOutputRow.data)).one()
            assert ComparisonReport.model_validate(stored).ranking[0].setup == "on"
    finally:
        engine.dispose()
