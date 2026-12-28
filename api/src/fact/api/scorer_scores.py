"""
One of a scorer's scores on its page (`docs/spec/experiments.md`, The Improve tab): over time, and run by run.

A run the scorer scored more than once counts once, by its latest value of that score, whatever the scorer's version
(`_latest`), as a benchmark's scores do (`fact.api.benchmark_points`).

`score_weeks` gives each week (from its Monday, UTC) of the last `WEEKS_DAYS` days the median, lowest and highest value
over the live runs that ended in it: by the run's end, not the score's, so that scoring past runs fills the weeks they
ran in. A dry run, a benchmark's included, is not live. The database works them out, so no value is read here.

`scored_runs` lists every run scored, benchmark runs too, a page at a time.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any

from fact.api.benchmark_points import PointSpread
from fact.api.tracker_links import task_url
from fact.core.model_columns import utcnow
from fact.core.models import Run, RunScore
from fact.core.scorers import ScorerRow
from fact.core.task_mirror_models import MirroredTask
from pydantic import BaseModel
from sqlalchemy import Subquery, case, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

WEEKS_DAYS = 90
RUNS_PAGE = 30
MAX_RUNS_PAGE = 100


class ScoredOrder(StrEnum):
    LATEST = "latest"  # the last scored first
    LOWEST = "lowest"
    HIGHEST = "highest"


class ScoreWeek(BaseModel):
    """A week's live runs by one score; no `spread` when none of them has it."""

    week: date  # its Monday
    spread: PointSpread | None = None


class ScoredRun(BaseModel):
    run_id: str
    task_key: str
    task_title: str | None = None  # its mirror row's, once mirrored
    task_url: str | None = None  # its page in its tracker; None for an internal task
    value: float
    note: str | None = None  # a judge's reason, whole
    recorded_at: datetime


class ScoredRunPage(BaseModel):
    runs: list[ScoredRun]
    total: int  # the runs that have the score


def _latest(scorer: ScorerRow, score: str) -> Subquery:
    """Select the project's runs with the scorer's `score`: `place` 1 is each run's latest value."""
    newest = (RunScore.recorded_at.desc(), RunScore.id.desc())
    return (
        select(RunScore.id, func.row_number().over(partition_by=RunScore.run_id, order_by=newest).label("place"))
        .join(Run, Run.id == RunScore.run_id)
        .where(Run.project_id == scorer.project_id, RunScore.scorer == scorer.name, RunScore.name == score)
        .subquery()
    )


def _mondays(since: datetime, until: datetime) -> list[datetime]:
    """Return the start of each week from the one `since` is in to the one `until` is in."""
    day = since.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    first = day - timedelta(days=day.weekday())
    return [first + timedelta(weeks=n) for n in range((until - first).days // 7 + 1)]


def _spreads(latest: Subquery, since: datetime, mondays: Sequence[datetime]) -> Any:  # noqa: ANN401 - a typed Select
    """Select each week's place in `mondays` with its live runs' median, lowest and highest value and their count."""
    later = [(Run.ended_at < monday, literal(n)) for n, monday in enumerate(mondays[1:])]
    week = case(*later, else_=literal(len(mondays) - 1)) if later else literal(0)
    values = (
        select(RunScore.value, week.label("week"))
        .join(latest, latest.c.id == RunScore.id)
        .join(Run, Run.id == RunScore.run_id)
        .where(latest.c.place == 1, Run.dry.is_(False), Run.ended_at >= since)
        .subquery()
    )
    ranked = select(
        values.c.week,
        values.c.value,
        func.row_number().over(partition_by=values.c.week, order_by=values.c.value).label("rank"),
        func.count().over(partition_by=values.c.week).label("runs"),
    ).subquery()
    # the middle value of an odd count (2 x rank = runs + 1), the mean of the two middle ones of an even count
    middle = (ranked.c.rank * 2).in_([ranked.c.runs, ranked.c.runs + 1, ranked.c.runs + 2])
    return select(
        ranked.c.week,
        func.avg(case((middle, ranked.c.value))),
        func.min(ranked.c.value),
        func.max(ranked.c.value),
        func.count(),
    ).group_by(ranked.c.week)


async def score_weeks(session: AsyncSession, scorer: ScorerRow, score: str) -> list[ScoreWeek]:
    """Return every week of the last `WEEKS_DAYS` days, oldest first, with its live runs' spread of the score."""
    now = utcnow()
    since = now - timedelta(days=WEEKS_DAYS)
    mondays = _mondays(since, now)
    rows = await session.execute(_spreads(_latest(scorer, score), since, mondays))
    found = {
        week: PointSpread(median=median, low=low, high=high, count=count) for week, median, low, high, count in rows
    }
    return [ScoreWeek(week=monday.date(), spread=found.get(n)) for n, monday in enumerate(mondays)]


async def scored_runs(  # noqa: PLR0913 - what the page asks for
    session: AsyncSession, scorer: ScorerRow, score: str, order: ScoredOrder, *, limit: int, offset: int
) -> ScoredRunPage:
    """Return a page of the runs that have the score, by their latest value of it, and how many there are."""
    latest = _latest(scorer, score)
    newest = (RunScore.recorded_at.desc(), RunScore.id.desc())
    orders = {
        ScoredOrder.LATEST: newest,
        ScoredOrder.LOWEST: (RunScore.value, *newest),
        ScoredOrder.HIGHEST: (RunScore.value.desc(), *newest),
    }
    query = (
        select(Run.id, Run.task_key, MirroredTask.title, RunScore.value, RunScore.note, RunScore.recorded_at)
        .join(latest, latest.c.id == RunScore.id)
        .join(Run, Run.id == RunScore.run_id)
        .outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
        .where(latest.c.place == 1)
        .order_by(*orders[order])
        .limit(limit)
        .offset(offset)
    )
    total = await session.scalar(select(func.count()).select_from(latest).where(latest.c.place == 1)) or 0
    runs = [
        ScoredRun(
            run_id=run_id,
            task_key=key,
            task_title=title,
            task_url=task_url(key),
            value=value,
            note=note,
            recorded_at=recorded_at,
        )
        for run_id, key, title, value, note, recorded_at in await session.execute(query)
    ]
    return ScoredRunPage(runs=runs, total=total)
