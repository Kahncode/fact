"""
Planning session tasks (`08-planning.md`, The planner): the internal task New task creates, `fact:<project>/plan-<n>`.

A session task is never in the tracker. It is created with the person's first message as its body
(`create_session_task`) and its planning run starts at once (`fact.api.routers.planning`). It never queues
(`fact.api.mirror.compute.is_ready`), and lives and ends with its run: `session_run_ended` closes it once the run ends,
as completed when the run succeeded (the session committed; its page lists the tasks created, the run's `tasks`
output) and as dropped otherwise (abandoned, expired, stopped, failed). A closed session task stays as the record of
its session, hidden from the Tasks tab's default list.

Continue (Plan on it): after an abandoned or expired session the same task opens again (`reopen_session_task`) and its
new run gets the handoff, the conversation and the stored proposal (`latest_proposal`); after a committed one a new
session task starts whose body is the old conversation and the keys it created (`continuation_body`), and the old one
is left as it was.
"""

from datetime import UTC, datetime
from typing import Any

from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import delete, find
from fact.api.notification_resolve import task_released
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.logging import get_logger
from fact.core.models import MirroredTask, Project, Run, RunOutputRow
from fact.core.tasks import SESSION_TASK_PREFIX, internal_key, is_session_task, session_task_number
from fact.core.types import PROPOSAL_KEY, TASKS_KEY
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

COMPLETED = "completed"  # its session committed
DROPPED = "dropped"  # its session ended uncommitted: abandoned, expired, stopped or failed
ABANDONED = "abandoned"  # the stop reason of an abandoned session, and of one that expired
CREATE_ATTEMPTS = 3
DEFAULT_TITLE = "Planning session"


async def next_session_name(session: AsyncSession, project: str) -> str:
    """
    Return `plan-<n>`, one past the project's highest session task number, so numbers are never reused.

    Runs count too: a session task whose start failed keeps its failed run (and, with it, its row, closed:
    `session_not_started`), and a new session task under that number would take the run as its own.
    """
    prefix = internal_key(project, SESSION_TASK_PREFIX)
    rows = await session.scalars(select(MirroredTask.key).where(MirroredTask.key.startswith(prefix, autoescape=True)))
    runs = await session.scalars(select(Run.task_key).where(Run.task_key.startswith(prefix, autoescape=True)))
    used = [n for key in [*rows, *runs] if (n := session_task_number(key)) is not None]
    return f"{SESSION_TASK_PREFIX}{max(used, default=0) + 1}"


def session_title(message: str) -> str:
    """Return the session task's title: the first line of the person's first message, whole (its body keeps it all)."""
    return next((line.strip() for line in message.splitlines() if line.strip()), DEFAULT_TITLE)


async def create_session_task(
    session: AsyncSession, project: str, message: str, title: str | None = None
) -> MirroredTask:
    """Create the project's next session task, its body `message` (the first context), and commit it; return its row."""
    for _ in range(CREATE_ATTEMPTS):
        name = await next_session_name(session, project)
        try:
            return await create_internal_task(
                session, project, name, title=title or session_title(message), body=message, work_type="feature"
            )
        except InternalTaskExistsError, IntegrityError:
            await session.rollback()  # another New task took this number: take the next one
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not reserve a session task number in project {project}")


async def close_session_task(session: AsyncSession, row: MirroredTask, reason: str) -> None:
    """Close the session task's row with `reason` and resolve its `task_held`; the caller commits."""
    row.state, row.close_reason, row.closed_at = "closed", reason, datetime.now(UTC)
    await task_released(session, row.key)
    log.info("session_task_closed", task_key=row.key, reason=reason)


def reopen_session_task(row: MirroredTask) -> None:
    """Open an uncommitted session's closed task again, for Continue's new planning run; the caller commits."""
    row.state, row.close_reason, row.closed_at = "open", None, None
    log.info("session_task_reopened", task_key=row.key)


async def session_run_ended(session: AsyncSession, run: Run, was: str) -> None:
    """
    Close the session task `run` worked on once it ends: completed when it succeeded, dropped otherwise; the caller commits.

    Any other task, a run that had already ended, or a session task closed already is left as it is.
    """
    if run.status != RunStatus.FINISHED or was == RunStatus.FINISHED or not is_session_task(run.task_key):
        return
    row = await find(session, run.task_key)
    if row is None or row.minimal or row.state != "open":
        return
    await close_session_task(session, row, COMPLETED if run.outcome == RunOutcome.SUCCEEDED else DROPPED)


async def session_not_started(session: AsyncSession, key: str, reason: str = DROPPED) -> None:
    """
    Undo a session task whose planning run did not start, and commit: no run at all, it goes; else it closes.

    A session task no run references is deleted, so failed starts leave nothing new behind. One a run references, even
    a start that never reached Temporal, is closed with `reason` (as it was before Continue reopened it): the run is
    kept, never unlinked.
    """
    row = await find(session, key)
    if row is None:
        return
    ran = await session.scalar(select(Run.id).where(func.lower(Run.task_key) == key.lower()).limit(1))
    if ran is None:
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


async def latest_proposal(session: AsyncSession, project_id: int, task_key: str) -> dict[str, Any] | None:
    """
    Return the stored proposal a continued session starts from: the `proposal` output of the task's last run.

    Only when that run was a planning session that ended uncommitted (abandoned, expired, stopped, failed): a committed
    one wrote its proposal, and any other run since makes it stale. None otherwise.
    """
    run = await _last_run(session, project_id, task_key)
    if run is None or run.trigger != RunTrigger.PLAN or run.outcome == RunOutcome.SUCCEEDED:
        return None
    return await _output(session, run.id, PROPOSAL_KEY)


async def continuation_body(session: AsyncSession, row: MirroredTask) -> str:
    """
    Return the first context of a session continuing the committed session of `row`: its conversation, the keys created.

    The keys are its last planning run's `tasks` output; the conversation is the session task's, across its runs.
    """
    project_id = await session.scalar(select(Project.id).where(func.lower(Project.name) == row.project.lower()))
    created: list[str] = []
    if project_id is not None and (run := await _last_run(session, project_id, row.key)) is not None:
        tasks = await _output(session, run.id, TASKS_KEY) or {}
        created = list(dict.fromkeys(tasks.get("created", {}).values()))
    query = (
        select(TaskMessage)
        .where(TaskMessage.project_id == project_id, func.lower(TaskMessage.task_key) == row.key.lower())
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    messages = (await session.scalars(query)).all() if project_id is not None else []
    lines = [
        (
            f"Continues the committed planning session {row.key} ({row.title}). Its plan was committed: propose edits "
            "to the tasks it created, or new ones."
        ),
        "",
        "## The tasks it created",
        "",
        *([f"- {key}" for key in created] or ["None."]),
        "",
        "## Its conversation",
        "",
        f"**person**: {row.body or ''}",
    ]
    for message in messages:
        lines += ["", f"**{message.author_type}** ({message.author}): {message.body}"]
    return "\n".join(lines)
