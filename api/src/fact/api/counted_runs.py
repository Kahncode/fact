"""
Which of a task's runs count: two rules, which differ on a run stopped before it started.

Such a run (`fact.api.stopped_run.record_stopped`) has an `ended_at` and no `started_at`. A start that never reached
Temporal has neither, and counts for nobody.
"""

from fact.core.enums import OPEN_RUN_STATUSES, RunTrigger
from fact.core.models import Run
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


def counts_as_run(run: type[Run] = Run) -> ColumnElement[bool]:
    """
    Match the runs that count for the scheduler and the history: open, started, or ended.

    One stopped before it started counts: a person or the factory ended it, so what starts next must take it into account.
    """
    return or_(open_or_started(run), run.ended_at.is_not(None))


def open_or_started(run: type[Run] = Run) -> ColumnElement[bool]:
    """
    Match the runs that did something or still may: open, or started.

    One stopped before it started does not match: it said nothing in its chat, whose page goes on showing the run
    before it, with its draft, and it consumed no fire of a scheduled task.
    """
    return or_(run.status.in_(OPEN_RUN_STATUSES), run.started_at.is_not(None))


async def last_planning_run(session: AsyncSession, key: str, *, project_id: int | None = None) -> Run | None:
    """
    Return the last run of the chat on task `key`: its newest planning run that is open or started.

    Whatever work run followed it: a chat and its task's work go side by side. `project_id` narrows it to that project.
    """
    query = select(Run).where(
        func.lower(Run.task_key) == key.lower(), Run.trigger == RunTrigger.PLAN, open_or_started()
    )
    if project_id is not None:
        query = query.where(Run.project_id == project_id)
    return await session.scalar(query.order_by(Run.created_at.desc(), Run.id.desc()).limit(1))
