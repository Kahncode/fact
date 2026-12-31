"""
Take the ending a results chat's agent proposes (`docs/spec/experiments.md`, A chat on the results).

Nothing of a proposal happens before one of these: the person's click. Each reads the proposal again and works it out as
the project is now (`fact.api.results_endings`), so it does what its button said or is refused (409).

- `POST /runs/{run_id}/ending/start` (`project(write)`): Run more, Compare or Run. It starts the runs its button named,
  409 when their number changed, records the ending, closes the chat's task `completed` and settles its run as a gate's
  chat is (`fact.api.gate_chat_ends`).
- `POST /runs/{run_id}/ending/change` (`project(admin)`): Ship, Try on live runs or Drop. It records the ending, then
  tells the session to go on (`SessionActionType.CHANGE`): the agent changes `.fact/` in the same chat, whose people are
  its project's admins from then on (`fact.api.results_rights`). A draft goes on in a new run. A session that refuses
  leaves nothing recorded; one that does not answer in time may still take it, so the record stays, `unconfirmed`, and
  the same ending can be taken again.
"""

from typing import Annotated, NoReturn

from fact.api import audit
from fact.api.analysis_requests import start_scored
from fact.api.auth import USER
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_run
from fact.api.authors import author_of
from fact.api.benchmark_fills import RUN, NoKeyError, fill
from fact.api.comparison_asks import start
from fact.api.comparison_steps import settle
from fact.api.counted_runs import last_open_or_started
from fact.api.deps import get_session
from fact.api.gate_chat_ends import end_chats
from fact.api.planning_drafts import mark_proposal
from fact.api.planning_sessions import COMPLETED, close_session_task
from fact.api.results_chat_schemas import (
    EndingChanged,
    EndingChangeIn,
    EndingStarted,
    EndingStartIn,
    ResultsChatIn,
)
from fact.api.results_chats import can_take, chat_state, proposed_ending, taken_ending
from fact.api.results_endings import Worked, work_out
from fact.api.routers.interactive import act
from fact.api.routers.results_chats import chat_of, start_chat_run
from fact.api.scheduler import start_ready
from fact.core.conversation import AuthorType, MessageSource
from fact.core.conversation_models import TaskMessage
from fact.core.enums import OPEN_RUN_STATUSES, OutputType
from fact.core.gates import ALREADY_CHANGES, SessionAction, SessionActionType
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, RunOutputRow
from fact.core.results_endings import CHANGES, ENDING_KEY, LABELS, EndingName, TakenEnding
from fact.core.run_output_keys import ANSWERED
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import ResultsChatKey, internal_key
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


def _refuse(detail: str) -> NoReturn:
    raise HTTPException(status.HTTP_409_CONFLICT, detail)


async def _open_task(session: AsyncSession, project: Project, run: Run, name: EndingName) -> MirroredTask:
    """Return the chat's task, locked so two clicks take one ending; 409 once it ended, moved on or `name` is late."""
    query = (
        select(MirroredTask)
        .where(func.lower(MirroredTask.key) == run.task_key.lower())
        .options(undefer(MirroredTask.body))
    )
    task = await session.scalar(query.with_for_update())
    newest = await last_open_or_started(session, run.task_key, project_id=project.id)
    if task is None or task.state != "open" or newest is None or newest.id != run.id:
        _refuse("This chat has ended or gone on in another run: open it again")
    if not can_take(await taken_ending(session, run.task_key), name):
        _refuse("An ending was taken in this chat already")
    return task


async def _worked(
    request: Request, session: AsyncSession, run_id: str, name: EndingName
) -> tuple[Run, Project, MirroredTask, Worked]:
    """Return the chat of the run and its proposed ending `name` as it stands now; 409 when it cannot be taken."""
    run = await session.get_one(Run, run_id)  # the policy found it
    chat: ResultsChatKey = chat_of(run.task_key)
    project = await session.get_one(Project, run.project_id)
    task = await _open_task(session, project, run, name)
    ending = await proposed_ending(session, run.id)
    if ending is None or ending.name != name:
        _refuse(f"The agent does not propose {LABELS[name]} now")
    worked = await work_out(request.app.state.settings, session, project, chat, ending)
    if worked.offer.refused is not None:
        _refuse(worked.offer.refused)
    return run, project, task, worked


def _record(session: AsyncSession, run: Run, taken: TakenEnding) -> None:
    session.add(
        RunOutputRow(
            run_id=run.id,
            key=ENDING_KEY,
            output_type=OutputType.ENDING,
            state=taken.name,
            data=taken.model_dump(mode="json"),
        )
    )


@router.post("/runs/{run_id}/ending/start", dependencies=[project_policy("write", by_run())])
async def start_ending(
    run_id: str, body: EndingStartIn, request: Request, session: Session, background: BackgroundTasks
) -> EndingStarted:
    """Start the runs the proposed ending names, exactly `runs` of them, and end the chat (module docstring)."""
    if body.name in CHANGES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{LABELS[body.name]} changes .fact/: it starts no run"
        )
    run, project, task, worked = await _worked(request, session, run_id, body.name)
    runs, state = worked.offer.runs or 0, request.app.state
    if runs != body.runs:
        _refuse(f"This would start {runs} run{'' if runs == 1 else 's'} now, not {body.runs}: look again")
    author, name = await author_of(request, session), project.name
    comparison = None
    if worked.asked is not None:
        comparison = (await start(session, worked.asked, request.state.viewer.user_id)).id
    taken = TakenEnding(name=body.name, variants=_arms(worked), by=author, runs=runs, comparison=comparison)
    _record(session, run, taken)
    said = f"Queued {runs} run{'' if runs == 1 else 's'}"
    _say(session, run, author, said)
    await mark_proposal(session, run.id, ANSWERED)
    await close_session_task(session, task, COMPLETED)
    detail = taken.model_dump(mode="json", exclude_none=True)
    await audit.record(session, request, "results_chat.ending", run.task_key, project=project, detail=detail)
    if worked.asked is None:
        await _run_task(session, project, chat_of(run.task_key), worked)  # commits, all of the above with it
    await session.commit()
    if comparison is not None:
        await settle(session, project.id)
        background.add_task(start_scored, state, name)  # one whose runs were all done is reported on at once
    background.add_task(start_ready, state, name)
    background.add_task(end_chats, state, [run_id])
    log.info("results_ending_started", run_id=run_id, ending=body.name, runs=runs, comparison=comparison)
    return EndingStarted(comparison=comparison, runs=runs)


def _arms(worked: Worked) -> list[str]:
    return list(worked.asked.scope.arms) if worked.asked is not None else []


def _say(session: AsyncSession, run: Run, author: str, body: str) -> None:
    session.add(
        TaskMessage(
            project_id=run.project_id,
            task_key=run.task_key,
            run_id=run.id,
            key=ENDING_KEY,
            author_type=AuthorType.PERSON,
            author=author,
            source=MessageSource.ENDING,
            body=body,
            questions=[],
            answers=[],
            at=utcnow(),
        )
    )


async def _run_task(session: AsyncSession, project: Project, chat: ResultsChatKey, worked: Worked) -> None:
    """Fill the benchmark task's point of the current key; commits."""
    if worked.config is None:  # an ending that was not refused read it
        return
    key = internal_key(project.name, chat.name)
    try:
        filling = await fill(session, project, worked.config.benchmarks, RUN, tasks=[key])
    except NoKeyError as exc:
        _refuse(str(exc))
    if filling is None:
        _refuse(f"{key} is no benchmark task any more")


@router.post("/runs/{run_id}/ending/change", dependencies=[project_policy("admin", by_run())])
async def change_ending(run_id: str, body: EndingChangeIn, request: Request, session: Session) -> EndingChanged:
    """Have the agent go on with the proposed ending that changes `.fact/`, in the same chat (module docstring)."""
    if body.name not in CHANGES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{LABELS[body.name]} starts runs: it changes no file"
        )
    run, project, task, worked = await _worked(request, session, run_id, body.name)
    author, open_now, key = await author_of(request, session), run.status in OPEN_RUN_STATUSES, run.task_key
    taken = TakenEnding(name=body.name, variants=list(worked.variants), by=author)
    now = await chat_state(session, project.name, task)
    again = await taken_ending(session, key) is not None  # an earlier click's, which the session may have taken
    if not again:
        _record(session, run, taken.model_copy(update={"unconfirmed": True}))
    await session.commit()  # first: whoever writes in the chat from here on is an admin
    goes_on = run_id
    try:
        if open_now:
            action = SessionAction(
                action=SessionActionType.CHANGE, text=worked.instruction, label=LABELS[body.name], author=author
            )
            await _tell(request, session, run_id, action)
        else:  # a draft: its next run changes files from its first turn
            chat = chat_of(key)
            message = ResultsChatIn(
                subject=chat.subject, name=chat.name, message=worked.instruction, answers=[], files=[]
            )
            goes_on = (await start_chat_run(request, session, project, task, now, message)).run_id
    except Exception as exc:
        await session.rollback()
        refused = not open_now or (isinstance(exc, HTTPException) and exc.status_code == status.HTTP_409_CONFLICT)
        if refused and not again:  # it never took effect: the chat goes on as a discussion
            await _forget(session, run_id)
            await session.commit()
        raise
    await _forget(session, run_id)
    _record(session, run, taken)
    detail = taken.model_dump(mode="json", exclude_none=True)
    await audit.record(session, request, "results_chat.ending", key, project=project, detail=detail)
    await session.commit()
    log.info("results_ending_changes", run_id=goes_on, ending=body.name)
    return EndingChanged(run_id=goes_on)


async def _tell(request: Request, session: AsyncSession, run_id: str, action: SessionAction) -> None:
    """Send the session its `change`; one that says it already changes files took it from an earlier click."""
    try:
        await act(request, session, run_id, action)
    except HTTPException as exc:
        if exc.detail != ALREADY_CHANGES:
            raise


async def _forget(session: AsyncSession, run_id: str) -> None:
    await session.execute(delete(RunOutputRow).where(RunOutputRow.run_id == run_id, RunOutputRow.key == ENDING_KEY))
