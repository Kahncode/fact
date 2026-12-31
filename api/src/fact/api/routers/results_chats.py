"""
Read a chat on a comparison, an experiment or a benchmark task (`docs/spec/experiments.md`, A chat on the results).

`GET /projects/{project}/results-chat` reads the open chat of a subject (`subject`, `name`), or the one of a task
(`key`), ended included, with the ending its agent proposes as it stands now (`fact.api.results_endings.work_out`).
It starts, goes on and is discarded as any chat (`fact.api.routers.planning`, `fact.api.routers.planning_drafts`); its
endings are taken in `fact.api.routers.results_endings`.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.lookups import project_or_404
from fact.api.results_chat_schemas import ResultsChat, ResultsChatPR
from fact.api.results_chat_states import ChatStands, chat_state
from fact.api.results_chats import find_chat, open_chat, proposed_ending, subject_title, taken_ending
from fact.api.results_endings import work_out
from fact.core.models import Project
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import ResultsChatKey, ResultsSubject, results_chat_of
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


def chat_of(key: str) -> ResultsChatKey:
    """Return what results chat task `key` is about; 404 for any other task."""
    if (chat := results_chat_of(key)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{key} is no chat on results")
    return chat


async def _read(
    settings: Settings, session: AsyncSession, project: Project, chat: ResultsChatKey, task: MirroredTask | None
) -> ResultsChat:
    title = task.title if task is not None else await subject_title(settings, session, project, chat.subject, chat.name)
    out = ResultsChat(project=project.name, subject=chat.subject, name=chat.name, title=title or chat.name)
    if task is None:
        return out
    now: ChatStands = await chat_state(session, project.name, task)
    taken = await taken_ending(session, task.key)
    offer = None
    if now.run is not None and now.state in {"running", "draft"}:
        ending = await proposed_ending(session, now.run.id)
        if ending is not None and taken is None:
            offer = (await work_out(settings, session, project, chat, ending)).offer
    pr = None
    if now.pr is not None:
        pr = ResultsChatPR(repo=now.pr.repo, number=now.pr.number, url=now.pr.url, state=now.pr_state)
    update = {
        "key": task.key,
        "state": now.state,
        "run_id": now.run.id if now.run is not None else None,
        "pr": pr,
        "taken": taken,
        "offer": offer,
    }
    return out.model_copy(update=update)


@router.get("/projects/{project}/results-chat", dependencies=[project_policy("read", by_project(), anonymous=True)])
async def read_results_chat(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str,
    request: Request,
    session: Session,
    subject: ResultsSubject | None = None,
    name: Annotated[str | None, Query(max_length=100)] = None,
    key: Annotated[str | None, Query(max_length=200)] = None,
) -> ResultsChat:
    """Read the subject's open chat (`subject`, `name`: `key` null when it has none), or the chat of task `key`."""
    row = await project_or_404(session, project)
    settings: Settings = request.app.state.settings
    if key is not None:
        return await _read(settings, session, row, chat_of(key), await find_chat(session, row.name, key))
    if subject is None or name is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Name the chat: its `subject` and `name`, or its `key`"
        )
    task = await open_chat(session, row.name, subject, name)
    return await _read(settings, session, row, ResultsChatKey(row.name, subject, name, 0), task)
