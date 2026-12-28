"""
Benchmark fills (`docs/spec/benchmarks.md`, Benchmarks): what runs a project's missing points.

A fill names points (`BenchmarkFill.points`) and runs their missing repetitions as background runs
(`fact.api.benchmark_starts`), one at a time per task, until every one is full. A project has at most one open: a
trigger during it adds its points to it. `fill` takes, for each benchmark task asked (every one not deleted, or one),
the latest point of the *current key*: the config version and fact version its runner last made current
(`BenchmarkState`, `record_current`); none yet makes one, with the project's `repetitions`. The fill keeps its points in
the order they run: what a person asked for (`RUN`) goes before the timeline's. A full point is never run again: the
same key gives the same setup. A `drift` fill makes a new point beside a full one of the current key, to measure what
changed outside the code. A point of another key is never filled (`still_fills`).

A fill keeps the timeline alone: a comparison's runs are its own (`fact.api.comparison_steps`), though its default's
are the current key's ordinary runs, on the point a fill would fill (`point_at`).

The triggers: a version made current that changed the key (`config`, `fact`), with `on_change`; the `drift` cron,
read at each of the foreman's passes (`drift_due`); Run on the Benchmarks view (`run`).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fact.api.benchmark_points import is_full, point_runs
from fact.core.benchmarks import (
    BenchmarkFill,
    BenchmarkPoint,
    BenchmarksConfig,
    BenchmarkState,
    BenchmarkTask,
    Forced,
)
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project
from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

log = get_logger(__name__)

CONFIG, FACT, DRIFT, RUN = "config", "fact", "drift", "run"  # what asked for a fill


class NoKeyError(Exception):
    """The project has no version made current yet: no key to fill."""


@dataclass(frozen=True)
class Key:
    config_version: str
    fact_version: str


def config_of(build_id: str) -> str | None:
    """Return the config version of a build id (`<factory SHA[:12]>+<config version>`); None when it has none."""
    _, plus, config = build_id.partition("+")
    return config if plus and config else None


async def state_of(session: AsyncSession, project_id: int) -> BenchmarkState:
    """Return the project's benchmark state, made (unflushed) when it has none."""
    state = await session.get(BenchmarkState, project_id)
    if state is None:
        state = BenchmarkState(project_id=project_id)
        session.add(state)
    return state


async def current_key(session: AsyncSession, project_id: int) -> Key | None:
    state = await session.get(BenchmarkState, project_id)
    if state is None or not state.config_version or not state.fact_version:
        return None
    return Key(state.config_version, state.fact_version)


async def record_current(session: AsyncSession, project: Project, config_version: str, fact_version: str) -> list[str]:
    """Record the key a version made current; return what changed (`config`, `fact`), [] for the same; commits."""
    state = await state_of(session, project.id)
    changed = [CONFIG] if state.config_version != config_version else []
    changed += [FACT] if state.fact_version != fact_version else []
    if changed:
        state.config_version, state.fact_version, state.current_at = config_version, fact_version, utcnow()
        log.info("benchmark_key_current", project=project.name, config=config_version, fact=fact_version)
    await session.commit()
    return changed


async def open_fill(session: AsyncSession, project_id: int) -> BenchmarkFill | None:
    query = select(BenchmarkFill).where(BenchmarkFill.project_id == project_id, BenchmarkFill.ended_at.is_(None))
    return await session.scalar(query.order_by(BenchmarkFill.id).limit(1))


def still_fills(point: BenchmarkPoint, key: Key) -> bool:
    """Whether a fill still runs the point at `key`: one of that key."""
    return (point.config_version, point.fact_version) == (key.config_version, key.fact_version)


async def fill(
    session: AsyncSession,
    project: Project,
    config: BenchmarksConfig,
    trigger: str,
    *,
    tasks: Sequence[str] | None = None,
) -> BenchmarkFill | None:
    """
    Add the current key's points of `tasks` (None: every benchmark task) to the project's open fill, else a new one.

    Return the fill, None when the project has no benchmark task to fill; `NoKeyError` without a current key. Commits.
    """
    key = await current_key(session, project.id)
    if key is None:
        msg = f"project {project.name} has no version made current yet: its benchmark runs would have no key"
        raise NoKeyError(msg)
    query = select(BenchmarkTask.task_key).where(
        BenchmarkTask.project_id == project.id, BenchmarkTask.deleted_at.is_(None)
    )
    keys = [k for k in await session.scalars(query.order_by(BenchmarkTask.id)) if tasks is None or k in tasks]
    if not keys:
        return None
    joined = await open_fill(session, project.id)
    points = [
        await point_at(session, project.id, task_key, key, repetitions=config.repetitions, drift=trigger == DRIFT)
        for task_key in keys
    ]
    if joined is None:
        joined = BenchmarkFill(project_id=project.id, points=[], triggers=[], scorers=[])
        session.add(joined)
    asked = [point.id for point in points]
    ordered = [*asked, *joined.points] if trigger == RUN else [*joined.points, *asked]
    joined.points = list(dict.fromkeys(ordered))
    joined.triggers = [*joined.triggers, trigger]
    joined.scorers = list(config.scorers)
    await session.commit()
    log.info("benchmark_fill", project=project.name, trigger=trigger, points=len(points), fill=joined.id)
    return joined


async def point_at(  # noqa: PLR0913 - the point's key
    session: AsyncSession,
    project_id: int,
    task_key: str,
    key: Key,
    *,
    repetitions: int,
    forced: Forced | None = None,
    drift: bool = False,
) -> BenchmarkPoint:
    """Return the task's latest point of the key (and the variant a comparison forces), a new one if none (on drift, if full)."""
    query = select(BenchmarkPoint).where(
        BenchmarkPoint.project_id == project_id,
        BenchmarkPoint.task_key == task_key,
        BenchmarkPoint.config_version == key.config_version,
        BenchmarkPoint.fact_version == key.fact_version,
        _same(BenchmarkPoint.experiment, forced.experiment if forced else None),
        _same(BenchmarkPoint.variant, forced.variant if forced else None),
    )
    latest = await session.scalar(query.order_by(BenchmarkPoint.id.desc()).limit(1))
    if latest is not None and not (drift and is_full(latest, (await point_runs(session, [latest]))[latest.id])):
        return latest
    point = BenchmarkPoint(
        project_id=project_id,
        task_key=task_key,
        config_version=key.config_version,
        fact_version=key.fact_version,
        experiment=forced.experiment if forced else None,
        variant=forced.variant if forced else None,
        repetitions=repetitions,
    )
    session.add(point)
    await session.flush()
    return point


def _same(column: InstrumentedAttribute[str | None], value: str | None) -> ColumnElement[bool]:
    return column.is_(None) if value is None else column == value
