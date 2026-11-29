"""
The task sync's notification sweep, once per pass: what an event missed, read from state alone.

`resolve_stale` resolves (`fact.api.notification_resolve`):

- the `task_held` of a task whose mirror row is closed or no longer carries `fact:needs-human` (a finished run's, or
  run-less); a running run's is left to its end;
- the `run_failed` and `usage_wait` of a finished run whose task's mirror row is closed;
- the `usage_wait` of any finished run: it waits no more;
- the `prs_ready` of a run whose change set output is recorded `merged` or `closed`.

It never touches a `gate_waiting`: its gate step or its run's end resolves it. A task the mirror has no row for (a
file task no longer ready) is left as it is. `notify_held_tasks` (`fact.api.held_notifications`) is its other half:
the `task_held` of every held task without one.
"""

from fact.api.held_notifications import is_held
from fact.api.notification_resolve import ENDED_CHANGE_SET, TASK_RUN_KINDS, resolve
from fact.core.enums import NotificationKind, OutputKind, RunStatus
from fact.core.models import MirroredTask, Notification, Run, RunOutputRow
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def resolve_stale(session: AsyncSession) -> int:
    """Resolve the notifications whose ask no longer applies, by state; return how many."""
    count = await _released_holds(session)
    finished = select(Run.id).where(Run.status == RunStatus.FINISHED)
    closed = select(func.lower(MirroredTask.key)).where(MirroredTask.state == "closed")
    of_closed = finished.where(func.lower(Run.task_key).in_(closed))
    count += await resolve(session, Notification.kind.in_(TASK_RUN_KINDS), Notification.run_id.in_(of_closed))
    count += await resolve(session, Notification.kind == NotificationKind.USAGE_WAIT, Notification.run_id.in_(finished))
    ended = select(RunOutputRow.run_id).where(
        RunOutputRow.kind == OutputKind.CHANGE_SET, RunOutputRow.state.in_([str(s) for s in ENDED_CHANGE_SET])
    )
    count += await resolve(session, Notification.kind == NotificationKind.PRS_READY, Notification.run_id.in_(ended))
    return count


async def _released_holds(session: AsyncSession) -> int:
    query = (
        select(Notification.id, func.coalesce(Notification.task_key, Run.task_key), Run.status)
        .outerjoin(Run, Run.id == Notification.run_id)
        .where(Notification.kind == NotificationKind.TASK_HELD, Notification.resolved_at.is_(None))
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
