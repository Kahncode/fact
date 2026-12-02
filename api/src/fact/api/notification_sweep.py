"""
The task sync's notification sweep, once per pass: what an event missed, read from state alone.

`resolve_stale` resolves (`fact.api.notification_resolve`):

- the `task_held` of a task whose mirror row is closed or no longer carries `fact:needs-human` (a finished run's, or
  run-less); a running run's is left to its end;
- the `run_failed` of a finished run whose task's mirror row is closed;
- the `prs_ready` of a run whose change set output is recorded `merged` or `closed`, and one created before a
  `wait_for_review` step of its run finished: a review answered it (a later round sends its own);
- the `task_filed` of a task whose mirror row is `fact:ready`, running or closed, or that has a run
  (`fact.api.filed_notifications.resolve_triaged`).

It never touches a `gate_waiting`: its gate step or its run's end resolves it. A task the mirror has no row for is
left as it is. `notify_held_tasks` (`fact.api.held_notifications`) is its other half:
the `task_held` of every held task without one.
"""

from fact.api.filed_notifications import resolve_triaged
from fact.api.held_notifications import is_held
from fact.api.notification_resolve import ENDED_CHANGE_SET, resolve
from fact.core.activity_contract import WAIT_FOR_REVIEW
from fact.core.enums import NotificationType, OutputType, RunStatus, StepExecutor, StepStatus
from fact.core.models import MirroredTask, Notification, Run, RunOutputRow, Step
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def resolve_stale(session: AsyncSession) -> int:
    """Resolve the notifications whose ask no longer applies, by state; return how many."""
    count = await _released_holds(session)
    finished = select(Run.id).where(Run.status == RunStatus.FINISHED)
    closed = select(func.lower(MirroredTask.key)).where(MirroredTask.state == "closed")
    of_closed = finished.where(func.lower(Run.task_key).in_(closed))
    count += await resolve(
        session, Notification.notification_type == NotificationType.RUN_FAILED, Notification.run_id.in_(of_closed)
    )
    ended = select(RunOutputRow.run_id).where(
        RunOutputRow.output_type == OutputType.CHANGE_SET, RunOutputRow.state.in_([str(s) for s in ENDED_CHANGE_SET])
    )
    count += await resolve(
        session, Notification.notification_type == NotificationType.PRS_READY, Notification.run_id.in_(ended)
    )
    count += await _answered_reviews(session)
    count += await resolve_triaged(session)
    return count


async def _answered_reviews(session: AsyncSession) -> int:
    """Resolve each `prs_ready` created before its run's latest finished `wait_for_review` step ended."""
    waits = (
        select(Step.run_id, func.max(Step.ended_at).label("ended"))
        .where(Step.stage_id == WAIT_FOR_REVIEW, Step.executor == StepExecutor.GATE, Step.status == StepStatus.FINISHED)
        .group_by(Step.run_id)
        .subquery()
    )
    answered = (
        select(Notification.id)
        .join(waits, waits.c.run_id == Notification.run_id)
        .where(Notification.notification_type == NotificationType.PRS_READY, Notification.created_at < waits.c.ended)
    )
    return await resolve(session, Notification.id.in_(answered))


async def _released_holds(session: AsyncSession) -> int:
    query = (
        select(Notification.id, func.coalesce(Notification.task_key, Run.task_key), Run.status)
        .outerjoin(Run, Run.id == Notification.run_id)
        .where(Notification.notification_type == NotificationType.TASK_HELD, Notification.resolved_at.is_(None))
    )
    held = [(id_, key.lower(), status) for id_, key, status in (await session.execute(query)).all() if key]
    if not held:
        return 0
    rows = await session.scalars(
        select(MirroredTask).where(func.lower(MirroredTask.key).in_({key for _, key, _ in held}))
    )
    released = {row.key.lower() for row in rows if row.state is not None and not is_held(row)}
    stale = [id_ for id_, key, status in held if key in released and status in {None, RunStatus.FINISHED}]
    return await resolve(session, Notification.id.in_(stale)) if stale else 0
