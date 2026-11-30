"""
The Tasks page over HTTP: a project's tasks, one task's detail, Mark ready and Release (`11-ui-and-notifications.md`).

The list reads the task mirror (`fact.api.task_queue`), never the tracker: its open tasks, or with `scope` its closed
ones too, each with its place in the queue (the scheduler's preview). A task's page reads the project's task source
(`TaskSource.view`), so it shows the tracker as it is now, and hydrates the issue into the mirror (best effort) so the
list catches up; it adds the task's place in the queue and what it needs from a person (`fact.api.task_needs`). A task
is `running` while fact has a run of it queued, running or waiting. Mark ready adds `fact:ready` (dropping
`fact:planned`) and Release removes `fact:needs-human` (the hold) through the task source, then each hydrates the issue
into the mirror (best effort), as every write-back does. An internal task (`fact:<project>/<name>`, a scheduled task) is
read and released on its mirror row, its source (`fact.api.mirror.internal`), and is never marked ready: its schedule
makes it due; both its list row and its page carry its schedule (`fact.api.task_schedules`). Keys go in the path with their `#` sent as `%23`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Annotated

from fact.api.auth import USER
from fact.api.deps import get_session
from fact.api.mirror.internal import read_internal, release_internal
from fact.api.projects import registered_ref
from fact.api.routers.run_outputs import outputs_by_run
from fact.api.routers.tasks import refresh_mirror
from fact.api.run_rows import prs_of
from fact.api.run_schemas import RunOut
from fact.api.run_start import ACTIVE_STATUSES
from fact.api.scheduler import start_project_pool
from fact.api.task_filter import TaskFilter
from fact.api.task_needs import task_needs
from fact.api.task_queue import project_queue
from fact.api.task_ref import TaskReadError, project_tasks
from fact.api.task_run_waits import run_waits
from fact.api.task_schedules import project_schedules
from fact.api.task_schemas import TaskDetail, TaskOut, TaskRun
from fact.api.task_totals import TaskTotals, task_totals
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.project_config import ConfigError
from fact.core.settings import Settings
from fact.core.tasks import TaskSource, TaskState, TaskView, is_internal, is_issue, parse_key
from fact.core.tasks.github_fields import PLANNED_LABEL, READY_LABEL
from fact.core.tasks.views import is_running, open_state
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


async def _known(session: AsyncSession, project: str) -> None:
    if await registered_ref(session, project) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")


@asynccontextmanager
async def _source(settings: Settings, session: AsyncSession, project: str) -> AsyncIterator[TaskSource]:
    """Open the project's task source; its failures become HTTP errors (404, 422, 502)."""
    ref = await registered_ref(session, project)
    if ref is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    try:
        async with project_tasks(settings, ref) as tasks:
            if tasks is None:
                detail = f"Project {project} has file tasks and no local checkout: its tasks cannot be read"
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
            yield tasks.source
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except TaskReadError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


async def _running(session: AsyncSession, project: str) -> set[str]:
    """Keys of the project's tasks with a run queued, running or waiting."""
    query = (
        select(Run.task_key)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.status.in_(ACTIVE_STATUSES))
    )
    return set((await session.scalars(query)).all())


async def _last_runs(session: AsyncSession, project: str) -> dict[str, TaskRun]:
    """Return the newest run of each of the project's tasks, its PRs and where it is, by lower-cased task key."""
    newest = (
        select(Run.task_key, func.max(Run.created_at).label("at"))
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project)
        .group_by(Run.task_key)
        .subquery()
    )
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .join(newest, (newest.c.task_key == Run.task_key) & (newest.c.at == Run.created_at))
        .where(Project.name == project)
        .order_by(Run.created_at, Run.id)
    )
    found = (await session.scalars(query)).all()
    outputs = await outputs_by_run(session, [r.id for r in found])
    waits = await run_waits(session, found)
    return {
        r.task_key.lower(): TaskRun.model_validate(r).model_copy(
            update={"prs": prs_of(outputs.get(r.id, []), None)} | dict(waits.get(r.id, {}))
        )
        for r in found
    }


def _check_key(key: str) -> None:
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


async def _read(source: TaskSource, project: str, key: str, running: set[str]) -> TaskView:
    view = await source.view(key, running)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Task {key} not found in project {project}")
    return view


async def _view(request: Request, session: AsyncSession, project: str, key: str) -> TaskView:
    _check_key(key)
    running = await _running(session, project)
    if is_internal(key):
        return await read_internal(session, project, key, running)
    async with _source(request.app.state.settings, session, project) as source:
        return await _read(source, project, key, running)


def _marked_ready(view: TaskView, running: set[str]) -> TaskView:
    """Return the view once `fact:ready` replaced `fact:planned`, without reading the task's graph again."""
    gone = {PLANNED_LABEL.lower(), READY_LABEL.lower()}
    labels = (*(n for n in view.labels if n.lower() not in gone), READY_LABEL)
    state = open_state(
        closed=False,
        needs_human=view.task.needs_human,
        running=is_running(view.task.key, running),
        ready=True,
        blocked_by=view.blocked_by,
    )
    return replace(view, labels=labels, state=state)


def _released(view: TaskView, running: set[str]) -> TaskView:
    """Return the view once `fact:needs-human` is gone, without reading the task again."""
    labels = tuple(n for n in view.labels if n.lower() != NEEDS_HUMAN)
    state = open_state(
        closed=False,
        needs_human=False,
        running=is_running(view.task.key, running),
        ready=any(n.lower() == READY_LABEL for n in labels),
        blocked_by=view.blocked_by,
    )
    return replace(view, task=view.task.model_copy(update={"needs_human": False}), labels=labels, state=state)


@router.get("/projects/{project}/tasks")
async def list_tasks(
    project: str, request: Request, session: Session, filters: Annotated[TaskFilter, Query()]
) -> list[TaskOut]:
    """List the project's tasks from the task mirror, each with its place in the queue and its latest run."""
    await _known(session, project)
    running = await _running(session, project)
    views = await project_queue(request.app.state, session, project, running, filters.states)
    last = await _last_runs(session, project)
    totals = await task_totals(session, project)
    schedules = await project_schedules(request.app.state.temporal, session, project)
    tasks = (
        TaskOut.mirrored(v).model_copy(
            update={
                "last_run": last.get(v.key.lower()),
                "totals": totals.get(v.key.lower(), TaskTotals()),
                "schedule": schedules.get(v.key.lower()),
            }
        )
        for v in views
    )
    return [t for t in tasks if filters.matches(t)]


async def _hydrated(request: Request, session: AsyncSession, background: BackgroundTasks, key: str) -> None:
    """Bring the mirror up to date with the issue just read (best effort: the next sync pass mirrors it)."""
    if not is_issue(key):
        return
    try:
        await refresh_mirror(request, session, background, key)
    except (HTTPException, IntegrityError) as exc:
        log.warning("task_view_mirror_failed", task_key=key, error=str(exc))


@router.get("/projects/{project}/tasks/{key:path}")
async def get_task(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskDetail:
    """Show one task as its tracker has it now (mirrored again), with its place in the queue and every run of it."""
    view = await _view(request, session, project, key)
    await _hydrated(request, session, background, view.task.key)
    queue = await project_queue(request.app.state, session, project, await _running(session, project))
    placed = next((v for v in queue if v.key.lower() == view.task.key.lower()), None)
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.task_key == view.task.key)
        .order_by(Run.created_at.desc(), Run.id)
    )
    found = (await session.scalars(query)).all()
    outputs = await outputs_by_run(session, [r.id for r in found])
    runs = [RunOut.model_validate(r).model_copy(update={"outputs": outputs.get(r.id, [])}) for r in found]
    totals = await task_totals(session, project, view.task.key)
    schedules = await project_schedules(request.app.state.temporal, session, project, view.task.key)
    out = TaskOut.of(view).placed(placed).model_dump() | {
        "last_run": TaskRun.model_validate(found[0]) if found else None,
        "totals": totals.get(view.task.key.lower(), TaskTotals()),
        "schedule": schedules.get(view.task.key.lower()),
    }
    needs = await task_needs(session, view.task.key, [r.id for r in found])
    return TaskDetail(
        **out, body=view.task.body, acceptance_criteria=view.task.acceptance_criteria, runs=runs, needs=needs
    )


@router.post("/projects/{project}/tasks/{key:path}/ready")
async def mark_ready(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskOut:
    """
    Add `fact:ready` to the issue (and drop `fact:planned`) through the task source.

    A file task is marked ready in its file instead (422). One task source reads the task and writes the labels.
    """
    _check_key(key)
    running = await _running(session, project)
    async with _source(request.app.state.settings, session, project) as source:
        view = await _open_issue(source, project, key, running, "set its status to ready in its file")
        await source.set_labels(view.task.key, add=[READY_LABEL], remove=[PLANNED_LABEL])
    await _write_through(request, session, background, view.task.key)
    return TaskOut.of(_marked_ready(view, running))


@router.post("/projects/{project}/tasks/{key:path}/release")
async def release_task(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskOut:
    """
    Release the issue's hold: remove `fact:needs-human` through the task source, so the scheduler may start it again.

    The mirror's write-through resolves the task's `task_held` notifications and fills its pool. A file task has no
    label to remove (422): Run now restarts it. Releasing a task that is not held changes nothing.
    """
    _check_key(key)
    running = await _running(session, project)
    if is_internal(key):  # its row is its truth: written there, no hydrate
        await release_internal(session, project, key)
        background.add_task(start_project_pool, request.app.state, project)
        return TaskOut.of(await read_internal(session, project, key, await _running(session, project)))
    async with _source(request.app.state.settings, session, project) as source:
        view = await _open_issue(source, project, key, running, "start it with Run now")
        await source.set_labels(view.task.key, add=[], remove=[NEEDS_HUMAN])
    await _write_through(request, session, background, view.task.key)
    log.info("task_released", task_key=view.task.key)
    return TaskOut.of(_released(view, running))


async def _open_issue(source: TaskSource, project: str, key: str, running: set[str], file_task: str) -> TaskView:
    """Read the task a label write goes to: an open issue (a file task is 422, with what to do instead; closed, 409)."""
    if is_internal(key):
        detail = f"{key} is an internal task: its schedule makes it ready, and only fact writes its labels"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    view = await _read(source, project, key, running)
    if not is_issue(view.task.key):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{view.task.key} is a file task: {file_task}")
    if view.state == TaskState.closed:
        detail = f"{view.task.key} is closed: reopen it in the tracker first"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    return view


async def _write_through(request: Request, session: AsyncSession, background: BackgroundTasks, key: str) -> None:
    """Hydrate the issue just written into the mirror (best effort: the next sync pass mirrors it)."""
    try:
        await refresh_mirror(request, session, background, key)
    except (HTTPException, IntegrityError) as exc:
        log.warning("task_write_mirror_failed", task_key=key, error=str(exc))
