"""
A project's experiments for the Experiments view (`docs/spec/experiments.md`, Experiments).

- `GET /api/v1/projects/{project}/experiments` (`project(read)`, anyone on a public project): every experiment, declared in `.fact/project.yaml`
  or ended (only in its runs' exposures), each with its declaration, its arms (exposed live runs that ended, the
  built-in measures and scores per arm: medians with bootstrap intervals, whole and by work type and complexity) and
  its latest report.
- `GET /api/v1/projects/{project}/experiments/{name}`: the same of one, with its exposed runs and every report, newest
  first; 404 for an experiment neither declared nor exposed.
- `POST .../experiments/{name}/analyze` (`project(write)`, audited `experiment.analyze`): asks for its analysis
  (`fact.api.analysis_requests`): its scorers score the runs they never did, then a run of fact's built-in `analyze`
  starts, at once when nothing is left to score; 409 while one is going. The detail says how many runs are left.
- `POST .../experiments/{name}/runs` (`project(write)`, audited `experiment.run`): Run on a task, a live run of one of
  its variants on a task a person picks (`fact.api.routers.experiment_runs`); the detail lists those runs apart.
- `POST .../experiments/{name}/ship` (`{variant?}`) and `.../drop` (`project(admin)`, as AI edit; audited
  `experiment.ship`, `experiment.drop`): start the project's AI edit seeded with the latest report and the instruction
  (`fact.api.experiment_edits`); 409 while the project has an edit going.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fact.api import audit
from fact.api.analyses import Report, reports
from fact.api.analysis_requests import request_analysis, runs_left
from fact.api.auth import USER
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.experiment_edits import DROP, SHIP, ship_variant, start_decision
from fact.api.experiments import declared, experiment_data, exposed_names
from fact.api.forced_runs import ForcedRun, forced_runs
from fact.api.projects import ref_of
from fact.api.routers.ai_edit import EditStarted
from fact.api.routers.projects import find_project
from fact.api.scheduler import start_ready
from fact.core.experiment_stats import ArmRun, ArmSummary
from fact.core.experiments import NAME_PATTERN, Confidence, ExperimentConfig, Recommendation
from fact.core.models import Project
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
Name = Annotated[str, Path(pattern=NAME_PATTERN)]


class ReportOut(BaseModel):
    run_id: str  # the analysis run that wrote it
    recorded_at: datetime
    recommendation: Recommendation
    confidence: Confidence
    summary: str
    report: str  # markdown


class ExperimentOut(BaseModel):
    name: str
    declared: bool  # in `.fact/project.yaml` now; False: ended, or the config could not be read
    description: str = ""
    variants: dict[str, float] = {}  # each variant's probability
    scorers: list[str] = []
    analyze: str | None = None  # its analysis cron (UTC)
    arms: list[ArmSummary] = []  # `default` first, then each variant
    latest_report: ReportOut | None = None


class ExperimentDetail(ExperimentOut):
    runs: list[ArmRun] = []  # its exposed live runs that ended, oldest first
    forced_runs: list[ForcedRun] = []  # Run on a task's, newest first, apart from the arms (`fact.api.forced_runs`)
    reports: list[ReportOut] = []  # newest first
    # an analysis asked for waits for these runs' scores, then starts by itself; None: none waits
    runs_left_to_score: int | None = None


class AnalysisAsked(BaseModel):
    run_id: str | None  # the analysis run; None: it starts by itself once its runs are scored
    runs_left_to_score: int = 0


class ShipIn(BaseModel):
    variant: str | None = None  # the variant to keep; None: the experiment's only one


def _report(found: Report) -> ReportOut:
    return ReportOut(run_id=found.run_id, recorded_at=found.recorded_at, **found.report.model_dump())


async def _detail(request: Request, session: AsyncSession, project: Project, name: str) -> ExperimentDetail | None:
    """Return the experiment's view; None when it is neither declared nor exposed."""
    experiments = await declared(request.app.state.settings, ref_of(project))
    config: ExperimentConfig | None = (experiments or {}).get(name)
    data = await experiment_data(session, project, name, config)
    if config is None and not data.runs and name not in await exposed_names(session, project):
        return None
    found = [_report(each) for each in await reports(session, project.name, name)]
    return ExperimentDetail(
        name=name,
        declared=config is not None,
        description=data.description,
        variants=data.variants,
        scorers=data.scorers,
        analyze=config.analyze if config else None,
        arms=data.arms,
        latest_report=found[0] if found else None,
        runs=data.runs,
        reports=found,
    )


async def _found(request: Request, session: AsyncSession, project: Project, name: str) -> ExperimentDetail:
    detail = await _detail(request, session, project, name)
    if detail is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Project {project.name} has no experiment {name}")
    return detail


async def experiment_project(session: AsyncSession, name: str) -> Project:
    """Return the project whose experiments a route reads."""
    return await find_project(session, name)


@router.get("/projects/{project}/experiments", dependencies=[project_policy("read", by_project(), anonymous=True)])
async def list_experiments(project: str, request: Request, session: Session) -> list[ExperimentOut]:
    """List the project's experiments, declared ones first in config order, then ended ones by name."""
    row = await experiment_project(session, project)
    names = list((await declared(request.app.state.settings, ref_of(row))) or {})
    names += [name for name in await exposed_names(session, row) if name not in names]
    details = [await _detail(request, session, row, name) for name in names]
    return [
        ExperimentOut.model_validate(each.model_dump(exclude={"runs", "reports"}))
        for each in details
        if each is not None
    ]


@router.get(
    "/projects/{project}/experiments/{name}", dependencies=[project_policy("read", by_project(), anonymous=True)]
)
async def read_experiment(project: str, name: Name, request: Request, session: Session) -> ExperimentDetail:
    """Read one experiment, with its exposed runs, its forced runs and every report."""
    row = await experiment_project(session, project)
    found = await _found(request, session, row, name)
    left = await runs_left(request.app.state.settings, session, row, name)
    return found.model_copy(update={"forced_runs": await forced_runs(session, row, name), "runs_left_to_score": left})


@router.post(
    "/projects/{project}/experiments/{name}/analyze",
    dependencies=[project_policy("write", by_project())],
    status_code=HTTPStatus.CREATED,
)
async def analyze_experiment(
    project: str, name: Name, request: Request, session: Session, background: BackgroundTasks
) -> AnalysisAsked:
    """Have the experiment's scorers score the ended runs they never did, then analyse it; 409 while one is going."""
    row = await experiment_project(session, project)
    found = await _found(request, session, row, name)
    state, user = request.app.state, request.state.viewer.user_id
    asked = await request_analysis(state, session, row, name, found.scorers, user=user)
    detail = {"run_id": asked.run_id} if asked.run_id else {"runs_left_to_score": asked.runs_left}
    await audit.record(session, request, "experiment.analyze", name, project=row, detail=detail)
    await session.commit()
    if asked.run_id is None:
        background.add_task(start_ready, state, row.name)
    return AnalysisAsked(run_id=asked.run_id, runs_left_to_score=asked.runs_left)


@router.post(
    "/projects/{project}/experiments/{name}/ship",
    dependencies=[project_policy("admin", by_project())],
    status_code=HTTPStatus.CREATED,
)
async def ship_experiment(project: str, name: Name, body: ShipIn, request: Request, session: Session) -> EditStarted:
    """Start AI edit to keep the variant as the project's code and remove the experiment, seeded with its report."""
    row = await experiment_project(session, project)
    experiments = await declared(request.app.state.settings, ref_of(row))
    variant = ship_variant(name, (experiments or {}).get(name), body.variant)
    key, run = await start_decision(request, session, row.name, name, SHIP.format(name=name, variant=variant))
    detail = {"run_id": run.run_id, "variant": variant}
    await audit.record(session, request, "experiment.ship", name, project=row, detail=detail)
    await session.commit()
    return EditStarted(key=key, run=run, resumed=False)


@router.post(
    "/projects/{project}/experiments/{name}/drop",
    dependencies=[project_policy("admin", by_project())],
    status_code=HTTPStatus.CREATED,
)
async def drop_experiment(project: str, name: Name, request: Request, session: Session) -> EditStarted:
    """Start AI edit to remove the experiment's branch and declaration, seeded with its latest report."""
    row = await experiment_project(session, project)
    await _found(request, session, row, name)
    key, run = await start_decision(request, session, row.name, name, DROP.format(name=name))
    await audit.record(session, request, "experiment.drop", name, project=row, detail={"run_id": run.run_id})
    await session.commit()
    return EditStarted(key=key, run=run, resumed=False)
