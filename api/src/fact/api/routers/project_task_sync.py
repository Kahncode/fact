"""
Syncing one task from its tracker now, rather than at the task sync's next pass.

`docs/spec/ui.md`, Keyboard and search: the search box's Sync from GitHub on a found issue.
`POST /projects/{project}/tasks/{key}/sync` hydrates the issue into the mirror (`refresh_mirror`, as the worker's write
-through does), which fills the project's pool when what the scheduler reads changed. It only reads the tracker, so it
is safe for the box. An internal task's row is its own truth, so there is nothing to sync (422).

`POST /projects/{project}/task-comparison` (an admin's) asks for the comparison of the project's task repository at the
next task sync pass, whenever the last one was (`fact.api.sync.compare`): its open tasks at GitHub against the mirror's.
It reads the project's config to name the repository, and nothing else.
"""

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_task
from fact.api.lookups import project_or_404, ref_or_404
from fact.api.project_home import HomeError, project_settings
from fact.api.projects import ref_of
from fact.api.routers.project_tasks import Session, _check_key
from fact.api.routers.tasks import refresh_mirror
from fact.api.sync.changes import cursor_of
from fact.api.sync.compare import ask
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.tasks import is_issue
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from pydantic import BaseModel

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1", dependencies=[USER])


class TaskSynced(BaseModel):
    key: str
    mirrored: bool  # False: the tracker has no such issue now (it left the mirror)


@router.post(
    "/projects/{project}/tasks/{key:path}/sync",
    dependencies=[
        project("write", by_task()),
        chat_act(ChatLevel.EASY, words.says("Read {} again from GitHub", "Read {} again from GitHub", words.AGAIN)),
    ],
)
async def sync_task(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskSynced:
    """Re-read the issue and its relations from GitHub into the mirror now."""
    _check_key(key)
    await ref_or_404(session, project)
    if not is_issue(key):
        detail = f"{key} is not an issue: an internal task's row is the truth, there is nothing to sync"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    task = await refresh_mirror(request, session, background, key)
    log.info("task_synced", task_key=key, project=project, mirrored=task is not None)
    return TaskSynced(key=task.key if task else key, mirrored=task is not None)


class ComparisonAsked(BaseModel):
    repo: str  # the task repository the next sync pass compares


@router.post(
    "/projects/{project}/task-comparison",
    dependencies=[
        project("admin", by_project()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says(
                "Compare the tasks of {} with GitHub", "Asked to compare the tasks of {} with GitHub", words.ADMIN
            ),
        ),
    ],
)
async def ask_task_comparison(project: str, request: Request, session: Session) -> ComparisonAsked:
    """Compare the project's open tasks at GitHub with the mirror's at the next sync pass, correcting what differs."""
    await ref_or_404(session, project, onboarding=False)
    row = await project_or_404(session, project)
    try:
        source = (await project_settings(request.app.state.settings, ref_of(row))).task_source
    except HomeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if source is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{project} has no task repository to compare")
    ask(await cursor_of(session, source.repo), utcnow())
    await audit.record(session, request, "project.task_comparison", project, project=row, detail={"repo": source.repo})
    await session.commit()
    log.info("task_comparison_asked", project=project, repo=source.repo)
    return ComparisonAsked(repo=source.repo)
