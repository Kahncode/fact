"""
The task mirror over HTTP: `POST /tasks/{key}/hydrate` re-reads a task from its tracker into the mirror.

The worker calls it after each write-back (`report_status`), so what fact wrote is in the mirror when the activity
returns; the worker never touches the database. `key` is a `gh:` key, its `#` sent as `%23`. A hydrate that changed what
the scheduler reads of a task (its state, labels, what it waits on, its priority) fills its project's pool after the
response (`start_ready`): a merged run frees its dependents at once.

`POST /tasks/{key}/labels` writes an internal task's labels (`fact:<project>/<name>`) on its row, its truth, and
`POST /tasks/{key}/close` closes a created internal task's row with its reason (a scheduled task's stays open): the
worker's `report_status` reports an internal task's events through them. Hydrate, labels and close take a project
run's run token for a task of its own project alone (`fact.api.auth.scope.require_run_task`), and no pool token.

`POST /tasks/{key}/fire` marks a scheduled task due (`due_since`; one already due stays as it is: fires coalesce) and
fills its project's pool after the response; a task switched off (`fact:planned` on its row, `fact.api.schedule_switch`)
ignores the fire and says so (`ignored`). `fire_schedule`, the built-in workflow its Temporal Schedule starts, calls it
(`fact.api.schedule_firing`): the project's runner serves it, so only a pool token of the project's own pools passes.
"""

from datetime import UTC, datetime
from typing import Annotated

import httpx
from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_pools, refuse_pool_token, require_run_task
from fact.api.deps import get_session
from fact.api.github_errors import reason_of
from fact.api.mirror import store as mirror_store
from fact.api.mirror.links import load_links
from fact.api.mirror.repos import synced_repos
from fact.api.mirror_writes.internal import internal_source
from fact.api.mirror_writes.refresh import rehydrate
from fact.api.projects import registered
from fact.api.schedule_switch import is_off
from fact.api.scheduler import start_ready
from fact.core.github import GitHubError
from fact.core.github import app as github_app
from fact.core.pools import pool_owner
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal, is_issue, parse_key
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
RUN_WRITE = [
    RUNNER,
    runner(run=True),
    Depends(refuse_pool_token),
]  # the worker, or a run token of a run of the task's project

Session = Annotated[AsyncSession, Depends(get_session)]


class MirroredTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    project: str | None
    minimal: bool
    title: str
    state: str | None
    close_reason: str | None
    labels: list[str]
    priority: str
    work_type: str | None
    parent: str | None
    sub_issues: list[str]
    blockers: list[str]
    depends_on: list[str]
    waiting_on: list[str]
    updated_at: datetime | None
    synced_at: datetime | None
    relations_synced_at: datetime | None


class Hydrated(BaseModel):
    key: str
    task: MirroredTaskOut | None  # None: the tracker has no such task (it left the mirror), or no task needs it


async def _out(session: AsyncSession, row: MirroredTask) -> MirroredTaskOut:
    await load_links(session, [row])
    return MirroredTaskOut.model_validate(row)


@router.post("/tasks/{key:path}/hydrate", dependencies=RUN_WRITE)
async def hydrate_task(key: str, request: Request, session: Session, background: BackgroundTasks) -> Hydrated:
    """Re-read the task and its relations from GitHub and write it to the mirror (deleted when GitHub has none)."""
    await require_run_task(request, session, key)
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if not is_issue(key):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{key} is not an issue: only issues are hydrated")
    task = await refresh_mirror(request, session, background, key)
    return Hydrated(key=task.key if task else key, task=task)


async def refresh_mirror(
    request: Request, session: AsyncSession, background: BackgroundTasks, key: str
) -> MirroredTaskOut | None:
    """
    Hydrate issue `key` into the mirror and return its row; fill its project's pool after the response if it changed.

    A GitHub failure raises a 502 `HTTPException`.
    """
    settings = request.app.state.settings
    app = github_app.shared_app(settings)
    synced = await synced_repos(session, settings, await registered(session))
    try:
        refreshed = await rehydrate(session, app, synced, key)
    except (GitHubError, httpx.HTTPError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"cannot read {key} from GitHub: {reason_of(exc)}") from exc
    if refreshed.changed is not None:
        background.add_task(start_ready, request.app.state, refreshed.changed)
    return await _out(session, refreshed.row) if refreshed.row is not None else None


class LabelsChange(BaseModel):
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)


@router.post("/tasks/{key:path}/labels", dependencies=RUN_WRITE)
async def set_internal_labels(key: str, body: LabelsChange, request: Request, session: Session) -> MirroredTaskOut:
    """Add and remove labels on an internal task's row (its source is the factory); 404 when it has no row."""
    await require_run_task(request, session, key)
    row = await _internal_row(session, key)
    await internal_source(session).set_labels(row.key, body.add, body.remove)
    await session.commit()
    return await _out(session, row)


class Closing(BaseModel):
    reason: str = Field(default="completed", max_length=30)  # the row's `close_reason`


async def _internal_row(session: AsyncSession, key: str) -> MirroredTask:
    """Return internal task `key`'s row; 422 for another key, 404 when it has none."""
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if not is_internal(key):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{key} is not an internal task: write to the tracker"
        )
    row = await mirror_store.find(session, key)
    if row is None or row.minimal:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Task {key} is not in the mirror")
    return row


@router.post("/tasks/{key:path}/close", dependencies=RUN_WRITE)
async def close_internal_task(key: str, body: Closing, request: Request, session: Session) -> MirroredTaskOut:
    """Close a created internal task's row with `reason`; a scheduled task's stays open; 404 when it has no row."""
    await require_run_task(request, session, key)
    row = await _internal_row(session, key)
    await internal_source(session).close(row.key, body.reason)
    await session.commit()
    return await _out(session, row)


class Fired(BaseModel):
    key: str
    due_since: datetime  # the fire not consumed yet: this one, or an earlier one it coalesced with (ignored: this one)
    coalesced: bool  # the task was already due: this fire changed nothing
    ignored: bool = False  # the task is switched off: this fire changed nothing and nothing is due


@router.post("/tasks/{key:path}/fire", dependencies=[RUNNER, runner(pool=True)])
async def fire_scheduled_task(key: str, request: Request, session: Session, background: BackgroundTasks) -> Fired:
    """
    Mark scheduled task `key` due, then fill its project's pool; 404 when the mirror has no such scheduled task.

    A task switched off ignores the fire: nothing becomes due. A pool token fires its own projects' tasks only (403).
    """
    owners = {pool_owner(pool) for pool in caller_pools(request)}
    row = await mirror_store.find(session, key) if is_internal(key) else None
    if row is None or row.cron is None or row.project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No scheduled task {key}")
    if row.project not in owners:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{row.key} is of project {row.project}, none of your pools'")
    if is_off(row):
        return Fired(key=row.key, due_since=datetime.now(UTC), coalesced=False, ignored=True)
    project = row.project
    fired = Fired(key=row.key, due_since=row.due_since or datetime.now(UTC), coalesced=row.due_since is not None)
    if not fired.coalesced:
        row.due_since = fired.due_since
        await session.commit()
    background.add_task(start_ready, request.app.state, project)
    return fired
