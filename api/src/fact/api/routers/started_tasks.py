"""
`GET /projects/{project}/started-tasks`: the runs that started the tasks asked about, for a planning commit's check.

A task is started once a run that is not a planning run was started on it, whatever became of that run
(`fact.core.started_tasks`). The route lists, for each `key`, every such run of the project (its own runs, and those
another project ran for it), oldest first, with its run page, whether it is still open, whether it waits at a gate and whether its change set is open; the worker's
`read_started_tasks` and `apply_proposal` read it before Commit plan lands the spec and before it writes the tasks.
The worker only, as `open-tasks` (`fact.api.routers.open_tasks`), or a run token of a run of that project
(`fact.api.auth.scope.require_run_project`).
"""

from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_project
from fact.api.deps import get_session
from fact.core.enums import ChangeSetState, OutputType, RunStatus, RunTrigger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_links import run_link
from fact.core.started_tasks import StartedRun, StartedTasks
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(run=True)])

Session = Annotated[AsyncSession, Depends(get_session)]

MAX_KEYS = 200  # a proposal's edits: far fewer


@router.get("/projects/{project}/started-tasks")
async def list_started_tasks(
    project: str, request: Request, session: Session, key: Annotated[list[str], Query(max_length=MAX_KEYS)]
) -> StartedTasks:
    """List the runs, not planning runs, started on each `key` of the project's tasks, oldest first."""
    await require_run_project(request, session, project)
    project_id = await session.scalar(select(Project.id).where(Project.name == project))
    if project_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    query = (
        select(Run, Project.name)
        .join(Project, Project.id == Run.project_id)
        .where(Run.task_key.in_(key), Run.trigger != RunTrigger.PLAN)
        .where(Run.project_id == project_id)
        .order_by(Run.created_at, Run.id)
    )
    found = (await session.execute(query)).all()
    in_review = await _in_review(session, [run.id for run, _ in found])
    settings = request.app.state.settings
    runs = [
        StartedRun(
            task_key=run.task_key,
            run_id=run.id,
            url=run_link(settings, name, run.id),
            open=run.status != RunStatus.FINISHED,
            waiting=run.status == RunStatus.WAITING,
            in_review=run.id in in_review,
            created_at=run.created_at,
        )
        for run, name in found
    ]
    return StartedTasks(runs=runs)


async def _in_review(session: AsyncSession, run_ids: list[str]) -> set[str]:
    """Which of the runs left their change set open."""
    query = select(RunOutputRow.run_id).where(
        RunOutputRow.run_id.in_(run_ids),
        RunOutputRow.output_type == OutputType.CHANGE_SET,
        RunOutputRow.state == ChangeSetState.OPEN,
    )
    return set(await session.scalars(query))
