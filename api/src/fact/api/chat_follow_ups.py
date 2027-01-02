"""
When a message to a tracker task's ended chat starts a chat of its own (`docs/spec/planning-sessions.md`, After a commit).

It usually starts the task's next planning run. It cannot while the task's own work goes, as a task has one run at a time,
nor once the task is closed, as no run starts on it: a commit often leads to either, minutes after the chat ended. The
follow-up then gets a session task, as a session task's own does, and is about the task (`fact.api.chat_starts`).
"""

from fact.api.chat_reviews import pr_in_review
from fact.api.counted_runs import last_open_or_started
from fact.api.mirror.store import find
from fact.api.run_start import active_run_id
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, RunOutputRow
from fact.core.run_output_keys import ANSWERED, ENDED, PROPOSAL_KEY
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_chat_task
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def followed_apart(session: AsyncSession, project: Project, key: str) -> MirroredTask | None:
    """
    Return the task `key` whose ended chat a message goes on with in a session task of its own; None when it does not.

    None for a chat still open, a draft, one discarded (it starts afresh) and one whose PR is in review (it goes on, on
    that PR's branch).
    """
    if is_chat_task(key):
        return None
    row = await find(session, key)
    if row is None or row.minimal or row.project != project.name:
        return None
    if row.state != "closed" and await active_run_id(session, project.name, row.key) is None:
        return None
    chat = await last_open_or_started(session, row.key, project_id=project.id, trigger=RunTrigger.PLAN)
    if chat is None or chat.status != RunStatus.FINISHED:
        return None
    if chat.outcome != RunOutcome.SUCCEEDED and not await _settled_kept(session, chat.id):
        return None
    return row if await pr_in_review(session, project.name, row.key) is None else None


async def _settled_kept(session: AsyncSession, run_id: str) -> bool:
    """Whether an uncommitted chat ended and was kept: an answer on its task or End chat settled it, not Discard."""
    query = select(RunOutputRow.state).where(RunOutputRow.run_id == run_id, RunOutputRow.key == PROPOSAL_KEY)
    return await session.scalar(query) in (ANSWERED, ENDED)
