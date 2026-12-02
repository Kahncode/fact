"""
Syncing one task from its tracker now, rather than at the task sync's next pass.

`11-ui-and-notifications.md`, Keyboard and search: the search box's Sync from GitHub on a found issue.
`POST /projects/{project}/tasks/{key}/sync` hydrates the issue into the mirror (`refresh_mirror`, as the worker's write
-through does), which fills the project's pool when what the scheduler reads changed. It only reads the tracker, so it
is safe for the box. An internal task's row is its own truth, so there is nothing to sync (422).

`POST /projects/{project}/task-crawl` (an admin's) starts the crawl's lap over the project's task repository at once
(`fact.api.sync.crawl`): it marks the lap going on, and the next task sync pass reads it, finding every task the
mirror lacks. It reads the project's config to name the repository, and nothing else, and deletes nothing.
"""

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_task
from fact.api.project_home import HomeError, project_settings
from fact.api.projects import ref_of, registered_ref
from fact.api.routers.project_tasks import Session, _check_key
from fact.api.routers.tasks import refresh_mirror
from fact.api.sync.changes import cursor_of
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.tasks import is_issue
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1", dependencies=[USER])


class TaskSynced(BaseModel):
    key: str
    mirrored: bool  # False: the tracker has no such issue now (it left the mirror)


@router.post("/projects/{project}/tasks/{key:path}/sync", dependencies=[project("write", by_task())])
async def sync_task(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskSynced:
    """Re-read the issue and its relations from GitHub into the mirror now."""
    _check_key(key)
    if await registered_ref(session, project) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    if not is_issue(key):
        detail = f"{key} is not an issue: an internal task's row is its truth, there is nothing to sync"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    task = await refresh_mirror(request, session, background, key)
    log.info("task_synced", task_key=key, project=project, mirrored=task is not None)
    return TaskSynced(key=task.key if task else key, mirrored=task is not None)


class CrawlStarted(BaseModel):
    repo: str  # the task repository whose lap the next sync pass runs


@router.post("/projects/{project}/task-crawl", dependencies=[project("admin", by_project())])
async def start_task_crawl(project: str, request: Request, session: Session) -> CrawlStarted:
    """List the project's task repository whole at the next sync pass, reading every task the mirror lacks."""
    row = await session.scalar(select(Project).where(Project.name == project))
    if row is None or await registered_ref(session, project, onboarding=False) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    try:
        source = (await project_settings(request.app.state.settings, ref_of(row))).task_source
    except HomeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if source is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{project} has no task repository to crawl")
    (await cursor_of(session, source.repo)).crawl_page = 1
    await audit.record(session, request, "project.task_crawl", project, project=row, detail={"repo": source.repo})
    await session.commit()
    log.info("task_crawl_started", project=project, repo=source.repo)
    return CrawlStarted(repo=source.repo)
