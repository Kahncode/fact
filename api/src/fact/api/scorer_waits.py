"""
A scorer's *waiting runs* (`docs/spec/experiments.md`, Scorers), read from state.

An ended run of the scorer's project (a run that started; never a scoring run nor a built-in one) waits for the scorer when something asks
for it and the scorer's current version has not scored it (no score of that scorer and version names it):

- its `sample` rate, by a hash of scorer and run (`fact.core.scorers.sampled`), for the runs that ended since the
  scorer appeared;
- a stored Score past runs range (`ScorerRow.ranges`), for the runs that ended in it;
- an experiment its project declares that lists it (`ExperimentConfig.scorers`), for every live run exposed to it, in
  both arms (`experiments`, from the project's config, `scoring_starts`);
- the project's benchmark settings listing it (`benchmarks.scorers`), for every benchmark run, as its fill recorded
  them (`BenchmarkRun.scorers`).

Oldest ended first. A run the scorer gave no scores for keeps waiting, so a later batch takes it again, until
`MAX_TRIES` scoring runs of its current version that answered (ended `succeeded` or `nothing_to_do`) were given it
(`runs.scores_runs`): then it is left unscored, so a run the scorer always skips (one that left no result) never keeps
starting scoring runs nor holds back the runs after it. A scoring run that failed spends no try: the failure cap holds
its scorer task instead (`fact.api.scoring_starts`).
"""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from fact.core.benchmarks import BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.exposures import RunExposure
from fact.core.models import Run
from fact.core.score_models import RunScore
from fact.core.scorers import ScorerRow, sampled
from sqlalchemy import ColumnElement, and_, exists, false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

MAX_TRIES = 2  # answered scoring runs of the scorer's version given a run before it stops waiting
ANSWERED = (RunOutcome.SUCCEEDED, RunOutcome.NOTHING_TO_DO)
SCAN = 2000  # ended runs read per call at most, oldest first, before the sample is applied


def _ranges(scorer: ScorerRow) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = []
    for each in scorer.ranges or []:
        start, end = _when(each, "start"), _when(each, "end")
        if start is not None and end is not None:
            found.append(and_(Run.ended_at >= start, Run.ended_at <= end))
    return found


def _when(each: dict[str, Any], key: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(each[key]))
    except KeyError, ValueError:
        return None


async def tried_out(session: AsyncSession, scorer: ScorerRow) -> set[str]:
    """Return the runs `MAX_TRIES` answered scoring runs of the scorer's current version were given (scored or not)."""
    query = select(Run.scores_runs).where(
        Run.project_id == scorer.project_id,
        Run.task_key == scorer.task_key,
        Run.trigger == RunTrigger.SCORE,
        Run.status == RunStatus.FINISHED,
        Run.outcome.in_(ANSWERED),
        Run.config_version == scorer.version,
    )
    tries = Counter(run_id for given in await session.scalars(query) for run_id in given or [])
    return {run_id for run_id, count in tries.items() if count >= MAX_TRIES}


def _exposed(experiments: Sequence[str]) -> ColumnElement[bool]:
    """Select a live run exposed to one of `experiments`: a dry run is never part of an experiment's arms."""
    if not experiments:
        return false()
    exposed = exists().where(RunExposure.run_id == Run.id, RunExposure.experiment.in_(experiments))
    return and_(exposed, Run.dry.is_(False))


async def benchmark_runs(session: AsyncSession, scorer: ScorerRow) -> list[str]:
    """Return the ids of the project's benchmark runs whose fill listed the scorer."""
    query = (
        select(BenchmarkRun.run_id, BenchmarkRun.scorers)
        .join(Run, Run.id == BenchmarkRun.run_id)
        .where(Run.project_id == scorer.project_id)
    )
    return [run_id for run_id, scorers in await session.execute(query) if scorer.name in (scorers or [])]


async def waiting_runs(
    session: AsyncSession, scorer: ScorerRow, limit: int | None = None, experiments: Sequence[str] = ()
) -> list[str]:
    """
    Return the ids of the scorer's waiting runs, oldest ended first, at most `limit` (its `batch` by default).

    `experiments`: the experiments of its project that list the scorer, whose exposed runs all wait for it.
    """
    limit = scorer.batch if limit is None else limit
    ranges = _ranges(scorer)
    in_range = or_(*ranges) if ranges else false()
    since = Run.ended_at >= scorer.created_at if scorer.sample > 0 else false()
    exposed = _exposed(experiments)
    benched = await benchmark_runs(session, scorer)
    asked = Run.id.in_(benched) if benched else false()
    given_up = await tried_out(session, scorer)
    scored = exists().where(
        RunScore.run_id == Run.id, RunScore.scorer == scorer.name, RunScore.scorer_version == scorer.version
    )
    query = (
        select(Run.id, or_(in_range, exposed, asked).label("asked"))
        .where(
            Run.project_id == scorer.project_id,
            Run.status == RunStatus.FINISHED,
            Run.ended_at.is_not(None),
            Run.started_at.is_not(None),
            Run.trigger != RunTrigger.SCORE,  # a scoring run is never scored
            Run.built_in.is_(False),  # nor a run of a built-in workflow (`fact.core.builtin_workflows`)
            or_(in_range, exposed, asked, since),
            ~scored,
            Run.id.not_in(given_up),
        )
        .order_by(Run.ended_at, Run.id)
        .limit(SCAN)
    )
    found: list[str] = []
    for run_id, listed in await session.execute(query):
        if listed or sampled(scorer.name, run_id, scorer.sample):
            found.append(run_id)
            if len(found) >= limit:
                break
    return found
