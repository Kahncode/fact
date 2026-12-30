"""
A chat on a comparison, an experiment or a benchmark task (`docs/spec/experiments.md`, A chat on the results).

`GET /projects/{project}/results-chat` reads the open chat of a subject (`subject`, `name`), or the one of a task
(`key`), ended included, with the ending its agent proposes as it stands now (`fact.api.results_endings.work_out`).
`POST` is the person's message: it starts the subject's chat, resumes its draft or goes on with its open PR
(`fact.api.results_chats`), a run of fact's built-in `results` workflow on the subject's context
(`fact.api.results_chat_context`), the message its first turn's prompt. 409 while the chat's run is open: a message goes
to its session. `POST .../discard` ends the chat without its draft, as an AI edit's Discard.

Anyone who writes in the project chats. Once a person took an ending that changes `.fact/`, only its admins go on with
the chat (`fact.api.results_rights`). The endings are taken in `fact.api.routers.results_endings`.
"""

from typing import Annotated

from fact.api import audit
from fact.api.ai_edit import Edit
from fact.api.auth import USER
from fact.api.auth.access import Action, can
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_project
from fact.api.authors import author_of
from fact.api.chat_uploads import sending
from fact.api.deps import get_session
from fact.api.lookups import project_or_404
from fact.api.planning_drafts import DraftDiscarded
from fact.api.planning_sessions import session_not_started
from fact.api.projects import is_onboarding
from fact.api.question_answers import message_text, refuse_blank
from fact.api.results_chat_context import chat_context
from fact.api.results_chat_schemas import ResultsChat, ResultsChatIn, ResultsChatPR, ResultsChatStarted
from fact.api.results_chats import (
    can_take,
    chat_state,
    create_chat,
    find_chat,
    open_chat,
    proposed_ending,
    subject_title,
    taken_ending,
)
from fact.api.results_endings import work_out
from fact.api.results_rights import changes_files
from fact.api.routers.planning_drafts import discard
from fact.api.start_task import RunStart, start_task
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
    now: Edit = await chat_state(session, project.name, task)
    taken = await taken_ending(session, task.key)
    offer = None
    if now.run is not None and now.state in {"running", "draft"}:
        ending = await proposed_ending(session, now.run.id)
        if ending is not None and can_take(taken, ending.name):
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


async def _refuse_member(request: Request, session: AsyncSession, project: Project, key: str) -> None:
    """Refuse (403) who may not change `.fact/` on a chat that changes it (module docstring)."""
    if await changes_files(session, key) and not can(request.state.viewer, project, Action.ADMIN):
        detail = f"This chat changes {project.name}'s .fact/: only its admins go on with it"
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail)


async def start_chat_run(  # noqa: PLR0913, PLR0917 - the start's own parts
    request: Request, session: AsyncSession, project: Project, task: MirroredTask, now: Edit, body: ResultsChatIn
) -> ResultsChatStarted:
    """Start the chat's next run on the person's message; a chat task no run took goes. The caller commits."""
    key, state = task.key, request.app.state  # read now: a refusal's rollback expires the row
    pr = now.pr if now.state == "open_pr" else None
    context = await chat_context(
        state.settings, session, project, chat_of(key), task, pr, continues=now.run is not None
    )
    start = RunStart(task_key=key, project=project.name, override_deps=True, handoff=False)
    try:
        async with sending(request, session, project.name, body.files) as files:
            started = await start_task(
                state,
                start,
                session,
                plan=True,
                user=request.state.viewer.user_id,
                author=await author_of(request, session),
                opening_context=context,
                message=message_text(body.message, body.answers).strip(),
                answers=body.answers,
                files=files,
                choice=body.choice,
            )
    except Exception:
        await session.rollback()
        if now.run is None:
            await session_not_started(session, key)
        raise
    return ResultsChatStarted(key=key, run_id=started.run_id, project=project.name)


@router.post(
    "/projects/{project}/results-chat",
    dependencies=[project_policy("write", by_project())],
    status_code=status.HTTP_201_CREATED,
)
async def message_results_chat(
    project: str, body: ResultsChatIn, request: Request, session: Session
) -> ResultsChatStarted:
    """Start the subject's chat on the message, or go on with its draft or its open PR (module docstring)."""
    refuse_blank(message_text(body.message, body.answers), body.files)
    row = await project_or_404(session, project)
    if is_onboarding(row):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{row.name} is onboarding: it has no results to talk about yet")
    title = await subject_title(request.app.state.settings, session, row, body.subject, body.name)
    task = await open_chat(session, row.name, body.subject, body.name)
    if task is None:
        task = await create_chat(session, row.name, body.subject, body.name, title)
        await session.refresh(row)  # another start of the chat won: the rollback expired the row
    await _refuse_member(request, session, row, task.key)
    now = await chat_state(session, row.name, task)
    if now.state == "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "This chat is open: send it the message")
    started = await start_chat_run(request, session, row, task, now, body)
    detail = {"run_id": started.run_id, "was": now.state}
    await audit.record(session, request, "results_chat.start", started.key, project=row, detail=detail)
    await session.commit()
    return started


@router.post("/projects/{project}/results-chat/discard", dependencies=[project_policy("write", by_project())])
async def discard_results_chat(
    project: str, key: Annotated[str, Query(max_length=200)], request: Request, session: Session
) -> DraftDiscarded:
    """End the chat without its draft: its run cancelled, its work branch deleted, its task closed; 409 with an open PR."""
    row = await project_or_404(session, project)
    await find_chat(session, row.name, key)
    await _refuse_member(request, session, row, key)
    discarded = await discard(request, session, row.id, key, [row.home_repo])
    detail = {"run_id": discarded.run_id, "deleted": discarded.deleted_branches}
    await audit.record(session, request, "results_chat.discard", key, project=row, detail=detail)
    await session.commit()
    return discarded
