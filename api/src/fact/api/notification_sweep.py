"""
The task sync's notification sweep, once per pass, over its project: what an event missed, read from state alone.

`resolve_stale` resolves (`fact.api.notification_resolve`):

- the `task_held` of a task whose mirror row is closed or no longer carries `fact:needs-human` (a finished run's, or
  run-less), and the question of its run that failed (`fact.api.failed_questions`); a running run's is left to its end;
- the `run_failed` of a finished run whose task's mirror row is closed;
- the `prs_ready` and `deployment_approval` of a run whose change set output is recorded `merged` or `closed`, and a `prs_ready` created before a
  `wait_for_review` step of its run finished on a review that answered it (`answers_review`: not a Comment review's
  reply-only round; a later round sends its own);
- the `task_filed` of a task whose mirror row is `fact:ready`, running or closed, or that has a run
  (`fact.api.filed_notifications.resolve_triaged`);
- the `chat_open` of a chat settled, or whose task is no longer ready (`fact.api.chat_open_notifications.resolve_settled`).

It never touches the `gate_waiting` of a run going: its gate step or its run's end resolves it. A task the mirror has no row for is
left as it is. `notify_held_tasks` (`fact.api.held_notifications`) is its other half:
the `task_held` of every held task without one, with `notify_open_chats` (`fact.api.chat_open_notifications`), the
`chat_open` of each forgotten chat.
"""

from datetime import datetime

from fact.api.chat_open_notifications import resolve_settled
from fact.api.failed_questions import of_failed_run
from fact.api.filed_notifications import resolve_triaged
from fact.api.held_notifications import is_held
from fact.api.notification_resolve import ENDED_CHANGE_SET, OPEN_PRS_TYPES, answers_review, resolve
from fact.core.activity_contract import WAIT_FOR_REVIEW
from fact.core.enums import NotificationType, OutputType, RunStatus, StepExecutor, StepStatus
from fact.core.models import Notification, Run, RunOutputRow, Step
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def resolve_stale(session: AsyncSession, project_id: int) -> int:
    """Resolve the project's notifications whose ask no longer applies; return how many."""
    about = Notification.project_id == project_id
    count = await _released_holds(session, about)
    of_closed = (
        select(Run.id)
        .join(MirroredTask, func.lower(MirroredTask.key) == func.lower(Run.task_key))
        .where(Run.project_id == project_id, Run.status == RunStatus.FINISHED, MirroredTask.state == "closed")
    )
    count += await resolve(
        session,
        Notification.notification_type == NotificationType.RUN_FAILED,
        Notification.run_id.in_(of_closed),
        about,
    )
    ended = (
        select(RunOutputRow.run_id)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(
            Run.project_id == project_id,
            RunOutputRow.output_type == OutputType.CHANGE_SET,
            RunOutputRow.state.in_([str(s) for s in ENDED_CHANGE_SET]),
        )
    )
    count += await resolve(
        session, Notification.notification_type.in_(OPEN_PRS_TYPES), Notification.run_id.in_(ended), about
    )
    count += await _answered_reviews(session, about)
    count += await resolve_triaged(session, about)
    count += await resolve_settled(session, project_id)
    return count


async def _answered_reviews(session: AsyncSession, about: ColumnElement[bool]) -> int:
    """Resolve each `prs_ready` created before the latest `wait_for_review` step of its run that answered a review."""
    asked = select(Notification.run_id).where(
        Notification.notification_type == NotificationType.PRS_READY, Notification.resolved_at.is_(None), about
    )
    waits = await session.scalars(
        select(Step).where(
            Step.stage_id == WAIT_FOR_REVIEW,
            Step.executor == StepExecutor.GATE,
            Step.status == StepStatus.FINISHED,
            Step.ended_at.is_not(None),
            Step.run_id.in_(asked),
        )
    )
    answered: dict[str, datetime] = {}
    for wait in waits:
        if answers_review(wait) and wait.ended_at is not None:
            answered[wait.run_id] = max(answered.get(wait.run_id, wait.ended_at), wait.ended_at)
    if not answered:
        return 0
    before = or_(
        *(and_(Notification.run_id == run_id, Notification.created_at < ended) for run_id, ended in answered.items())
    )
    return await resolve(session, Notification.notification_type == NotificationType.PRS_READY, before)


async def _released_holds(session: AsyncSession, about: ColumnElement[bool]) -> int:
    query = (
        select(Notification.id, func.coalesce(Notification.task_key, Run.task_key), Run.status)
        .outerjoin(Run, Run.id == Notification.run_id)
        .where(
            or_(Notification.notification_type == NotificationType.TASK_HELD, of_failed_run()),
            Notification.resolved_at.is_(None),
            about,
        )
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
