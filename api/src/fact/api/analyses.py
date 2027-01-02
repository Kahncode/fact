"""
Analyses, of an experiment or a comparison (`docs/spec/experiments.md`, Analysis is an agent; `docs/spec/benchmarks.md`).

Each experiment of a project has an *analysis task*, an internal task of the project,
`fact:<project>/analyze-<experiment>` (`fact.core.tasks.analyze_task_name`), made at its first analysis, its workflow
fact's built-in `analyze`. Its runs are the project's own, as every built-in's are (`runs.built_in`: its pool, its cost), in a
light workspace of its home; never ready for the scheduler, never in the Tasks list. A run of it reads the experiment
(`GET /runner/runs/{id}/experiment`) and records its report as its `report` output
(`fact.core.experiments.ExperimentReport`); an experiment's reports are those outputs, newest first. A comparison has one
too, `fact:<project>/analyze-comparison.<id>`: its run reads the comparison (`GET /runner/runs/{id}/comparison`) and its
reports are read in `fact.api.comparison_reports`.

**Analyze** (`POST /projects/{project}/experiments/{name}/analyze`, `.../comparisons/{id}/analyze`), the experiment's
`analyze` cron and a comparison that finished ask for one, which starts (`start_analysis`) once its scorers are done (`fact.api.analysis_requests`). A task keeps one
run at a time: an analysis going makes another start 409.
"""

import re
from dataclasses import dataclass
from datetime import datetime

from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import find
from fact.api.start_task import RunStart, RunStarted, start_task
from fact.core.builtin_workflows import ANALYZE_WORKFLOW
from fact.core.experiments import NAME_PATTERN, REPORT_KEY, ExperimentReport
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import analyze_comparison_name, analyze_task_name, internal_key
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

_EXPERIMENT_NAME = re.compile(NAME_PATTERN)

TITLE = "Analyze experiment {experiment} of {project}"
BODY = "Analyze experiment `{experiment}` of project {project}: its exposed runs per arm, and recommend what to do."
COMPARISON_TITLE = "Report on comparison {id} of {of} of {project}"
COMPARISON_BODY = (
    "Report on comparison {id} of {of} of project {project}: rank its setups, the reference included, and name the"
    " next step, if there is one."
)


@dataclass(frozen=True)
class Analysed:
    """What an analysis is of, as its task says: an experiment, or one comparison."""

    task_name: str
    title: str
    body: str


def analysed(project: str, experiment: str, comparison_id: int | None = None) -> Analysed:
    """Return what an analysis of `experiment` is of, or of its comparison `comparison_id` ("": it has no experiment)."""
    if comparison_id is None:
        names = {"experiment": experiment, "project": project}
        return Analysed(analyze_task_name(experiment), TITLE.format(**names), BODY.format(**names))
    names = {
        "id": comparison_id,
        "of": f"experiment {experiment}" if experiment else "runner pools",
        "project": project,
    }
    name = analyze_comparison_name(comparison_id)
    return Analysed(name, COMPARISON_TITLE.format(**names), COMPARISON_BODY.format(**names))


@dataclass(frozen=True)
class Report:
    """A report an analysis run recorded."""

    run_id: str
    recorded_at: datetime
    report: ExperimentReport


def analysis_key(project: str, experiment: str) -> str:
    return internal_key(project, analyze_task_name(experiment))


def experiment_of(task_key: str, project: str) -> str | None:
    """Return the experiment an analysis task of `project` analyses, from its key; None for another task."""
    prefix = analysis_key(project, "")
    if not task_key.lower().startswith(prefix.lower()):
        return None
    name = task_key[len(prefix) :]
    return name if _EXPERIMENT_NAME.fullmatch(name) else None


async def analysis_task(session: AsyncSession, project: str, of: Analysed) -> MirroredTask:
    """Return the analysis task, made (and committed) the first time."""
    key = internal_key(project, of.task_name)
    if (row := await find(session, key)) is not None:
        return row
    try:
        return await create_internal_task(
            session,
            project,
            of.task_name,
            title=of.title,
            body=of.body,
            work_type="chore",
            priority="low",
            workflow=ANALYZE_WORKFLOW,
        )
    except InternalTaskExistsError, IntegrityError:  # another start made it meanwhile
        await session.rollback()
        row = await find(session, key)
        if row is None:
            raise
        return row


async def start_analysis(  # noqa: PLR0913 - the start and who asked for it
    state: State,
    session: AsyncSession,
    project: str,
    of: Analysed,
    *,
    user: int | None = None,
    by_cron: bool = False,
) -> RunStarted:
    """Start a run of the analysis task, a person's start unless `by_cron`; refusals raise `HTTPException`."""
    task = await analysis_task(session, project, of)
    key = task.key  # read now: a start's rollback expires the row
    body = RunStart(task_key=key, project=project, override_deps=True, scheduled=by_cron)
    started = await start_task(state, body, session, user=user)
    log.info("analysis_started", project=project, task_key=key, run_id=started.run_id)
    return started


async def reports(session: AsyncSession, project: str, experiment: str) -> list[Report]:
    """Return the experiment's reports, newest first."""
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .join(Project, Project.id == Run.project_id)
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
