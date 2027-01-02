"""
`chat_open`: a chat nobody wrote in for 24 hours keeps a ready task from starting (`docs/spec/notifications.md`).

A chat open on a ready task holds it from the scheduler (`fact.api.open_chats`), and a draft never expires, so a
forgotten one would hold the task for good. The task sync's sweep sends one `chat_open` for such a chat once its
task's last message is `QUIET` old (`notify_open_chats`), keyed by that message and the task's last work run
(`chat_open:<task key>:<message id>[:<run id>]`): once per message and work run, so again 24 hours after a later
message, and again when the chat holds the task once more after a run that did not finish it. The task is ready: open, marked `fact:ready` (and trusted, for
an issue), without `fact:needs-human`, whose held card already brings it to the Inbox.

What resolves it (`fact.api.notification_resolve`): a message recorded in the chat, a run of the task created (a
message that resumes the draft, or Run now), the chat committed or discarded. The sweep's `resolve_settled` catches,
from state, what an event missed, and a task no longer ready.

The sweep reads the open chats on open tasks alone (`_open_chats`: the last planning run of each task no work
run goes on, joined to the task's open mirror row), never the history of every run or message.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from fact.api.chat_rule import said_in_chat
from fact.api.counted_runs import counts_as_run
from fact.api.mirror.compute import has_label, is_ready
from fact.api.mirror.conditions import running
from fact.api.notification_resolve import resolve
from fact.core.conversation_models import TaskMessage
from fact.core.enums import DEFAULT_SEVERITY, NotificationType, RunOutcome, RunTrigger
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Notification, Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

QUIET = timedelta(hours=24)  # how long a chat holding a ready task goes without a message before it is sent
BODY = (
    "Nobody wrote in this chat for 24 hours, and the task does not start while it is open. Open the chat to go on, "
    "or discard it so the task can start."
)


@dataclass(frozen=True)
class OpenChat:
    """An unsettled chat on a ready task: its planning run and the task's mirror row."""

    run: Run
    row: MirroredTask


def _last_planning() -> ColumnElement[bool]:
    """Whether no counted planning run of the same task is newer than `Run` (`fact.api.counted_runs.counts_as_run`)."""
    newer = aliased(Run)
    later = select(newer.id).where(
        newer.project_id == Run.project_id,
        newer.task_key == Run.task_key,
        newer.created_at > Run.created_at,
        newer.trigger == RunTrigger.PLAN,
        counts_as_run(newer),
    )
    return not_(exists(later))


async def _open_chats(session: AsyncSession, project_id: int) -> list[OpenChat]:
    """Read the project's unsettled chats (`fact.api.open_chats`) on ready tasks no work run goes on: few, however long the history."""
    said = exists(select(TaskMessage.id).where(TaskMessage.run_id == Run.id))
    discarded = exists(
        select(RunOutputRow.run_id).where(
            RunOutputRow.run_id == Run.id, RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
        )
    )
    query = (
        select(Run, MirroredTask)
        .join(Project, Project.id == Run.project_id)
        .join(MirroredTask, and_(MirroredTask.key == Run.task_key, MirroredTask.project == Project.name))
        .where(
            Run.project_id == project_id,
            Run.trigger == RunTrigger.PLAN,
            or_(Run.outcome.is_(None), Run.outcome != RunOutcome.SUCCEEDED),
            MirroredTask.state == "open",
            MirroredTask.minimal.is_(False),
            said,
            not_(discarded),
            _last_planning(),
            not_(running()),  # nothing waits for the chat while the task's work goes
        )
    )
    found = (await session.execute(query)).all()
    return [OpenChat(run, row) for run, row in found if is_ready(row) and not has_label(row, NEEDS_HUMAN)]


def chat_open_key(task_key: str, message_id: int, work_run_id: str | None) -> str:
    """Return the dedupe key of the `chat_open` sent after the task's last message and, if it has one, its last work run."""
    key = f"chat_open:{task_key}:{message_id}"
    return f"{key}:{work_run_id}" if work_run_id else key


async def _last_work_run(session: AsyncSession, run: Run) -> str | None:
    """Return the id of the last work run of the chat's task, one that never started included: its creation resolved the `chat_open`."""
    query = (
        select(Run.id)
        .where(Run.project_id == run.project_id, Run.task_key == run.task_key, Run.trigger != RunTrigger.PLAN)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


async def _last_message(session: AsyncSession, run: Run) -> TaskMessage | None:
    query = (
        select(TaskMessage)
        .where(TaskMessage.project_id == run.project_id, func.lower(TaskMessage.task_key) == run.task_key.lower())
        .where(said_in_chat())
        .order_by(TaskMessage.at.desc(), TaskMessage.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


async def notify_open_chats(session: AsyncSession, now: datetime, project_id: int) -> list[str]:
    """Send the `chat_open` of each chat of the project holding a ready task whose last message is `QUIET` old; return their keys."""
    sent: list[str] = []
    for chat in await _open_chats(session, project_id):
        message = await _last_message(session, chat.run)
        if message is None or now - message.at < QUIET:
            continue
        key = chat_open_key(chat.run.task_key, message.id, await _last_work_run(session, chat.run))[:300]
        if await session.scalar(select(Notification.id).where(Notification.dedupe_key == key)) is not None:
            continue
        title = f"A chat on {chat.row.title or chat.row.key} keeps it from starting"
        session.add(
            Notification(
                run_id=chat.run.id,
                project_id=chat.run.project_id,
                task_key=chat.run.task_key,
                notification_type=NotificationType.CHAT_OPEN,
                severity=DEFAULT_SEVERITY[NotificationType.CHAT_OPEN],
                title=title[:300],
                body=BODY,
                dedupe_key=key,
            )
        )
        sent.append(chat.run.task_key)
    await session.flush()
    return sent


async def resolve_settled(session: AsyncSession, project_id: int) -> int:
    """Resolve each `chat_open` of the project whose chat no longer holds a ready task: settled, or the task not ready; return how many."""
    asked = select(Notification.id, Notification.run_id).where(
        Notification.notification_type == NotificationType.CHAT_OPEN,
        Notification.resolved_at.is_(None),
        Notification.project_id == project_id,
    )
    found = (await session.execute(asked)).all()
    if not found:
        return 0
    still = {chat.run.id for chat in await _open_chats(session, project_id)}
    stale = [id_ for id_, run_id in found if run_id not in still]
    return await resolve(session, Notification.id.in_(stale)) if stale else 0
