"""
Starting a planning session (`planning-sessions.md`, The planner): New task, and Plan (Continue on a closed session task).

`POST /projects/{project}/planning-sessions` (New task) creates the project's next session task
(`fact.api.planning_sessions`), its body the person's first message, and starts its planning run at once.
`POST /projects/{project}/tasks/{key}/plan` (Plan) starts the project's chat workflow (`workflows.chat`) on any of
its tasks: an issue, an idea, a session task. Both are a person's start (`start_task` with `plan`), so neither waits for
its pool's cap nor for the task's dependencies or ancestors, and neither cares what the task's own run is
doing. Plan is refused (409) while the task's chat has a run going: a task has one at a time. Both answer the session task the run works on and the run.

Both take the composer's pick among the planning step's choices (`choice`, `fact.api.chat_choices`). Plan takes an
optional `{message}`: a chat's message sent to its draft (`docs/spec/planning-sessions.md`, Drafts). The
new run gets it as `RunInput.resume_message`, which its interactive step records in the conversation and makes its first
turn's prompt.

Plan on a closed session task is Continue. After an abandoned or expired session (closed as dropped) the same task opens
again and the new run gets the handoff, the conversation and the stored proposal. After a committed one (closed as
completed) a new session task starts, its body the old conversation and the keys it created, and the old one is left as
it was: the answer names the new key. A start that fails leaves nothing new: a new session task is removed, a reopened
one closed again.

A message to the ended chat of a tracker task starts that task's next planning run, which reads the conversation
(`fact.api.task_chat_context`), also once the task is closed (`fact.api.run_start_find`).

A new chat on the results of a comparison, an experiment or a benchmark task names them in `results`, and Plan takes the
task of any chat, a gate's and one on results too: what each starts on is `fact.api.chat_starts`.

A new chat opened over a page says what it is about (`about`, `fact.api.chat_about`): its session task keeps it, and each
run of the chat opens on the thing as it is then (`fact.api.chat_about_context`), the person's message its first prompt.

A new chat's run, and a draft's, takes the session prepared while the person typed, when there is one
(`fact.api.prepared_sessions`): its run id and pool.
"""

from typing import Annotated

from fact.api import analytics_tasks, audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_task
from fact.api.chat_about import chat_about
from fact.api.chat_starts import ChatStart, Said
from fact.api.chat_uploads import sending
from fact.api.deps import get_session
from fact.api.lookups import project_or_404, ref_or_404
from fact.api.planning_schemas import PlanIn, PlanningStarted, SessionIn
from fact.api.question_answers import message_text, refuse_blank
from fact.core.attached_files import file_names
from fact.core.models import Run
from fact.core.tasks import parse_key
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "/projects/{project}/planning-sessions",
    dependencies=[
        project("write", by_project()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Start a new chat in {}", "Started a new chat in {}", words.WRITTEN),
            starts_run=True,
        ),
    ],
    status_code=status.HTTP_201_CREATED,
)
async def new_session(project: str, body: SessionIn, request: Request, session: Session) -> PlanningStarted:
    """
    Start a chat (New chat, New task): its task, its run and the person's first message.

    It is about nothing, a thing of the project (`about`) or some results (`results`): 409 when the results have a chat open already.
    """
    refuse_blank(body.message, body.files)
    await ref_or_404(session, project)
    about = None
    if body.about is not None:
        owner = await project_or_404(session, project)
        about = await chat_about(request.app.state.settings, session, owner, body.about)
    start = ChatStart(request, session, project)
    async with sending(request, session, project, body.files) as files:
        if body.results is not None:
            said = Said(body.message.strip(), files=files, choice=body.choice)
            started = await start.start_on_results(body.results.subject, body.results.name, said)
        else:
            # a task's body holds no file, and with a context it is not the run's first prompt: such a message is also
            # the run's first, which its conversation records
            said = Said(body.message if files or about else "", files=files, choice=body.choice)
            title = file_names(files) if files and not body.message.strip() else None
            started = await start.start_new(body.message, said, title=title, about=about)
    await audit.record(session, request, "task.new", started.key, detail={"run_id": started.run.run_id})
    if (run := await session.get(Run, started.run.run_id)) is not None:  # its first message
        await analytics_tasks.chat_message_sent(session, run, request.state.viewer.user_id, first=True)
    await session.commit()
    return started


@router.post(
    "/projects/{project}/tasks/{key:path}/plan",
    dependencies=[
        project("write", by_task()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Start a chat on {}", "Started a chat on {}", ""),
            own=True,
            starts_run=True,
        ),
    ],
    status_code=status.HTTP_201_CREATED,
)
async def plan_task(
    project: str, key: str, request: Request, session: Session, body: PlanIn | None = None
) -> PlanningStarted:
    """
    Plan: start the project's chat workflow on the task, or go on with its chat; 409 while the chat has a run going.

    A draft resumes, its message (`body.message`) the new run's first prompt. A chat whose `.fact/` PR is open starts a
    new session on that PR's branch, its conversation and the PR's review comments its first context. On a closed session task this is
    Continue: an uncommitted session resumes on the same task, a committed one starts a new session task with the old
    conversation and the keys it created as its first context. A gate's chat (its task made the first time, 409 once the
    gate is closed) and one on results take a message, never a blank one. The task's own run goes on beside it. A closed
    task takes only the next session of a chat it has (409 else).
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
