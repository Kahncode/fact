"""
A run's exposures and an analysis run's experiment (`docs/spec/experiments.md`, Experiments).

- `PUT /api/v1/runs/{run_id}/exposures/{experiment}` (`runner(run=True)`): the run reached the experiment's branch
  (`self.experiment`, the `record_exposure` control activity), in arm `variant` at stage `stage`. The first is kept:
  recording it again changes nothing, so a retry is harmless.
- `GET /api/v1/runner/runs/{run_id}/experiment` (`runner(run=True)`): what an analysis run analyses, for its
  `read_experiment` activity: the experiment its task names (`fact.api.analyses`), with its exposed runs per arm and
  sampled transcripts (`fact.api.experiments.experiment_data`); 404 for a run of another task.
- `GET /api/v1/runner/runs/{run_id}/comparison` (`runner(run=True)`): the same for the comparison its task names, for its
  `read_comparison` activity (`fact.api.comparison_analysis`).
"""

from http import HTTPStatus
from typing import Annotated

from fact.api.analyses import experiment_of
from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.comparison_analysis import comparison_data
from fact.api.deps import get_session
from fact.api.experiments import declared, experiment_data
from fact.api.projects import ref_of
from fact.core.comparison_data import ComparisonData
from fact.core.comparisons import Comparison
from fact.core.experiment_stats import ExperimentData
from fact.core.experiments import NAME_PATTERN
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run
from fact.core.tasks import analysed_comparison_id
from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Experiment = Annotated[str, Path(pattern=NAME_PATTERN)]


class ExposureIn(BaseModel):
    variant: str = Field(min_length=1, max_length=100)  # the arm: a variant's name, or `default`
    stage: str | None = Field(default=None, max_length=100)  # the stage the run had reached; None: before any


class ExposureOut(ExposureIn):
    experiment: str


@router.put("/runs/{run_id}/exposures/{experiment}", dependencies=[RUNNER, runner(run=True)])
async def record_exposure(
    run_id: str, experiment: Experiment, body: ExposureIn, request: Request, session: Session
) -> ExposureOut:
    """Record the run's exposure to the experiment, unless it has one: the first is kept (idempotent); 409 if built in."""
    if (run := await session.get(Run, run_id)) is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    if run.built_in:
        raise HTTPException(HTTPStatus.CONFLICT, f"Run {run_id} runs a built-in workflow: never in an experiment")
    row = await _exposure(session, run_id, experiment)
    if row is None:
        session.add(RunExposure(run_id=run_id, experiment=experiment, variant=body.variant, stage=body.stage))
        try:
            await session.commit()
        except IntegrityError:  # the same exposure recorded at the same moment: the one that won is kept
            await session.rollback()
        row = await _exposure(session, run_id, experiment)
    if row is None:
        raise HTTPException(HTTPStatus.CONFLICT, f"The exposure of run {run_id} to {experiment} was not recorded")
    return ExposureOut(experiment=row.experiment, variant=row.variant, stage=row.stage)


async def _exposure(session: AsyncSession, run_id: str, experiment: str) -> RunExposure | None:
    query = select(RunExposure).where(RunExposure.run_id == run_id, RunExposure.experiment == experiment)
    return await session.scalar(query)


async def _analysis_run(run_id: str, request: Request, session: AsyncSession) -> tuple[Run, Project | None]:
    """Return the run, and its project when it runs a built-in workflow."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    return run, await session.get(Project, run.project_id) if run.built_in else None


@router.get("/runner/runs/{run_id}/experiment", dependencies=[RUNNER, runner(run=True)])
async def read_experiment(run_id: str, request: Request, session: Session) -> ExperimentData:
    """Return what the analysis run analyses: its task's experiment of its project."""
    run, project = await _analysis_run(run_id, request, session)
    name = experiment_of(run.task_key, project.name) if project is not None else None
    if project is None or name is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Run {run_id} analyses no experiment")
    experiments = await declared(request.app.state.settings, ref_of(project))
    config = (experiments or {}).get(name)
    return await experiment_data(
        session, project, name, config, store=request.app.state.artifacts, declared_now=config is not None
    )


@router.get("/runner/runs/{run_id}/comparison", dependencies=[RUNNER, runner(run=True)])
async def read_comparison(run_id: str, request: Request, session: Session) -> ComparisonData:
    """Return what the analysis run reports on: its task's comparison of its project."""
    run, project = await _analysis_run(run_id, request, session)
    comparison_id = analysed_comparison_id(run.task_key)
    row = await session.get(Comparison, comparison_id) if comparison_id is not None else None
    if project is None or row is None or row.project_id != project.id:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Run {run_id} reports on no comparison")
    state = request.app.state
    return await comparison_data(state.settings, session, project, row, state.artifacts)
