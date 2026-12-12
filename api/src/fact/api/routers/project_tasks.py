"""
The Tasks page over HTTP: a project's tasks, one task's detail, Mark ready and Release (`11-ui-and-notifications.md`).

The list reads the task mirror (`fact.api.task_queue`), never the tracker: its open tasks, or with `scope` its closed
ones too, each with its place in the queue (the scheduler's preview). A task's page reads the mirror too, its body
included, so opening it never waits on the tracker, and hydrates the issue after the response (best effort) when its
row was synced more than a minute ago, so the next look is current; a task the mirror lacks, or holds without its body
yet, is read from the project's task source (`TaskSource.view`) and hydrated before the answer. Both only for one who may
write the project: anyone else reads the mirror alone, and a task it lacks is 404, so no read makes them call GitHub. It adds the task's place in the queue and what it needs from a
person (`fact.api.task_needs`). A task is `running` while fact has a run of it queued, running or waiting. Mark ready adds `fact:ready` (dropping
`fact:planned`) and Release removes `fact:needs-human` (the hold) through the task source, then each hydrates the issue
into the mirror (best effort), as every write-back does. An internal task (`fact:<project>/<name>`, a scheduled task) is
read and released on its mirror row, its source (`fact.api.mirror.internal`); Mark ready turns a scheduled task on
(`fact.api.schedule_switch`), and its schedule makes it due; both its list row and its page carry its schedule
(`fact.api.task_schedules`). Keys go in the path with their `#` sent as `%23`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Annotated

import httpx
from fact.api import audit, run_instructions
from fact.api.auth import USER
from fact.api.auth.access import Action, can
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_task
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.mirror import store as mirror_store
from fact.api.mirror.internal import read_internal, release_internal
from fact.api.mirror.refresh import rehydrate
from fact.api.mirror.repos import synced_repos
from fact.api.projects import registered, registered_ref
from fact.api.routers.run_outputs import outputs_by_run
from fact.api.routers.tasks import refresh_mirror
from fact.api.run_rows import prs_of
from fact.api.run_schemas import OutputOut, RunOut
from fact.api.run_start import ACTIVE_STATUSES
from fact.api.schedule_switch import switch_schedule
from fact.api.scheduler import start_project_pool
from fact.api.task_filter import TaskFilter
from fact.api.task_needs import task_needs
from fact.api.task_planned_by import planned_by
from fact.api.task_queue import project_queue
from fact.api.task_ref import TaskReadError, project_tasks
from fact.api.task_run_waits import RunWhere, run_waits
from fact.api.task_schedules import project_schedules, with_prompt_text
from fact.api.task_schemas import TaskDetail, TaskOut, TaskRun
from fact.api.task_totals import TaskTotals, task_totals
from fact.core.github import GitHubError
from fact.core.github import app as github_app
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.project_config import ConfigError
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import TaskSource, TaskState, TaskView, is_internal, is_issue, parse_key
from fact.core.tasks.github_fields import IDEA_LABEL, PLANNED_LABEL, READY_LABEL, acceptance_criteria
from fact.core.tasks.views import is_running, open_state
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

# A task's page hydrates its mirrored issue after the response only when the row was synced longer ago than this: the
# UI refetches the page every few seconds, and each look need not cost a GitHub read and a mirror write.
VIEW_HYDRATE_AFTER = timedelta(seconds=60)

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
_ALL_STATES = frozenset({"open", "closed"})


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
                detail = f"Project {project} names no task source in its .fact/project.yaml"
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
    return {r.task_key.lower(): _task_run(r, outputs, waits) for r in found}


def _task_run(run: Run, outputs: dict[str, list[OutputOut]], waits: dict[str, RunWhere]) -> TaskRun:
    """Show the run as a task's row does: its change set's PRs, the stage it is at and what it waits for."""
    return TaskRun.model_validate(run).model_copy(
        update={"prs": prs_of(outputs.get(run.id, []), None)} | dict(waits.get(run.id, {}))
    )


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
        idea=any(n.lower() == IDEA_LABEL.lower() for n in labels),
    )
    return replace(view, task=view.task.model_copy(update={"needs_human": False}), labels=labels, state=state)


@router.get("/projects/{project}/tasks", dependencies=[project("read", by_project(), anonymous=True)])
async def list_tasks(
    project: str, request: Request, session: Session, filters: Annotated[TaskFilter, Query()]
) -> list[TaskOut]:
    """List the project's tasks from the task mirror, each with its place in the queue and its latest run; maybe a page."""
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
    return filters.page(list(tasks))


async def _hydrated(request: Request, session: AsyncSession, background: BackgroundTasks, key: str) -> None:
    """Bring the mirror up to date with the issue just read (best effort: the next sync pass mirrors it)."""
    if not is_issue(key):
        return
    try:
        await refresh_mirror(request, session, background, key)
    except (HTTPException, IntegrityError) as exc:
        log.warning("task_view_mirror_failed", task_key=key, error=str(exc))


async def _hydrate_later(state: State, key: str) -> None:
    """Re-read issue `key` into the mirror after the response, in a session of its own (best effort, as `_hydrated`)."""
    settings = state.settings
    try:
        async with state.sessions() as session:
            synced = await synced_repos(session, settings, await registered(session))
            refreshed = await rehydrate(session, github_app.shared_app(settings), synced, key)
    except (GitHubError, httpx.HTTPError, IntegrityError) as exc:
        log.warning("task_view_mirror_failed", task_key=key, error=str(exc))
        return
    if refreshed.changed is not None:
        await start_project_pool(state, refreshed.changed)


def _stale(row: MirroredTask) -> bool:
    """Tell whether the row was synced longer ago than `VIEW_HYDRATE_AFTER` (or never)."""
    synced = mirror_store.aware(row.synced_at)
    return synced is None or datetime.now(UTC) - synced >= VIEW_HYDRATE_AFTER


async def _mirrored(session: AsyncSession, project: str, key: str) -> MirroredTask | None:
    """Return the task's full row in `project` when it has its body; None when the page must read its source."""
    if is_internal(key):
        return None
    row = await mirror_store.find(session, key)
    if row is None or row.minimal or row.project != project or row.body is None:
        return None
    return row


@router.get("/projects/{project}/tasks/{key:path}", dependencies=[project("read", by_task(), anonymous=True)])
async def get_task(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskDetail:
    """
    Show one task with its place in the queue and every run of it.

    A task the mirror holds with its body is shown from the mirror, and an issue synced longer ago than
    `VIEW_HYDRATE_AFTER` is hydrated after the response; any
    other (an internal task, one not mirrored yet, a row mirrored before the mirror kept bodies) is read from its
    source, an issue hydrated before the answer. Only one who may write the project (a member, an admin, a factory
    admin) makes fact read the tracker: anyone else (an anonymous visitor, a viewer, a person with no role on a public
    project) reads an issue from the mirror only, never hydrates one, and gets 404 for one the mirror does not hold
    (`19-cloud.md`, Public projects).
    """
    _check_key(key)
    state = request.app.state
    row = await _mirrored(session, project, key)
    refreshes = can(request.state.viewer, request.state.project, Action.WRITE)
    if row is None and not refreshes and not is_internal(key):  # no tracker read on a reader's behalf
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown task: {key}")
    if row is not None:
        task_key, body = row.key, row.body or ""
        criteria = acceptance_criteria(body)
        queue = await project_queue(state, session, project, await _running(session, project), _ALL_STATES)
        out = TaskOut.mirrored(next(v for v in queue if v.key.lower() == task_key.lower()))
        if is_issue(task_key) and _stale(row) and refreshes:
            background.add_task(_hydrate_later, state, task_key)
    else:
        view = await _view(request, session, project, key)
        task_key, body, criteria = view.task.key, view.task.body, view.task.acceptance_criteria
        await _hydrated(request, session, background, task_key)
        queue = await project_queue(state, session, project, await _running(session, project))
        out = TaskOut.of(view).placed(next((v for v in queue if v.key.lower() == task_key.lower()), None))
        if view.state == TaskState.closed and is_internal(task_key):  # why it closed is on its row: done or dropped
            closing = await mirror_store.find(session, task_key)
            if closing is not None:
                out = out.model_copy(update={"close_reason": closing.close_reason, "closed_at": closing.closed_at})
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.task_key == task_key)
        .order_by(Run.created_at.desc(), Run.id)
    )
    found = (await session.scalars(query)).all()
    outputs = await outputs_by_run(session, [r.id for r in found])
    runs = [RunOut.model_validate(r).model_copy(update={"outputs": outputs.get(r.id, [])}) for r in found]
    totals = await task_totals(session, project, task_key)
    schedules = await project_schedules(request.app.state.temporal, session, project, task_key)
    fields = out.model_dump() | {
        "last_run": _task_run(found[0], outputs, await run_waits(session, found[:1])) if found else None,
        "totals": totals.get(task_key.lower(), TaskTotals()),
        "schedule": schedules.get(task_key.lower()),
    }
    needs = await task_needs(session, task_key, [r.id for r in found])
    body = await with_prompt_text(state.settings, session, project, task_key, body)
    planner = await planned_by(session, project, task_key)
    return TaskDetail(**fields, body=body, acceptance_criteria=criteria, runs=runs, needs=needs, planned_by=planner)


@router.post("/projects/{project}/tasks/{key:path}/ready", dependencies=[project("write", by_task())])
async def mark_ready(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskOut:
    """
    Add `fact:ready` to the issue (and drop `fact:planned`) through the task source; turn a scheduled task on.

    One task source reads the task and writes the labels. An idea (`fact:idea`) is refused (409): it needs a planning
    session first, and fact never runs it. A scheduled task drops `fact:planned` from its row, which makes nothing
    due: its next fire does. Another internal task is 422.
    """
    _check_key(key)
    running = await _running(session, project)
    if is_internal(key):
        row = await switch_schedule(session, project, key, on=True)
        await audit.record(session, request, "task.ready", row.key)
        await session.commit()
        return TaskOut.of(await read_internal(session, project, row.key, running))
    async with _source(request.app.state.settings, session, project) as source:
        view = await _open_issue(source, project, key, running)
        if any(n.lower() == IDEA_LABEL.lower() for n in view.labels):
            detail = f"{view.task.key} is an idea: plan it first, an idea is never marked ready"
            raise HTTPException(status.HTTP_409_CONFLICT, detail)
        await source.set_labels(view.task.key, add=[READY_LABEL], remove=[PLANNED_LABEL])
    await _write_through(request, session, background, view.task.key)
    await audit.record(session, request, "task.ready", view.task.key)
    await session.commit()
    return TaskOut.of(_marked_ready(view, running))


class ReleaseIn(BaseModel):
    """What a person says on Done or Reschedule: instructions for the task's next run, if any."""

    instructions: str = Field(default="", max_length=run_instructions.INSTRUCTIONS_MAX_CHARS)


@router.post("/projects/{project}/tasks/{key:path}/release", dependencies=[project("write", by_task())])
async def release_task(  # noqa: PLR0913 - the route's parameters
    project: str,
    key: str,
    request: Request,
    session: Session,
    background: BackgroundTasks,
    *,
    body: Annotated[ReleaseIn | None, Body()] = None,
) -> TaskOut:
    """
    Release the issue's hold: remove `fact:needs-human` through the task source, so the scheduler may start it again.

    The mirror's write-through resolves the task's `task_held` notifications and fills its pool. Releasing a task that
    is not held changes nothing. Non-empty `instructions` are stored for the task's next run in the same transaction,
    the signed-in person their author (`fact.api.run_instructions`). The body may be empty.
    """
    _check_key(key)
    instructions = body.instructions if body is not None else ""
    running = await _running(session, project)
    if is_internal(key):  # its row is its truth: written there, no hydrate
        await run_instructions.add(session, project, key, await author_of(request, session), instructions)
        await release_internal(session, project, key)  # commits them with the release
        await audit.record(session, request, "task.release", key)
        await session.commit()
        background.add_task(start_project_pool, request.app.state, project)
        return TaskOut.of(await read_internal(session, project, key, await _running(session, project)))
    async with _source(request.app.state.settings, session, project) as source:
        view = await _open_issue(source, project, key, running)
        await source.set_labels(view.task.key, add=[], remove=[NEEDS_HUMAN])
    await _write_through(request, session, background, view.task.key)
    log.info("task_released", task_key=view.task.key)
    await run_instructions.add(session, project, view.task.key, await author_of(request, session), instructions)
    await audit.record(session, request, "task.release", view.task.key)
    await session.commit()
    return TaskOut.of(_released(view, running))


async def _open_issue(source: TaskSource, project: str, key: str, running: set[str]) -> TaskView:
    """Read the task a label write goes to: an open issue (an internal task is 422; closed, 409)."""
    if is_internal(key):
        detail = f"{key} is an internal task: its schedule makes it ready, and only fact writes its labels"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    view = await _read(source, project, key, running)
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
