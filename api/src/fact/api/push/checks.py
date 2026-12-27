"""
When to look again at what waits on whom (`push_checks`): a row written in the transaction of what happened.

The API has no timers (`docs/spec/scheduling.md`): the row says from when, and the task sync service has the API do
the checks due (`fact.api.sync.service`), so an API or a task sync that restarts loses none. `listen` hooks the
sessions, as change hints are (`fact.api.events`), so no write path forgets:

- a notification that waits: once it waited a minute; one changed any other way: now;
- a message of a conversation, a chat's run that ended: now.

A bulk `UPDATE` bypasses the hook, so its caller names the projects with `check_now` (`fact.api.notification_resolve`).
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

from fact.core.conversation_models import TaskMessage
from fact.core.enums import NotificationType, RunStatus, RunTrigger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Run
from fact.core.push_models import PushCheck
from sqlalchemy import event, insert, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

WAITS_FOR = timedelta(minutes=1)  # what arrives together makes one alert
ASKING_TYPES: frozenset[NotificationType] = frozenset(
    {
        NotificationType.GATE_WAITING,
        NotificationType.PRS_READY,
        NotificationType.DEPLOYMENT_APPROVAL,
        NotificationType.TASK_HELD,
        NotificationType.ERROR,
    }
)
# with the project problems some of which have a row on Home (`fact.api.project_problems.has_row` says which wait)
WAITING_TYPES = ASKING_TYPES | {
    NotificationType.NO_RUNNER,
    NotificationType.RUNNER_PROBLEM,
    NotificationType.POOL_PAUSED,
    NotificationType.DEFAULT_BRANCH_RED,
}
PENDING = "fact.push.pending"  # `Session.info` key: (project id, due at) of the checks the transaction asks for

type Pending = set[tuple[int | None, datetime | None]]  # due at None: now


def check_now(session: AsyncSession | Session, project_ids: Iterable[int | None]) -> None:
    """Look again at what waits on the people of these projects (None: on everyone) once the session commits."""
    pending: Pending = session.info.setdefault(PENDING, set())
    pending.update((project_id, None) for project_id in project_ids)


async def any_due(session: AsyncSession, now: datetime) -> bool:
    return await session.scalar(select(PushCheck.id).where(PushCheck.due_at <= now).limit(1)) is not None


def _asked(obj: object) -> tuple[int | None, datetime | None] | None:
    match obj:
        case Notification() if obj.notification_type not in WAITING_TYPES:
            return None
        case Notification():
            return obj.project_id, None if obj.resolved_at else obj.created_at + WAITS_FOR
        case TaskMessage():
            return obj.project_id, None
        case Run() if obj.trigger == RunTrigger.PLAN and obj.status == RunStatus.FINISHED:
            return obj.project_id, None
    return None


def listen(session_class: type[Session]) -> None:
    """Write the checks each transaction of `session_class`'s sessions asks for, as it commits."""

    def after_flush(session: Session, _context: object) -> None:
        pending: Pending = session.info.setdefault(PENDING, set())
        dirty = [o for o in session.dirty if session.is_modified(o, include_collections=False)]
        pending.update(asked for obj in (*session.new, *dirty) if (asked := _asked(obj)) is not None)

    def before_commit(session: Session) -> None:
        session.flush()
        if pending := session.info.pop(PENDING, None):
            now = utcnow()
            rows = [{"project_id": project_id, "due_at": due_at or now} for project_id, due_at in pending]
            session.execute(insert(PushCheck), rows)

    def after_rollback(session: Session) -> None:
        session.info.pop(PENDING, None)

    event.listen(session_class, "after_flush", after_flush)
    event.listen(session_class, "before_commit", before_commit)
    event.listen(session_class, "after_rollback", after_rollback)
