"""
The task mirror over HTTP: `POST /tasks/{key}/hydrate` re-reads a task from its tracker into the mirror.

The worker calls it after each write-back (`report_status`), so what fact wrote is in the mirror when the activity
returns; the worker never touches the database. `key` is a `gh:` key, its `#` sent as `%23`. A hydrate that changed what
the scheduler reads of a task (its state, labels, what it waits on, its priority) fills its project's pool after the
response (`start_project_pool`): a merged run frees its dependents at once.
"""

from datetime import datetime
from typing import Annotated

import httpx
from fact.api.auth import SERVICE
from fact.api.deps import get_session
from fact.api.mirror import store as mirror_store
from fact.api.mirror.hydrate import hydrate
from fact.api.mirror.repos import synced_repos
from fact.api.projects import registered
from fact.api.scheduler import start_project_pool
from fact.core.github import GitHubError
from fact.core.github import app as github_app
from fact.core.models import MirroredTask
from fact.core.tasks import is_issue, parse_key
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[SERVICE])

Session = Annotated[AsyncSession, Depends(get_session)]
HYDRATE_ATTEMPTS = 2  # a second read when the sync inserted the same new row at the same moment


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
    effective_priority: str
    waiting_on: list[str]
    updated_at: datetime | None
    synced_at: datetime | None
    relations_synced_at: datetime | None


class Hydrated(BaseModel):
    key: str
    task: MirroredTaskOut | None  # None: the tracker has no such task (it left the mirror), or no task needs it


def _out(row: MirroredTask | None) -> MirroredTaskOut | None:
    return MirroredTaskOut.model_validate(row) if row is not None else None


def _seen(row: MirroredTask | None) -> tuple[object, ...] | None:
    """Return what `start_next` reads of a row: a change to it may start work."""
    if row is None:
        return None
    return row.project, row.state, sorted(row.labels or []), list(row.waiting_on or []), row.effective_priority


@router.post("/tasks/{key:path}/hydrate")
async def hydrate_task(key: str, request: Request, session: Session, background: BackgroundTasks) -> Hydrated:
    """Re-read the task and its relations from GitHub and write it to the mirror (deleted when GitHub has none)."""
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
    app, synced = github_app.shared_app(settings), await synced_repos(settings, await registered(session))
    before = await mirror_store.find(session, key)
    seen, project = _seen(before), before.project if before else None
    task = None
    for attempt in range(HYDRATE_ATTEMPTS):
        try:
            task = _out(await hydrate(session, app, synced, key))
            await session.commit()
            break
        except (GitHubError, httpx.HTTPError) as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"cannot read {key} from GitHub: {exc}") from exc
        except IntegrityError:  # the sync made the same new row meanwhile: read it again over that row
            await session.rollback()
            if attempt == HYDRATE_ATTEMPTS - 1:
                raise
    after = await mirror_store.find(session, key)
    project = project or (after.project if after else None)
    if project is not None and _seen(after) != seen:
        background.add_task(start_project_pool, request.app.state, project)
    return task
