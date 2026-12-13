"""
An experiment's analyses (`docs/spec/21-experiments-and-benchmarks.md`, Experiments: Analysis is an agent).

Each experiment of a project has an *analysis task*, an internal task of the factory project,
`fact:_factory/analyze-<project>.<experiment>` (`fact.core.tasks.analyze_task_name`), made at its first analysis, its
subject the project and its workflow the factory's `analyze`. Its runs work for the project as AI edit's do (its pool,
its cost: `Run.for_project_id`), in a light workspace of its home; never ready for the scheduler, never in the Tasks
list. A run of it reads the experiment (`GET /runner/runs/{id}/experiment`) and records its report as its `report`
output (`fact.core.experiments.ExperimentReport`); an experiment's reports are those outputs, newest first.

**Analyze** (`POST /projects/{project}/experiments/{name}/analyze`) starts one (`start_analysis`), and so does the
experiment's `analyze` cron (UTC): each task sync pass starts the analyses whose cron fired since the experiment's last
analysis, or since its first exposure when it has none (`start_due_analyses`). A task keeps one run at a time: an
analysis going makes another start 409, which the pass skips.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from croniter import croniter
from fact.api.experiments import declared
from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import find
from fact.api.projects import ref_of
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.core.experiments import ANALYZE_WORKFLOW, NAME_PATTERN, REPORT_KEY, ExperimentReport
from fact.core.exposures import RunExposure
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import analyze_task_name, internal_key
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

_EXPERIMENT_NAME = re.compile(NAME_PATTERN)

TITLE = "Analyze experiment {experiment} of {project}"
BODY = "Analyze experiment `{experiment}` of project {project}: its exposed runs per arm, and recommend what to do."


@dataclass(frozen=True)
class Report:
    """A report an analysis run recorded."""

    run_id: str
    recorded_at: datetime
    report: ExperimentReport


def analysis_key(project: str, experiment: str) -> str:
    return internal_key(FACTORY_PROJECT, analyze_task_name(project, experiment))


def experiment_of(task_key: str, project: str) -> str | None:
    """Return the experiment an analysis task of `project` analyses, from its key; None for another task."""
    prefix = analysis_key(project, "")
    if not task_key.lower().startswith(prefix.lower()):
        return None
    name = task_key[len(prefix) :]
    return name if _EXPERIMENT_NAME.fullmatch(name) else None  # `acme.web.tone` is `acme.web`'s, not `acme`'s


async def analysis_task(session: AsyncSession, project: str, experiment: str) -> MirroredTask:
    """Return the experiment's analysis task, made (and committed) the first time."""
    key = analysis_key(project, experiment)
    if (row := await find(session, key)) is not None:
        return row
    try:
        return await create_internal_task(
            session,
            FACTORY_PROJECT,
            analyze_task_name(project, experiment),
            title=TITLE.format(experiment=experiment, project=project),
            body=BODY.format(experiment=experiment, project=project),
            work_type="chore",
            priority="low",
            subject=project,
            workflow=ANALYZE_WORKFLOW,
        )
    except InternalTaskExistsError, IntegrityError:  # another start made it meanwhile
        await session.rollback()
        row = await find(session, key)
        if row is None:
            raise
        return row


async def start_analysis(  # noqa: PLR0913 - the start and who asked for it
    state: State, session: AsyncSession, project: str, experiment: str, *, user: int | None = None, author: str = ""
) -> RunStarted:
    """Start a run of the experiment's analysis task; refusals raise `HTTPException` (409 while one runs)."""
    task = await analysis_task(session, project, experiment)
    body = RunStart(task_key=task.key, project=FACTORY_PROJECT, override_deps=True)
    started = await start_task(state, body, session, user=user, author=author)
    log.info("experiment_analysis_started", project=project, experiment=experiment, run_id=started.run_id)
    return started


async def reports(session: AsyncSession, project: str, experiment: str) -> list[Report]:
    """Return the experiment's reports, newest first."""
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .join(Project, Project.id == Run.for_project_id)  # only the runs that worked for this project
        .where(
            func.lower(Run.task_key) == analysis_key(project, experiment).lower(),
            Project.name == project,
            RunOutputRow.key == REPORT_KEY,
        )
        .order_by(RunOutputRow.updated_at.desc(), RunOutputRow.id.desc())
    )
    found: list[Report] = []
    for row in await session.scalars(query):
        try:
            found.append(Report(row.run_id, row.updated_at, ExperimentReport.model_validate(row.data or {})))
        except ValueError:
            log.warning("experiment_report_unread", run_id=row.run_id)
    return found


async def _anchor(session: AsyncSession, project: Project, experiment: str) -> datetime | None:
    """When the experiment was last analysed, else first exposed; None when no run of it was ever exposed."""
    last = await session.scalar(
        select(func.max(Run.created_at)).where(
            func.lower(Run.task_key) == analysis_key(project.name, experiment).lower(),
            Run.for_project_id == project.id,
        )
    )
    if last is not None:
        return last
    first = select(func.min(RunExposure.recorded_at)).join(Run, Run.id == RunExposure.run_id)
    return await session.scalar(first.where(Run.project_id == project.id, RunExposure.experiment == experiment))


def _utc(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=UTC)


async def start_due_analyses(state: State, now: datetime | None = None) -> list[str]:
    """Start the analyses whose `analyze` cron fired since their anchor (`_anchor`); return the run ids started."""
    now = now or datetime.now(UTC)
    started: list[str] = []
    async with state.sessions() as session:
        projects = list(await session.scalars(select(Project).where(Project.name != FACTORY_PROJECT)))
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
                    run = await start_analysis(state, session, project.name, name)
                except HTTPException as exc:  # one going, its project refused: the next pass tries again
                    log.info("experiment_analysis_skipped", project=project.name, experiment=name, detail=exc.detail)
                    continue
                started.append(run.run_id)
    return started
