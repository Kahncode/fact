"""
Syncing one task from its tracker now, rather than at the task sync's next pass.

`11-ui-and-notifications.md`, Keyboard and search: the search box's Sync from GitHub on a found issue.
`POST /projects/{project}/tasks/{key}/sync` hydrates the issue into the mirror (`refresh_mirror`, as the worker's write
-through does), which fills the project's pool when what the scheduler reads changed. It only reads the tracker, so it
is safe for the box. An internal task's row is its own truth, so there is nothing to sync (422).
"""

from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_task
from fact.api.projects import registered_ref
from fact.api.routers.project_tasks import Session, _check_key
from fact.api.routers.tasks import refresh_mirror
from fact.core.logging import get_logger
from fact.core.tasks import is_issue
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from pydantic import BaseModel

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
