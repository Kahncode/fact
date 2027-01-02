"""
`POST /projects/{project}/tasks/{key}/plan-ending`: what a planning commit does with its task beyond the tracker writes.

A plan says what becomes of the session's tracker task (`docs/spec/planning-sessions.md`, A plan;
`fact.core.plan_subjects.SubjectFate`). `apply_proposal` writes what is the tracker's (an update's edit, the blocked-by
links of a task that waits, the close of a replaced one), then calls this route, once the tasks are written, for the
three subjects that ask for more:

- `goes_on`: the proposal's answer, as the task's card gives it: Reschedule and Done release the hold with the
  instructions for its next run (a human task's Done closes it as completed), Drop closes it as not planned after
  fact[bot]'s comment. What the card's routes refuse is refused (409): Reschedule or instructions on a human task, Drop
  on a task with a run going or its change set open. The commit checked it before anything landed
  (`fact.core.subject_refusal`, `fact.core.started_tasks`).
- `waits`: a run waiting at a gate on the task is stopped (`WAITS_STOP`), the hold released and the answer's
  instructions stored for the run that starts once the new tasks are done. A human task keeps `fact:needs-human`: no
  run starts it, and the label is what brings it to the Inbox once the new tasks are done.
- `replaced`: a run waiting at a gate is stopped (`REPLACED_STOP`) and the PRs its runs left open are closed unmerged;
  its branch stays, so a new task can take code from it. A PR its runs recorded in a repository that is none of the
  project's is left open and named in `not_closed_prs`.

A task the plan closes (`closes`, `fact.core.plan_closes`) is no session's own: `apply_proposal` commented and closed it,
and the route settles its open chat and resolves its `task_filed`, as Drop does. It is refused (409) unless the committing
run's stored proposal closes that task.

A gate's chat's plan is about the gated run's task (`docs/spec/asking-a-person.md`, Talking it through): `waits` and
`replaced` do the same to it, and `goes_on` answers the gate with the plan's `gate_answer` instead, on an internal task
(a scheduled one) too. A gate already closed is left as it is: the activity's retry, or a person's answer meanwhile.

A run stopped so reports nothing to its task and notifies no one (`fact.sdk.lifecycle`). The instructions' author is the
person who last wrote in the session. Each part is idempotent, since the activity retries: a closed task is not
dropped again, a released one changes nothing, an ended run is not stopped. The committing run's own chat is not
settled here: the commit settles it as its run succeeds. The worker only, or the committing run's token, never a
pool's.
"""

from typing import Annotated

from fact.api import run_instructions
from fact.api.auth.resolvers import by_task
from fact.api.auth.scope import caller_run, require_run_project, require_run_task
from fact.api.authors import LOCAL_AUTHOR
from fact.api.chat_answers import settle_chat
from fact.api.deps import get_session
from fact.api.filed_notifications import task_triaged
from fact.api.gate_chats import find_gate
from fact.api.human_touches import touch
from fact.api.lookups import project_or_404
from fact.api.routers.failed_gates import answer_failed_gate
from fact.api.routers.human import run_handle, send_answer
from fact.api.routers.project_task_drop import NOT_PLANNED, _refuse_unless_droppable, _working
from fact.api.routers.project_task_ready import human_refusal
from fact.api.routers.project_tasks import _check_key, _read, _source
from fact.api.routers.tasks import RUN_WRITE
from fact.api.task_prs import close_prs, open_prs
from fact.api.temporal import run_client
from fact.api.write_through import write_through
from fact.core.conversation import AuthorType
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunStatus, RunTrigger
from fact.core.gates import GateAnswer
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.plan_subjects import REPLACED_STOP, WAITS_STOP, AnswerAction, PlanEnding, SubjectFate
from fact.core.run_output_keys import PROPOSAL_KEY
from fact.core.tasks import TaskSource, TaskState, drop_comment, gate_of_chat, is_internal
from fact.core.tasks.github_fields import is_human_task
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError

log = get_logger(__name__)
Session = Annotated[AsyncSession, Depends(get_session)]


async def _task_of_path_project(request: Request, session: Session) -> None:
    """Answer 404 for a task of another project than the path's, as the card's routes do, before the body is read."""
    await by_task()(request, session)


# the factory, or a run token: never a pool token
router = APIRouter(prefix="/api/v1", dependencies=[*RUN_WRITE, Depends(_task_of_path_project)])


class PlanEnded(BaseModel):
    """What the route did: the runs it stopped at their gate, and the PRs it closed, or refused to (`owner/repo#n`)."""

    stopped: list[str] = Field(default_factory=list)
    closed_prs: list[str] = Field(default_factory=list)
    not_closed_prs: list[str] = Field(default_factory=list)  # recorded in a repository that is none of the project's


async def _planning_run(request: Request, session: AsyncSession, key: str, run_id: str, *, closes: bool) -> Run:
    """
    Return the committing run: a planning run on task `key`, or the chat of a gate its run waits at.

    With `closes`, a planning run whose stored proposal closes `key` instead. A run token reaches only its own (403).
    """
    if (own := caller_run(request)) is not None and own != run_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"a token of run {own} reaches only that run")
    run = await session.get(Run, run_id)
    if run is None or run.trigger != RunTrigger.PLAN:
        raise HTTPException(status.HTTP_409_CONFLICT, f"run {run_id} is no planning run")
    if closes and key.lower() not in await _closed_keys(session, run.id):
        raise HTTPException(status.HTTP_409_CONFLICT, f"the proposal of run {run_id} does not close {key}")
    if not closes and (await _planned_task(session, run)).lower() != key.lower():
        raise HTTPException(status.HTTP_409_CONFLICT, f"run {run_id} is no planning run of {key}")
    return run


async def _closed_keys(session: AsyncSession, run_id: str) -> set[str]:
    """Return the keys, lower-cased, of the tasks the run's stored proposal closes."""
    query = select(RunOutputRow.data).where(RunOutputRow.run_id == run_id, RunOutputRow.key == PROPOSAL_KEY)
    proposal = await session.scalar(query) or {}
    return {close["key"].lower() for close in proposal.get("close") or []}


async def _planned_task(session: AsyncSession, run: Run) -> str:
    """Return the task the planning run's plan is about: its own, or, for a gate's chat, the gated run's."""
    gate = gate_of_chat(run.task_key)
    gated = await session.get(Run, gate[0]) if gate is not None else None
    return gated.task_key if gated is not None and gated.project_id == run.project_id else run.task_key


async def _answer_gate(
    request: Request, session: AsyncSession, background: BackgroundTasks, body: PlanEnding, chat: Run
) -> None:
    """Answer the gate `chat` is about as the person agreed in it; nothing when it is closed already."""
    asked = gate_of_chat(chat.task_key)
    if asked is None or body.gate_answer is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "the plan gives the gate no answer")
    run_id, gate_id = asked
    gate = await find_gate(session, run_id, gate_id)
    if not gate.is_open:
        return
    answer = GateAnswer(gate_id=gate_id, decision=body.gate_answer.decision, note=body.gate_answer.instructions)
    run = gate.run
    try:
        if run.status == RunStatus.FINISHED:  # it failed: the answer is its task's next run's
            await answer_failed_gate(request, session, background, gate, answer, await _author(session, chat.id))
        else:
            run, handle = await run_handle(request, session, run_id)
            await send_answer(run, handle, answer)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_409_CONFLICT:
            raise
        log.info("gate_answered_already", run_id=run_id, gate_id=gate_id, detail=exc.detail)
        return
    await touch(session, run)


async def _author(session: AsyncSession, run_id: str) -> str:
    """Name the person who last wrote in the session: the author of what the commit gives on their behalf."""
    query = (
        select(TaskMessage.author)
        .where(TaskMessage.run_id == run_id, TaskMessage.author_type == AuthorType.PERSON)
        .order_by(TaskMessage.id.desc())
        .limit(1)
    )
    return await session.scalar(query) or LOCAL_AUTHOR


async def _answer(  # noqa: PLR0913 - the answer's facts
    source: TaskSource, session: AsyncSession, project: str, key: str, *, body: PlanEnding, author: str
) -> tuple[list[str], str | None]:
    """
    Give the plan's answer as the card does, through the task source, and store its instructions for the next run.

    Return what was written on the issue: the labels removed and the close reason (`write_through`'s). A closed task is
    left as it is; what the card's routes refuse is refused (409) before anything is written.
    """
    waits, answer = body.subject == SubjectFate.WAITS, body.answer
    instructions = answer.instructions if answer is not None else ""
    view = await _read(source, project, key, await _working(session, project))
    removed: list[str] = []
    close_reason = None
    if view.state == TaskState.closed:
        return removed, close_reason
    human = is_human_task(view.labels)
    if human and instructions.strip():
        raise HTTPException(status.HTTP_409_CONFLICT, human_refusal(key, "takes no instructions"))
    if waits:
        if not human:  # a human task's label brings it to the Inbox once the new tasks are done
            removed = [NEEDS_HUMAN]
    elif answer is None:
        return removed, close_reason
    elif answer.action == AnswerAction.DROP:
        await _refuse_unless_droppable(session, project, view, chat=True)
        await source.drop(key, drop_comment(author, ""))
        return removed, NOT_PLANNED
    elif not human:
        removed = [NEEDS_HUMAN]
    elif answer.action == AnswerAction.DONE:
        await source.close(key)
        close_reason = "completed"
    else:
        raise HTTPException(status.HTTP_409_CONFLICT, human_refusal(key, "cannot be rescheduled"))
    if removed:
        await source.set_labels(key, add=[], remove=removed)
    await run_instructions.add(session, project, key, author, instructions)
    return removed, close_reason


async def _stop_gated(request: Request, session: AsyncSession, project: str, key: str, reason: str) -> list[str]:
    """Cancel each run of the task waiting at a gate (not a planning run), with `reason`; return their ids."""
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, func.lower(Run.task_key) == key.lower())
        .where(Run.status == RunStatus.WAITING, Run.trigger != RunTrigger.PLAN)
    )
    stopped: list[str] = []
    for run in await session.scalars(query):
        client = await run_client(request.app.state.temporal, session, run)
        try:
            await client.get_workflow_handle(run.workflow_id).cancel(reason=reason)
        except RPCError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"run {run.id} could not be stopped: {exc}") from exc
        log.info("gated_run_stopped", run_id=run.id, task_key=key, reason=reason)
        stopped.append(run.id)
    return stopped


@router.post("/projects/{project}/tasks/{key:path}/plan-ending")
async def end_plan_subject(  # noqa: PLR0913 - the route's parameters
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks, *, body: PlanEnding
) -> PlanEnded:
    """Do what the committed plan says of its task beyond the tracker writes (module docstring)."""
    _check_key(key)
    await require_run_project(request, session, project)
    await require_run_task(request, session, key)
    run = await _planning_run(request, session, key, body.run_id, closes=body.closes)
    if body.closes:
        await settle_chat(request, session, project, key)
        await task_triaged(session, key)
        await session.commit()
        log.info("plan_task_closed", task_key=key, run_id=run.id)
        return PlanEnded()
    if gate_of_chat(run.task_key) is not None and body.subject == SubjectFate.GOES_ON:
        await _answer_gate(request, session, background, body, run)
        return PlanEnded()
    if is_internal(key):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{key} is an internal task: no plan ends it")
    author = await _author(session, run.id)
    ended = PlanEnded()
    if body.subject in {SubjectFate.WAITS, SubjectFate.REPLACED}:
        reason = WAITS_STOP if body.subject == SubjectFate.WAITS else REPLACED_STOP
        ended.stopped = await _stop_gated(request, session, project, key, reason)
    if body.subject == SubjectFate.REPLACED:
        prs, refused = await open_prs(session, await project_or_404(session, project), key)
        closed, errors = await close_prs(request.app.state.settings, prs)
        if errors:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "; ".join(errors))
        ended.closed_prs = [f"{pr.repo}#{pr.number}" for pr in closed]
        ended.not_closed_prs = [f"{pr.repo}#{pr.number}" for pr in refused]
    removed, close_reason = [], None
    if body.subject in {SubjectFate.GOES_ON, SubjectFate.WAITS}:
        async with _source(request.app.state.settings, session, project) as source:
            removed, close_reason = await _answer(source, session, project, key, body=body, author=author)
    run_id = run.id  # read now: the write-through's rollback expires the row
    await session.commit()  # the instructions, kept though the mirror's write below meets a conflict
    await write_through(request, session, background, key, project=project, remove=removed, closed=close_reason)
    await session.commit()
    log.info("plan_subject_ended", task_key=key, run_id=run_id, subject=body.subject, stopped=ended.stopped)
    return ended
