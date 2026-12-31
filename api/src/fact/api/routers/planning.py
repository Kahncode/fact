"""
Starting a planning session (`planning-sessions.md`, The planner): New task, and Plan (Continue on a closed session task).

`POST /projects/{project}/planning-sessions` (New task) creates the project's next session task
(`fact.api.planning_sessions`), its body the person's first message, and starts its planning run at once.
`POST /projects/{project}/tasks/{key}/plan` (Plan) starts the project's chat workflow (`workflows.chat`) on any of
its tasks: an issue, an idea, a session task. Both are a person's start (`start_task` with `plan`), so neither waits for
its pool's cap nor for the task's dependencies or ancestors, and both are refused (409) while the task has a run going,
as any start is. Both answer the session task the run works on and the run.

Both take the composer's pick among the planning step's choices (`choice`, `fact.api.chat_choices`). Plan takes an
optional `{message}`: a chat's message sent to its draft (`docs/spec/planning-sessions.md`, Drafts). The
new run gets it as `RunInput.resume_message`, which its interactive step records in the conversation and makes its first
turn's prompt.

Plan on a closed session task is Continue. After an abandoned or expired session (closed as dropped) the same task opens
again and the new run gets the handoff, the conversation and the stored proposal. After a committed one (closed as
completed) a new session task starts, its body the old conversation and the keys it created, and the old one is left as
it was: the answer names the new key. A start that fails leaves nothing new: a new session task is removed, a reopened
one closed again.

A new chat opened over a page says what it is about (`about`, `fact.api.chat_about`): its session task keeps it, and each
run of the chat opens on the thing as it is then (`fact.api.chat_about_context`), the person's message its first prompt.

A new chat's run, and a draft's, takes the session prepared while the person typed, when there is one
(`fact.api.prepared_sessions`): its run id and pool.
"""

from collections.abc import Sequence
from typing import Annotated

from fact.api import analytics_tasks, audit, chat_reviews, prepared_sessions
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_task
from fact.api.authors import author_of
from fact.api.chat_about import chat_about
from fact.api.chat_about_context import about_context
from fact.api.chat_about_schemas import ChatAbout, kept_about
from fact.api.chat_uploads import sending
from fact.api.deps import get_session
from fact.api.lookups import project_or_404, ref_or_404
from fact.api.mirror.store import find
from fact.api.planning_schemas import PlanIn, PlanningStarted, SessionIn
from fact.api.planning_sessions import (
    DROPPED,
    continuation_body,
    create_session_task,
    reopen_session_task,
    session_committed,
    session_not_started,
)
from fact.api.question_answers import message_text, refuse_blank
from fact.api.start_pools import Prepared
from fact.api.start_task import RunStart, RunStarted, start_task
from fact.core.attached_files import file_names
from fact.core.chat_files import ChatFile
from fact.core.chat_questions import QuestionAnswer
from fact.core.logging import get_logger
from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_results_chat_task, is_session_task, parse_key
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


async def _plan(  # noqa: PLR0913 - the chat's message, pick and prepared session
    request: Request,
    session: AsyncSession,
    project: str,
    key: str,
    message: str = "",
    *,
    opening_context: str = "",
    answers: Sequence[QuestionAnswer] = (),
    files: Sequence[ChatFile] = (),
    choice: str | None = None,
    prepared: Prepared | None = None,
) -> RunStarted:
    """Start the planning run of `key`; `prepared`: the session prepared while the person typed."""
    body = RunStart(task_key=key, project=project, override_deps=True)  # planning waits on nothing
    author = await author_of(request, session) if message or files else ""
    viewer = request.state.viewer.user_id
    return await start_task(
        request.app.state,
        body,
        session,
        plan=True,
        user=viewer,
        author=author,
        opening_context=opening_context,
        message=message,
        answers=answers,
        files=files,
        choice=choice,
        prepared=prepared,
    )


async def _about_context(request: Request, session: AsyncSession, project: str, about: ChatAbout | None) -> str:
    """Return what a chat's run is told of what it was opened on; "" for nothing."""
    if about is None:
        return ""
    return await about_context(request.app.state.settings, session, await project_or_404(session, project), about)


async def _start_new(  # noqa: PLR0913 - its first context, title and the person's message
    request: Request,
    session: AsyncSession,
    project: str,
    message: str,
    *,
    title: str | None = None,
    said: str = "",
    files: Sequence[ChatFile] = (),
    choice: str | None = None,
    about: ChatAbout | None = None,
) -> PlanningStarted:
    """
    Create a session task with `message` as its body and start its run (`said` its first prompt); undone on failure.

    `about`: what the chat was opened on, which its run is told of.
    """
    context = await _about_context(request, session, project, about)
    prepared = await prepared_sessions.take(session, project, request.state.viewer.user_id, "chat", None)
    key = (await create_session_task(session, project, message, title, about)).key
    try:
        started = await _plan(
            request,
            session,
            project,
            key,
            said,
            opening_context=context,
            files=files,
            choice=choice,
            prepared=prepared,
        )
    except Exception:  # a refusal, Temporal down or anything else: the session task got no run, so it goes
        await session.rollback()
        await session_not_started(session, key)
        raise
    log.info("planning_session_started", task_key=key, run_id=started.run_id)
    return PlanningStarted(key=key, run=started)


@router.post(
    "/projects/{project}/planning-sessions",
    dependencies=[project("write", by_project())],
    status_code=status.HTTP_201_CREATED,
)
async def new_session(project: str, body: SessionIn, request: Request, session: Session) -> PlanningStarted:
    """Start a planning session (New task): its session task, the person's first message as its body, and its run."""
    refuse_blank(body.message, body.files)
    await ref_or_404(session, project)
    about = None
    if body.about is not None:
        owner = await project_or_404(session, project)
        about = await chat_about(request.app.state.settings, session, owner, body.about)
    async with sending(request, session, project, body.files) as files:
        # a task's body holds no file, and with a context it is not the run's first prompt: such a message is also the
        # run's first, which its conversation records
        said = body.message if files or about else ""
        title = file_names(files) if files and not body.message.strip() else None
        started = await _start_new(
            request,
            session,
            project,
            body.message,
            title=title,
            said=said,
            files=files,
            choice=body.choice,
            about=about,
        )
    await audit.record(session, request, "task.new", started.key, detail={"run_id": started.run.run_id})
    if (run := await session.get(Run, started.run.run_id)) is not None:  # its first message
        await analytics_tasks.chat_message_sent(session, run, request.state.viewer.user_id, first=True)
    await session.commit()
    return started


async def _closed_session(session: AsyncSession, project: str, key: str) -> MirroredTask | None:
    """Return the session task `key` when it is closed (Plan on it is Continue), else None."""
    row = await find(session, key) if is_session_task(key) else None
    return row if row is not None and row.project == project and row.state == "closed" else None


async def _resume(  # noqa: PLR0913 - the chat's message and pick
    request: Request,
    session: AsyncSession,
    project: str,
    row: MirroredTask,
    message: str,
    *,
    answers: Sequence[QuestionAnswer],
    files: Sequence[ChatFile],
    choice: str | None,
) -> PlanningStarted:
    """Open an uncommitted session's task again and start its new run; a failed start closes it again as it was."""
    key, closed = row.key, row.close_reason
    context = await _about_context(request, session, project, await kept_about(session, key))
    await reopen_session_task(session, row)
    await session.commit()
    try:
        started = await _plan(
            request,
            session,
            project,
            key,
            message,
            opening_context=context,
            answers=answers,
            files=files,
            choice=choice,
        )
    except Exception:
        await session.rollback()
        await session_not_started(session, key, closed or DROPPED)
        raise
    return PlanningStarted(key=key, run=started)


@router.post(
    "/projects/{project}/tasks/{key:path}/plan",
    dependencies=[project("write", by_task())],
    status_code=status.HTTP_201_CREATED,
)
async def plan_task(
    project: str, key: str, request: Request, session: Session, body: PlanIn | None = None
) -> PlanningStarted:
    """
    Plan: start the project's chat workflow on the task; 409 while it has a run going.

    A draft resumes, its message (`body.message`) the new run's first prompt. A chat whose `.fact/` PR is open starts a
    new session on that PR's branch, its conversation and the PR's review comments its first context. On a closed session task this is
    Continue: an uncommitted session resumes on the same task, a committed one starts a new session task with the old
    conversation and the keys it created as its first context.
    """
    body = body or PlanIn(answers=[], files=[])
    message, answers, choice = message_text(body.message, body.answers).strip(), body.answers, body.choice
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if is_results_chat_task(key):  # once it changes files only an admin may: its own route asks
        raise HTTPException(status.HTTP_409_CONFLICT, f"{key} is a chat on results: its page continues it")
    await ref_or_404(session, project)
    row = await _closed_session(session, project, key)
    async with sending(request, session, project, body.files) as files:
        if row is None:
            prepared = await prepared_sessions.take(session, project, request.state.viewer.user_id, "chat", key)
            about = await _about_context(request, session, project, await kept_about(session, key))
            review = await chat_reviews.review_context(request.app.state.settings, session, project, key)
            context = "\n\n".join(part for part in (about, review) if part)
            run = await _plan(
                request,
                session,
                project,
                key,
                message,
                opening_context=context,
                answers=answers,
                files=files,
                choice=choice,
                prepared=prepared,
            )
            started = PlanningStarted(key=key, run=run)
        elif await session_committed(session, row):
            context = await continuation_body(session, row)
            started = await _start_new(
                request,
                session,
                project,
                context,
                title=row.title,
                said=message,
                files=files,
                choice=choice,
                about=await kept_about(session, key),
            )
        else:
            started = await _resume(
                request, session, project, row, message, answers=answers, files=files, choice=choice
            )
    await audit.record(session, request, "task.plan", started.key, detail={"run_id": started.run.run_id, "from": key})
    if (message or files) and (
        run := await session.get(Run, started.run.run_id)
    ) is not None:  # a draft resumed by a message
        await analytics_tasks.chat_message_sent(session, run, request.state.viewer.user_id, first=True)
    await session.commit()
    return started
