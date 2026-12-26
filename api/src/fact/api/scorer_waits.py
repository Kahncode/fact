"""
A scorer's *waiting runs* (`docs/spec/experiments.md`, What asks for scores), read from state.

An ended run of the scorer's project (a run that started; never a scoring run nor a built-in one) waits for the scorer
when something asks for it, until that ask had it scored once, whatever the scorer's version was:

- the scorer's `sample` rate, by a hash of scorer and run (`fact.core.scorers.sampled`), for the runs that ended since
  the scorer appeared, and the project's benchmark settings listing it (`benchmarks.scorers`), for every benchmark run,
  as its fill recorded them (`BenchmarkRun.scorers`): each until the scorer has scored it;
- a stored Score past runs range (`ScorerRow.ranges`), for the runs that ended in it and that the scorer's version had
  not scored when the person asked: each until it is scored after that;
- an analysis waiting for its scorers (`AnalysisRequest`, `fact.api.analysis_requests`), for the experiment's runs that
  had ended when it was asked and that the scorer has never scored (`analysed_runs`); or a comparison's report, for the
  runs that count for the comparison, those done before it that no benchmark setting had scored included.

So a new config version, which is a new version of every scorer, asks for nothing.

Oldest ended first. A run the scorer gave no scores for keeps waiting, so a later batch takes it again, until
`MAX_TRIES` scoring runs that answered (ended `succeeded` or `nothing_to_do`) were given it (`scoring_run_targets`):
then it is left unscored, so a run the scorer always skips (one that left no result) never keeps starting scoring runs
nor holds back the runs after it. Tries count across versions; a person's ask (a range, an experiment's analysis) counts those
since it. A scoring run that failed spends no try: the failure cap holds its scorer task instead
(`fact.api.scoring_starts`).

A sample is applied to `SCAN` ended runs at a time. `advance_sample` stores on the scorer how far it got, past the runs
it left out, so they never fill the read for good; `waiting_runs` reads on from there and writes nothing.
"""

from datetime import datetime, timedelta
from itertools import islice, takewhile
from typing import Any

from fact.api.comparison_runs import counted_ids, scope_by_id
from fact.core.analysis_models import AnalysisRequest
from fact.core.benchmarks import BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.exposures import RunExposure
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.score_models import RunScore, ScoringRunTarget
from fact.core.scorers import ScorerRow, sampled
from sqlalchemy import ColumnElement, Select, and_, exists, false, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

MAX_TRIES = 2  # answered scoring runs given a run before it stops waiting
ANSWERED = (RunOutcome.SUCCEEDED, RunOutcome.NOTHING_TO_DO)
SCAN = 2000  # ended runs a sample is applied to per call at most, oldest first
SETTLED = timedelta(hours=1)  # a sample never moves past runs ended since: another machine's clock may be behind


def _scorable(project_id: int) -> ColumnElement[bool]:
    """Select the project's ended runs a scorer may score."""
    return and_(
        Run.project_id == project_id,
        Run.status == RunStatus.FINISHED,
        Run.ended_at.is_not(None),
        Run.started_at.is_not(None),
        Run.trigger != RunTrigger.SCORE,  # a scoring run is never scored
        Run.built_in.is_(False),  # nor a run of a built-in workflow (`fact.core.builtin_workflows`)
    )


def _never_scored(scorer: ScorerRow) -> ColumnElement[bool]:
    return ~exists().where(RunScore.run_id == Run.id, RunScore.scorer == scorer.name)


def _tries_left(scorer: ScorerRow, since: datetime | None = None) -> ColumnElement[bool]:
    """Select the runs fewer than `MAX_TRIES` answered scoring runs of the scorer were given, those made `since` alone."""
    scoring = aliased(Run)
    given = (
        select(func.count())
        .select_from(ScoringRunTarget)
        .join(scoring, scoring.id == ScoringRunTarget.scoring_run_id)
        .where(
            ScoringRunTarget.run_id == Run.id,
            scoring.task_key == scorer.task_key,
            scoring.status == RunStatus.FINISHED,
            scoring.outcome.in_(ANSWERED),
        )
        .correlate(Run)
    )
    if since is not None:
        given = given.where(scoring.created_at >= since)
    return given.scalar_subquery() < MAX_TRIES


def _in_ranges(scorer: ScorerRow) -> ColumnElement[bool]:
    """Select the runs a Score past runs range covers and has not had scored."""
    found: list[ColumnElement[bool]] = []
    for each in scorer.ranges or []:
        start, end, asked_at = _when(each, "start"), _when(each, "end"), _when(each, "asked_at")
        if start is None or end is None or asked_at is None:
            continue
        scored = exists().where(
            RunScore.run_id == Run.id,
            RunScore.scorer == scorer.name,
            or_(RunScore.scorer_version == each.get("version"), RunScore.recorded_at >= asked_at),
        )
        found.append(and_(Run.ended_at >= start, Run.ended_at <= end, ~scored, _tries_left(scorer, asked_at)))
    return or_(false(), *found)


def _when(each: dict[str, Any], key: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(each[key]))
    except KeyError, ValueError:
        return None


def analysed_runs(experiment: str, asked_at: datetime) -> ColumnElement[bool]:
    """
    Select what an analysis of `experiment` asked for at `asked_at` has scored, whichever scorer.

    The live runs that had ended: those exposed to it, in both arms, and those forced into it (Run on a task). One
    exposed to it but forced into another experiment is in neither (`fact.api.experiments`).
    """
    exposed = exists().where(RunExposure.run_id == Run.id, RunExposure.experiment == experiment)
    return and_(
        Run.dry.is_(False),
        Run.ended_at <= asked_at,
        or_(Run.forced_experiment == experiment, and_(Run.forced_experiment.is_(None), exposed)),
    )


async def _covered(session: AsyncSession, request: AnalysisRequest) -> ColumnElement[bool]:
    """Select the runs the analysis reads: the experiment's, or those that count for the comparison."""
    if request.comparison_id is None:
        return analysed_runs(request.experiment, request.requested_at)
    counted = counted_ids(await scope_by_id(session, request.comparison_id)).subquery()
    return Run.id.in_(select(counted.c.run_id))


def _to_analyse(scorer: ScorerRow, request: AnalysisRequest, covered: ColumnElement[bool]) -> ColumnElement[bool]:
    # a benchmark run had its tries as it ended, before the comparison's report was asked
    since = request.requested_at if request.comparison_id is None else None
    return and_(covered, _never_scored(scorer), _tries_left(scorer, since))


async def runs_to_analyse(session: AsyncSession, request: AnalysisRequest, scorers: list[ScorerRow]) -> int:
    """Count the runs the analysis waits for: those one of `scorers` has left to score, and a comparison's still going."""
    covered = await _covered(session, request)
    to_score = or_(false(), *(_to_analyse(scorer, request, covered) for scorer in scorers))
    left = and_(_scorable(request.project_id), to_score)
    if request.comparison_id is not None:
        left = or_(left, and_(covered, Run.status != RunStatus.FINISHED))
    query = select(func.count()).select_from(Run).where(left)
    return await session.scalar(query) or 0


async def waiting_requests(session: AsyncSession, project_id: int) -> list[AnalysisRequest]:
    """Return the project's analyses that wait for their scorers, oldest first."""
    query = select(AnalysisRequest).where(AnalysisRequest.project_id == project_id, AnalysisRequest.run_id.is_(None))
    return list(await session.scalars(query.order_by(AnalysisRequest.id)))


async def _benchmark_runs(session: AsyncSession, scorer: ScorerRow) -> list[str]:
    """Return the ids of the project's benchmark runs whose fill listed the scorer and that wait for it."""
    query = (
        select(BenchmarkRun.run_id, BenchmarkRun.scorers)
        .join(Run, Run.id == BenchmarkRun.run_id)
        .where(_scorable(scorer.project_id), _never_scored(scorer), _tries_left(scorer))
    )
    return [run_id for run_id, scorers in await session.execute(query) if scorer.name in (scorers or [])]


async def waiting_runs(session: AsyncSession, scorer: ScorerRow, limit: int | None = None) -> list[str]:
    """Return the ids of the scorer's waiting runs, oldest ended first, at most `limit` (its `batch` by default)."""
    limit = scorer.batch if limit is None else limit
    requests = [each for each in await waiting_requests(session, scorer.project_id) if scorer.name in each.scorers]
    benched = await _benchmark_runs(session, scorer)
    asked = or_(
        Run.id.in_(benched) if benched else false(),
        _in_ranges(scorer),
        *[_to_analyse(scorer, request, await _covered(session, request)) for request in requests],
    )
    ended = select(Run.ended_at, Run.id).where(_scorable(scorer.project_id)).order_by(Run.ended_at, Run.id)
    found = {(ended_at, run_id) for ended_at, run_id in await session.execute(ended.where(asked).limit(limit))}
    if scorer.sample > 0:
        found.update(await _sampled_runs(session, scorer, ended, limit))
    return [run_id for _, run_id in sorted(found)[:limit]]


async def _sampled_runs(
    session: AsyncSession, scorer: ScorerRow, ended: Select[tuple[datetime | None, str]], limit: int
) -> list[tuple[datetime | None, str]]:
    """
    Return the first `limit` of the `ended` runs the scorer's sample takes, among `SCAN` from where it got to.

    The runs the sample leaves out are never scored, so they stay in this scan until `advance_sample` passes them: it
    is apart from the runs asked for, which they would otherwise hide.
    """
    unread = _unread(scorer)
    if _sample_read(scorer) and scorer.sample_read_open:
        unread = or_(unread, Run.id.in_(scorer.sample_read_open))
    since = and_(Run.ended_at >= scorer.created_at, unread, _never_scored(scorer), _tries_left(scorer))
    rows = await session.execute(ended.where(since).limit(SCAN))
    taken = ((ended_at, run_id) for ended_at, run_id in rows if sampled(scorer.name, run_id, scorer.sample))
    return list(islice(taken, limit))


def _sample_read(scorer: ScorerRow) -> bool:
    """Whether how far the sample got holds for the scorer's rate: a changed rate starts again from its creation."""
    return scorer.sample_read_rate == scorer.sample


def _unread(scorer: ScorerRow) -> ColumnElement[bool]:
    """Select the runs that ended after the last one the sample passed, in the order (`ended_at`, `id`)."""
    ended_at, run_id = scorer.sample_read_ended_at, scorer.sample_read_run_id
    if not _sample_read(scorer) or ended_at is None or run_id is None:
        return Run.ended_at.is_not(None)
    return or_(Run.ended_at > ended_at, and_(Run.ended_at == ended_at, Run.id > run_id))


async def advance_sample(session: AsyncSession, scorer: ScorerRow) -> None:
    """
    Move how far the scorer's sample got past up to `SCAN` runs that no longer wait for it; commits.

    It stops before the first sampled run that still waits. A run's end can be recorded late, with a time already
    passed: the sampled runs still open are kept by id (`sample_read_open`), read before the ended ones so that a run
    ending in between is in one of the two, and each stays there until it is scored or out of tries. One statement
    writes it all, with the rate it holds for, so two calls at once, or a rate changed meanwhile, never mix.
    """
    if scorer.sample <= 0:
        return
    listed = (scorer.sample_read_open or []) if _sample_read(scorer) else []
    still_open = await _open_sampled(session, scorer)
    waits = and_(Run.ended_at >= scorer.created_at, _never_scored(scorer), _tries_left(scorer))
    if listed:
        late = select(Run.id).where(Run.id.in_(listed), _scorable(scorer.project_id), waits)
        still_open |= set(await session.scalars(late))
    settled = and_(Run.ended_at >= scorer.created_at, Run.ended_at <= utcnow() - SETTLED)
    rows = await session.execute(
        select(Run.ended_at, Run.id, waits.label("waits"))
        .where(_scorable(scorer.project_id), settled, _unread(scorer))
        .order_by(Run.ended_at, Run.id)
        .limit(SCAN)
    )
    passed = list(takewhile(lambda row: not (row.waits and sampled(scorer.name, row.id, scorer.sample)), rows))
    last = (scorer.sample_read_ended_at, scorer.sample_read_run_id) if _sample_read(scorer) else (None, None)
    if passed:
        last = (passed[-1].ended_at, passed[-1].id)
    found = (scorer.sample, *last, sorted(still_open))
    if found == (scorer.sample_read_rate, scorer.sample_read_ended_at, scorer.sample_read_run_id, listed):
        return
    names = ("sample_read_rate", "sample_read_ended_at", "sample_read_run_id", "sample_read_open")
    await session.execute(
        update(ScorerRow).where(ScorerRow.id == scorer.id).values(dict(zip(names, found, strict=True)))
    )
    await session.commit()
    await session.refresh(scorer, names)


async def _open_sampled(session: AsyncSession, scorer: ScorerRow) -> set[str]:
    """Return the ids of the project's runs not ended yet that the scorer's sample takes."""
    query = select(Run.id).where(
        Run.project_id == scorer.project_id,
        Run.status.in_([RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING]),
        Run.trigger != RunTrigger.SCORE,
        Run.built_in.is_(False),
    )
    return {run_id for run_id in await session.scalars(query) if sampled(scorer.name, run_id, scorer.sample)}
