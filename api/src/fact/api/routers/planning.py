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

A new chat about a comparison, an experiment or a benchmark task names it in `about`, and Plan takes the task of any
chat, a gate's and one on results too: what each starts on is `fact.api.chat_starts`.

A new chat's run, and a draft's, takes the session prepared while the person typed, when there is one
(`fact.api.prepared_sessions`): its run id and pool.
"""

from typing import Annotated

from fact.api import analytics_tasks, audit
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_task
from fact.api.chat_starts import ChatStart, PlanningStarted, Said
from fact.api.chat_uploads import FileIds, sending
from fact.api.deps import get_session
from fact.api.lookups import ref_or_404
from fact.api.question_answers import Answers, message_text, refuse_blank
from fact.core.attached_files import file_names
from fact.core.conversation import MESSAGE_MAX_CHARS
from fact.core.models import Run
from fact.core.tasks import ResultsSubject, parse_key
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class ResultsAbout(BaseModel):
    """What a chat on results is about."""

    subject: ResultsSubject
    # a comparison's id, an experiment's name, a benchmark task's `bench-<n>`
    name: str = Field(min_length=1, max_length=100)


class SessionIn(BaseModel):
    # the person's first message, the task's body: blank only with `files`
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)
    files: FileIds
    choice: str | None = Field(default=None, max_length=100)  # the pick of the composer's model picker; None: default
    about: ResultsAbout | None = None  # the results it is about; None: nothing in particular


class PlanIn(BaseModel):
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # a chat's message: the new run's first prompt
    answers: Answers  # instead of a message, to what a draft's agent asked
    files: FileIds
    choice: str | None = Field(
        default=None, max_length=100
    )  # the pick of the composer's model picker; None: the draft's


@router.post(
    "/projects/{project}/planning-sessions",
    dependencies=[project("write", by_project())],
    status_code=status.HTTP_201_CREATED,
)
async def new_session(project: str, body: SessionIn, request: Request, session: Session) -> PlanningStarted:
    """
    Start a chat (New chat, New task): its task, its run and the person's first message, about nothing or some results.

    409 when what it is about has a chat open already.
    """
    refuse_blank(body.message, body.files)
    await ref_or_404(session, project)
    start = ChatStart(request, session, project)
    async with sending(request, session, project, body.files) as files:
        if body.about is not None:
            said = Said(body.message.strip(), files=files, choice=body.choice)
            started = await start.start_on_results(body.about.subject, body.about.name, said)
        else:
            # a task's body holds no file: a message with some is also the run's first, which its conversation records
            said = Said(body.message if files else "", files=files, choice=body.choice)
            title = file_names(files) if files and not body.message.strip() else None
            started = await start.start_new(body.message, said, title=title)
    await audit.record(session, request, "task.new", started.key, detail={"run_id": started.run.run_id})
    if (run := await session.get(Run, started.run.run_id)) is not None:  # its first message
        await analytics_tasks.chat_message_sent(session, run, request.state.viewer.user_id, first=True)
    await session.commit()
    return started


@router.post(
    "/projects/{project}/tasks/{key:path}/plan",
    dependencies=[project("write", by_task())],
    status_code=status.HTTP_201_CREATED,
)
async def plan_task(
    project: str, key: str, request: Request, session: Session, body: PlanIn | None = None
) -> PlanningStarted:
    """
    Plan: start the project's chat workflow on the task, or go on with its chat; 409 while it has a run going.

    A draft resumes, its message (`body.message`) the new run's first prompt. A chat whose `.fact/` PR is open starts a
    new session on that PR's branch, its conversation and the PR's review comments its first context. On a closed session task this is
    Continue: an uncommitted session resumes on the same task, a committed one starts a new session task with the old
    conversation and the keys it created as its first context. A gate's chat (its task made the first time, 409 once the
    gate is closed) and one on results take a message, never a blank one.
    """
    body = body or PlanIn(answers=[], files=[])
    message = message_text(body.message, body.answers).strip()
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await ref_or_404(session, project)
    async with sending(request, session, project, body.files) as files:
        said = Said(message, body.answers, files, body.choice)
        started = await ChatStart(request, session, project).go_on(key, said)
    await audit.record(session, request, "task.plan", started.key, detail={"run_id": started.run.run_id, "from": key})
    if (message or files) and (
        run := await session.get(Run, started.run.run_id)
    ) is not None:  # a draft resumed by a message
        await analytics_tasks.chat_message_sent(session, run, request.state.viewer.user_id, first=True)
    await session.commit()
    return started
