"""
Drafts (`08-planning.md`, The planner): the internal task New task creates, `fact:<project>/draft-<n>`.

A draft is never in the tracker. It is created with the person's first message as its body (`create_draft`) and its
planning run starts at once (`fact.api.routers.planning`). It never queues (`fact.api.mirror.compute.is_ready`), and
lives and ends with its run: `draft_run_ended` closes it once the run ends, as completed when the run succeeded (it
applied its tasks) and as dropped otherwise (stopped, expired, failed, nothing applied). A closed draft keeps its
page, conversation and runs; Continue (Plan on it) reopens it (`reopen_draft`) and starts a new planning run with
the handoff.
"""

from datetime import UTC, datetime

from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import delete, find
from fact.api.notification_resolve import task_released
from fact.core.enums import RunOutcome, RunStatus
from fact.core.logging import get_logger
from fact.core.models import MirroredTask, Run
from fact.core.tasks import DRAFT_PREFIX, draft_number, internal_key, is_draft
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

COMPLETED = "completed"  # its run applied its tasks
DROPPED = "dropped"  # its run ended without applying any: stopped, expired, failed or nothing to do
CREATE_ATTEMPTS = 3
DEFAULT_TITLE = "Draft"


async def next_draft_name(session: AsyncSession, project: str) -> str:
    """
    Return `draft-<n>`, one past the project's highest draft number, so numbers are never reused.

    Runs count too: a draft whose start failed keeps its failed run (and, with it, its row, closed: `draft_not_started`),
    and a new draft under that number would take the run as its own.
    """
    prefix = internal_key(project, DRAFT_PREFIX)
    rows = await session.scalars(select(MirroredTask.key).where(MirroredTask.key.startswith(prefix, autoescape=True)))
    runs = await session.scalars(select(Run.task_key).where(Run.task_key.startswith(prefix, autoescape=True)))
    used = [n for key in [*rows, *runs] if (n := draft_number(key)) is not None]
    return f"{DRAFT_PREFIX}{max(used, default=0) + 1}"


def draft_title(message: str) -> str:
    """Return the draft's title: the first line of the person's first message, whole (its body keeps the message)."""
    return next((line.strip() for line in message.splitlines() if line.strip()), DEFAULT_TITLE)


async def create_draft(session: AsyncSession, project: str, message: str) -> MirroredTask:
    """Create the project's next draft, its body the person's first message, and commit it; return its row."""
    for _ in range(CREATE_ATTEMPTS):
        name = await next_draft_name(session, project)
        try:
            return await create_internal_task(
                session, project, name, title=draft_title(message), body=message, work_type="feature"
            )
        except InternalTaskExistsError, IntegrityError:
            await session.rollback()  # another New task took this number: take the next one
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not reserve a draft number in project {project}")


async def close_draft(session: AsyncSession, row: MirroredTask, reason: str) -> None:
    """Close the draft's row with `reason` and resolve its `task_held`; the caller commits."""
    row.state, row.close_reason, row.closed_at = "closed", reason, datetime.now(UTC)
    await task_released(session, row.key)
    log.info("draft_closed", task_key=row.key, reason=reason)


def reopen_draft(row: MirroredTask) -> None:
    """Open a closed draft again, for Continue's new planning run; the caller commits."""
    row.state, row.close_reason, row.closed_at = "open", None, None
    log.info("draft_reopened", task_key=row.key)


async def draft_run_ended(session: AsyncSession, run: Run, was: str) -> None:
    """
    Close the draft `run` worked on once it ends: completed when it succeeded, dropped otherwise; the caller commits.

    Any other task, a run that had already ended, or a draft closed already is left as it is.
    """
    if run.status != RunStatus.FINISHED or was == RunStatus.FINISHED or not is_draft(run.task_key):
        return
    row = await find(session, run.task_key)
    if row is None or row.minimal or row.state != "open":
        return
    await close_draft(session, row, COMPLETED if run.outcome == RunOutcome.SUCCEEDED else DROPPED)


async def draft_not_started(session: AsyncSession, key: str, reason: str = DROPPED) -> None:
    """
    Undo a draft whose planning run did not start, and commit: no run at all, it goes; else it closes.

    A draft no run references is deleted, so failed starts leave no drafts behind. A draft a run references, even a
    start that never reached Temporal, is closed with `reason` (as it was before Continue reopened it): the run is
    kept, never unlinked.
    """
    row = await find(session, key)
    if row is None:
        return
    ran = await session.scalar(select(Run.id).where(func.lower(Run.task_key) == key.lower()).limit(1))
    if ran is None:
        await delete(session, row)
        log.info("draft_discarded", task_key=key)
    elif row.state == "open":
        await close_draft(session, row, reason)
    await session.commit()
