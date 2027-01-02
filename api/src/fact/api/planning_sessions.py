"""
Planning session tasks (`planning-sessions.md`, The planner): the internal task New task creates, `fact:<project>/plan-<n>`.

A session task is never in the tracker. It is created with the person's first message as its body
(`create_session_task`) and its planning run starts at once (`fact.api.routers.planning`). It never queues
(`fact.api.mirror.compute.is_ready`), and lives as long as its session (`docs/spec/planning-sessions.md`, Drafts):
`session_run_ended` closes it `completed` once a run of it succeeded (the session committed; its page lists the tasks
created, the run's `tasks` output). Any other end (idle, paused, stopped, failed) leaves it open, listed in the Tasks
tab, while it holds a draft (`latest_draft`); Discard closes it `dropped`, and End chat `completed` (`fact.api.routers.planning_drafts`). A
closed session task stays as the record of its session, hidden from the Tasks tab's default list.

Resume planning (Plan on a task with a draft) starts a new run with the stored proposal and the agent session the last
run saved (`latest_draft`). Continue (Plan on a closed session task): a `dropped` one (discarded, or closed before
drafts) opens again (`reopen_session_task`); after a committed one a new session task starts whose body is the old
conversation and the keys it created (`continuation_body`), and the old one is left as it was.

The session task of a chat whose commit opened a `.fact/` PR stays open until the task sync closes it, once the PR
merges (`completed`) or is closed unmerged (`dropped`, `chat_change_set_ended`); one that wrote a plan too is
`completed` either way.
"""

from dataclasses import dataclass
from typing import Any

from fact.api.chat_about_schemas import ChatAbout
from fact.api.counted_runs import last_open_or_started
from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.derived import refresh
from fact.api.mirror.store import delete, find
from fact.api.notification_resolve import task_released
from fact.api.question_answers import said_in
from fact.core.conversation_models import TaskMessage
from fact.core.enums import ChangeSetState, RunOutcome, RunStatus, RunTrigger
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY, ENDED, PROPOSAL_KEY, SESSION_KEY, SETTLED_PROPOSALS, TASKS_KEY
from fact.core.saved_sessions import SavedSession
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import (
    DROPPED,
    SESSION_TASK_PREFIX,
    internal_key,
    is_chat_task,
    is_session_task,
    results_chat_of,
    session_task_number,
)
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

COMPLETED = "completed"  # its session committed
CREATE_ATTEMPTS = 3
DEFAULT_TITLE = "Planning session"


async def next_session_name(session: AsyncSession, project: str) -> str:
    """
    Return `plan-<n>`, one past the project's highest such number, never reused.

    Runs count too: a session task whose start failed keeps its failed run (and, with it, its row, closed:
    `session_not_started`), and a new session task under that number would take the run as its own.
    """
    start = internal_key(project, SESSION_TASK_PREFIX)
    rows = await session.scalars(select(MirroredTask.key).where(MirroredTask.key.startswith(start, autoescape=True)))
    runs = await session.scalars(select(Run.task_key).where(Run.task_key.startswith(start, autoescape=True)))
    used = [n for key in [*rows, *runs] if (n := session_task_number(key)) is not None]
    return f"{SESSION_TASK_PREFIX}{max(used, default=0) + 1}"


def session_title(message: str) -> str:
    """Return the session task's title: the first line of the person's first message, whole (its body keeps it all)."""
    return next((line.strip() for line in message.splitlines() if line.strip()), DEFAULT_TITLE)


async def create_session_task(
    session: AsyncSession, project: str, message: str, title: str | None = None, about: ChatAbout | None = None
) -> MirroredTask:
    """
    Create the project's next session task, its body `message` (the first context), and commit it; return its row.

    `about`: what its chat was opened on, kept with it (`fact.api.chat_about`).
    """
    kept = about.model_dump(mode="json") if about is not None else None
    for _ in range(CREATE_ATTEMPTS):
        name = await next_session_name(session, project)
        try:
            return await create_internal_task(
                session,
                project,
                name,
                title=title or session_title(message),
                body=message,
                work_type="feature",
                chat_about=kept,
            )
        except InternalTaskExistsError, IntegrityError:
            await session.rollback()  # another New task took this number: take the next one
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not reserve a session task number in project {project}")


async def close_session_task(session: AsyncSession, row: MirroredTask, reason: str) -> None:
    """Close the session task's row with `reason` and resolve its `task_held`; the caller commits."""
    row.close(reason, utcnow())
    await refresh(session, [row.key])
    await task_released(session, row.key)
    log.info("session_task_closed", task_key=row.key, reason=reason)


async def reopen_session_task(session: AsyncSession, row: MirroredTask) -> None:
    """Open an uncommitted session's closed task again, for Continue's new planning run; the caller commits."""
    row.reopen()
    await refresh(session, [row.key])
    log.info("session_task_reopened", task_key=row.key)


async def session_run_ended(session: AsyncSession, run: Run, was: str) -> None:
    """
    Close the session task, or results chat's, `run` worked on as completed once the run succeeded (it committed); the caller commits.

    One whose PR is open waits for it: it closes once that merges or closes (`chat_change_set_ended`).

    Any other end leaves it open: it holds a draft until Resume planning commits it or Discard closes it. Any other
    task, a run that had already ended, or a session task closed already is left as it is.
    """
    if run.status != RunStatus.FINISHED or was == RunStatus.FINISHED:
        return
    if not (is_session_task(run.task_key) or results_chat_of(run.task_key)):
        return
    if run.outcome != RunOutcome.SUCCEEDED:
        return
    if await _output_state(session, run.id, CHANGE_SET_KEY) == ChangeSetState.OPEN:
        return
    row = await find(session, run.task_key)
    if row is None or row.minimal or row.state != "open":
        return
    await close_session_task(session, row, COMPLETED)


async def chat_change_set_ended(session: AsyncSession, run_id: str, state: str) -> None:
    """
    Close a session task, or a results chat's, once its PR merged (`completed`) or closed unmerged (`dropped`); the caller commits.

    A chat that also wrote a plan (its run's `tasks` output) is `completed` even when its PR closed unmerged.

    Called by the task sync's change set pass (`fact.api.sync.pull_requests`) for each change set it records ended. A
    run of any other task, or a task closed already (an earlier session's change set of the same PR), is left as it is.
    """
    run = await session.get(Run, run_id)
    if run is None or not (is_session_task(run.task_key) or results_chat_of(run.task_key)):
        return
    row = await find(session, run.task_key)
    if row is None or row.minimal or row.state != "open":
        return
    done = state == ChangeSetState.MERGED or await _output(session, run_id, TASKS_KEY) is not None
    await close_session_task(session, row, COMPLETED if done else DROPPED)


async def session_not_started(session: AsyncSession, key: str, reason: str = DROPPED) -> None:
    """
    Undo a session task whose planning run did not start, and commit: no run at all, it goes; else it closes.

    A task with a run going is left as it is: another start won, and the task is that run's. A session task no run references is deleted, so failed starts leave nothing new behind. One a run references, even
    a start that never reached Temporal, is closed with `reason` (as it was before Continue reopened it): the run is
    kept, never unlinked.
    """
    row = await find(session, key)
    if row is None:
        return
    runs = select(Run.id).where(func.lower(Run.task_key) == key.lower()).limit(1)
    if await session.scalar(runs.where(Run.status != RunStatus.FINISHED)) is not None:
        return
    if await session.scalar(runs) is None:
        await delete(session, row)
        log.info("session_task_discarded", task_key=key)
    elif row.state == "open":
        await close_session_task(session, row, reason)
    await session.commit()


async def _last_run(session: AsyncSession, project_id: int, task_key: str) -> Run | None:
    """Return the task's newest run that started and ended; runs whose start failed are skipped."""
    query = (
        select(Run)
        .where(Run.project_id == project_id, func.lower(Run.task_key) == task_key.lower())
        .where(Run.status == RunStatus.FINISHED, Run.started_at.is_not(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


async def _output(session: AsyncSession, run_id: str, key: str) -> dict[str, Any] | None:
    query = select(RunOutputRow.data).where(RunOutputRow.run_id == run_id, RunOutputRow.key == key)
    return await session.scalar(query)


async def _output_state(session: AsyncSession, run_id: str, key: str) -> str | None:
    query = select(RunOutputRow.state).where(RunOutputRow.run_id == run_id, RunOutputRow.key == key)
    return await session.scalar(query)


async def proposal_settled(session: AsyncSession, run_id: str) -> bool:
    """
    Whether the draft of run `run_id` is gone: Discard deleted it, End chat ended it, or an answer on its task settled the chat.

    Its `proposal` output's state is then one of `SETTLED_PROPOSALS`.
    """
    return await _output_state(session, run_id, PROPOSAL_KEY) in SETTLED_PROPOSALS


@dataclass(frozen=True)
class Draft:
    """What an uncommitted planning session keeps between runs, from its last run (`planning-sessions.md`, Drafts)."""

    run: Run  # the task's last run: a planning run that ended uncommitted
    proposal: dict[str, Any] | None  # its `proposal` output
    saved: SavedSession | None  # the agent session it saved as it stopped (its `session` output)


async def chat_ended(session: AsyncSession, project_id: int, task_key: str) -> bool:
    """Whether the task's last run is a chat that End chat ended."""
    run = await _last_run(session, project_id, task_key)
    return run is not None and await _output_state(session, run.id, PROPOSAL_KEY) == ENDED


async def latest_draft(session: AsyncSession, project_id: int, task_key: str) -> Draft | None:
    """
    Return the task's draft: its last run, when that was a planning session that ended uncommitted and not discarded.

    A committed one wrote its proposal, a discarded one deleted it, and any other run since makes it stale: None.
    """
    run = await _last_run(session, project_id, task_key)
    if run is None or run.trigger != RunTrigger.PLAN or run.outcome == RunOutcome.SUCCEEDED:
        return None
    if await proposal_settled(session, run.id):
        return None
    saved = None
    if (data := await _output(session, run.id, SESSION_KEY)) is not None:
        try:
            saved = SavedSession.model_validate(data)
        except ValidationError:
            log.warning("saved_session_unreadable", run_id=run.id)
    return Draft(run=run, proposal=await _output(session, run.id, PROPOSAL_KEY), saved=saved)


async def session_committed(session: AsyncSession, row: MirroredTask) -> bool:
    """Whether the closed session task `row` was committed, or ended by End chat: closed so, or dropped as the PR its commit opened closed unmerged."""
    if row.close_reason == COMPLETED:
        return True
    project_id = await session.scalar(select(Project.id).where(Project.name == row.project))
    run = await _last_run(session, project_id, row.key) if project_id is not None else None
    return run is not None and run.outcome == RunOutcome.SUCCEEDED


async def continuation_body(session: AsyncSession, row: MirroredTask) -> str:
    """
    Return the first context of a session continuing the committed, or ended, session of `row`: its conversation, the keys created.

    The keys are its last planning run's `tasks` output; the conversation is the task's, across its runs. Only a chat's
    own task has the person's first message as its body: a tracker task's is the issue's text, which anyone may write.
    """
    project_id = await session.scalar(select(Project.id).where(func.lower(Project.name) == (row.project or "").lower()))
    plan = RunTrigger.PLAN
    run = await last_open_or_started(session, row.key, project_id=project_id, trigger=plan) if project_id else None
    ended = run is not None and run.outcome != RunOutcome.SUCCEEDED
    tasks = await _output(session, run.id, TASKS_KEY) if run is not None else None
    created = list(dict.fromkeys((tasks or {}).get("created", {}).values()))
    query = (
        select(TaskMessage)
        .where(TaskMessage.project_id == project_id, func.lower(TaskMessage.task_key) == row.key.lower())
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    messages = (await session.scalars(query)).all() if project_id is not None else []
    committed = [
        (
            f"Continues the committed planning session {row.key} ({row.title}). Its plan was committed: propose edits "
            "to the tasks it created, or new ones."
        ),
        "",
        "## The tasks it created",
        "",
        *([f"- {key}" for key in created] or ["None."]),
    ]
    opening = [f"Continues the chat {row.key} ({row.title}), which wrote no plan."] if ended else committed
    lines = [*opening, "", "## Its conversation", ""]
    first = row.body if is_chat_task(row.key) else ""
    if first and (not messages or messages[0].body != first):  # a first message with files is recorded too
        lines.append(f"**person**: {first}")
    for message in messages:
        lines += ["", f"**{message.author_type}** ({message.author}): {said_in(message)}"]
    return "\n".join(lines)
