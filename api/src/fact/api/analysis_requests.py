"""
Analyze scores first (`docs/spec/experiments.md`, Analysis is an agent).

`request_analysis`, for Analyze and the `analyze` cron, stores what it asks for (`AnalysisRequest`): the experiment's
runs that had ended, scored once by each scorer it lists. They wait for their scorers in the usual batches
(`fact.api.scorer_waits`), and `start_scored` starts the analysis run once none is left. With nothing to score the
analysis starts at once and nothing is stored.

A scorer that takes no scoring run until a person acts (the failure cap, `fact:needs-human`), or one the project no
longer has, holds nothing back (`_scoring`): the analysis starts with the scores there are, and is told how many runs
each scorer left without one (`ExperimentData.unscored`).

The cron is read at each full sync pass (`start_due_analyses`): it asks when it fired since the experiment's last
analysis, or since its first exposure when it has none. Its analysis is the scheduler's start.

`start_scored` runs whenever a run of the project ends, before its slot is filled, and at each full sync pass, which
makes up for a restart of the API, a scorer deleted or held meanwhile, and a start refused. One analysis of an
experiment is asked for at a time: 409 while its scoring or its run is going, the first kept by a unique index.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus

from croniter import croniter
from fact.api.analyses import analysis_key, start_analysis
from fact.api.background_waiting import GOING, scoring_hold
from fact.api.experiments import declared
from fact.api.projects import ref_of
from fact.api.run_start import active_run_id, counts_as_run
from fact.api.scorer_waits import runs_to_analyse, waiting_requests
from fact.core.analysis_models import AnalysisRequest
from fact.core.exposures import RunExposure
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.scorers import ScorerRow
from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


@dataclass(frozen=True)
class Analysis:
    """What asking for an analysis did: its run, or the runs left to score before it."""

    run_id: str | None
    runs_left: int = 0


async def _scoring(state: State, session: AsyncSession, project: str, request: AnalysisRequest) -> list[ScorerRow]:
    """Return the request's scorers that can score its runs now: still defined, and held by nothing but a run going."""
    query = select(ScorerRow).where(
        ScorerRow.project_id == request.project_id,
        ScorerRow.name.in_(request.scorers),
        ScorerRow.deleted_at.is_(None),
    )
    cap = state.settings.concurrency.max_failed_runs
    scorers = list(await session.scalars(query))
    return [each for each in scorers if await scoring_hold(session, each, project, cap) in {"", GOING}]


async def _left(state: State, session: AsyncSession, project: str, request: AnalysisRequest) -> int:
    return await runs_to_analyse(session, request, await _scoring(state, session, project, request))


async def runs_left(state: State, session: AsyncSession, project: Project, experiment: str) -> int | None:
    """Return how many runs are left to score before the experiment's analysis; None when none waits for scores."""
    for request in await waiting_requests(session, project.id):
        if request.experiment == experiment:
            return await _left(state, session, project.name, request)
    return None


async def request_analysis(  # noqa: PLR0913 - the analysis and who asked for it
    state: State,
    session: AsyncSession,
    project: Project,
    experiment: str,
    scorers: Sequence[str],
    *,
    user: int | None = None,
    by_cron: bool = False,
) -> Analysis:
    """Have the experiment's scorers score what they never did, then analyse it; `HTTPException` when refused."""
    name = project.name
    if await runs_left(state, session, project, experiment) is not None:
        raise _going(experiment)
    if await active_run_id(session, name, analysis_key(name, experiment)) is not None:
        raise _going(experiment)
    request = AnalysisRequest(
        project_id=project.id,
        experiment=experiment,
        scorers=list(scorers),
        requested_by=user,
        by_cron=by_cron,
        requested_at=utcnow(),
    )
    left = await _left(state, session, name, request)
    if not left:
        started = await start_analysis(state, session, name, experiment, user=user, by_cron=by_cron)
        return Analysis(run_id=started.run_id)
    session.add(request)
    try:
        await session.commit()
    except IntegrityError as exc:  # asked twice at the same moment: the first is kept
        await session.rollback()
        raise _going(experiment) from exc
    log.info("experiment_analysis_scores_first", project=name, experiment=experiment, runs=left)
    return Analysis(run_id=None, runs_left=left)


def _going(experiment: str) -> HTTPException:
    return HTTPException(HTTPStatus.CONFLICT, f"An analysis of experiment {experiment} is already going")


async def start_scored(state: State, project: str | None = None) -> list[str]:
    """Start the analyses whose runs are all scored, of `project` or of every one; return the run ids started."""
    query = (
        select(AnalysisRequest.id, Project.name)
        .join(Project, Project.id == AnalysisRequest.project_id)
        .where(AnalysisRequest.run_id.is_(None))
        # the scheduler starts nothing in a paused project; what a person asked for goes on
        .where(or_(AnalysisRequest.by_cron.is_(False), Project.paused.is_(False)))
        .order_by(AnalysisRequest.id)
    )
    if project is not None:
        query = query.where(Project.name == project)
    async with state.sessions() as session:
        waiting = [(row[0], row[1]) for row in await session.execute(query)]
    started = [await _start_one(state, request_id, name) for request_id, name in waiting]
    return [run_id for run_id in started if run_id is not None]


async def _start_one(state: State, request_id: int, project: str) -> str | None:
    """Start the request's analysis if its runs are scored; one refused is tried again at the next call."""
    async with state.sessions() as session:
        request = await session.get(AnalysisRequest, request_id)
        if request is None or request.run_id is not None:
            return None
        experiment, user, by_cron = request.experiment, request.requested_by, request.by_cron
        if (run_id := await _run_since(session, project, request)) is not None:
            request.run_id = run_id  # started by a call that ended before it could say so
            await session.commit()
            return None
        if await _left(state, session, project, request):
            return None
    try:
        async with state.sessions() as session:
            run_id = (await start_analysis(state, session, project, experiment, user=user, by_cron=by_cron)).run_id
    except HTTPException as exc:
        log.info("experiment_analysis_skipped", project=project, experiment=experiment, detail=exc.detail)
        return None
    async with state.sessions() as session:
        if (request := await session.get(AnalysisRequest, request_id)) is not None:
            request.run_id = run_id
            await session.commit()
    return run_id


async def _run_since(session: AsyncSession, project: str, request: AnalysisRequest) -> str | None:
    """Return the analysis run made since the request; a start Temporal refused (ended, never started) is none."""
    query = (
        select(Run.id)
        .where(
            Run.project_id == request.project_id,
            func.lower(Run.task_key) == analysis_key(project, request.experiment).lower(),
            Run.created_at >= request.requested_at,
            counts_as_run(),
        )
        .order_by(Run.created_at)
        .limit(1)
    )
    return await session.scalar(query)


async def _anchor(session: AsyncSession, project: Project, experiment: str) -> datetime | None:
    """When the experiment was last analysed, else first exposed; None when no run of it was ever exposed."""
    last = await session.scalar(
        select(func.max(Run.created_at)).where(
            func.lower(Run.task_key) == analysis_key(project.name, experiment).lower(),
            Run.project_id == project.id,
        )
    )
    if last is not None:
        return last
    first = select(func.min(RunExposure.recorded_at)).join(Run, Run.id == RunExposure.run_id)
    return await session.scalar(first.where(Run.project_id == project.id, RunExposure.experiment == experiment))


def _utc(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=UTC)


async def start_due_analyses(state: State, now: datetime | None = None) -> list[str]:
    """
    Ask for the analyses whose `analyze` cron fired since their anchor (`_anchor`); return the run ids started.

    None for a paused project. One whose scorers score first starts later (`start_scored`).
    """
    now = now or datetime.now(UTC)
    started: list[str] = []
    async with state.sessions() as session:
        projects = list(await session.scalars(select(Project).where(Project.paused.is_(False))))
    for project in projects:
        experiments = await declared(state.settings, ref_of(project)) or {}
        for name, config in experiments.items():
            if config.analyze is None:
                continue
            async with state.sessions() as session:
                anchor = await _anchor(session, project, name)
                fired = croniter(config.analyze, now).get_prev(datetime)
                if anchor is None or _utc(fired) <= _utc(anchor):
                    continue
                try:
                    asked = await request_analysis(state, session, project, name, config.scorers, by_cron=True)
                except HTTPException as exc:
                    # one going, its project refused or its pool full: the next pass tries again
                    log.info("experiment_analysis_skipped", project=project.name, experiment=name, detail=exc.detail)
                    continue
                if asked.run_id is not None:
                    started.append(asked.run_id)
    return started
