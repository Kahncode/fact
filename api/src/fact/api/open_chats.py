"""
A chat open on a ready task holds it from the scheduler (`docs/spec/planning-sessions.md`, The scheduler leaves the task alone).

A task's chat holds it once the chat has a message and until it is settled: the task's newest counted planning run
(trigger `plan`), whatever work run followed it, has not committed (its outcome is not `succeeded`), a message of the conversation was said in
it (`task_messages.run_id`), and neither Discard, End chat nor an answer on the task (`fact.api.chat_answers`) marked its
`proposal` output settled (`discarded`, `answered`, `ended`). That is its planning run open,
or the draft it left (`fact.api.planning_sessions.latest_draft`), also while paused, and also when it was opened beside
a run that failed since. A committed or discarded session, or a planning run opened with no message yet, holds nothing.

The scheduler applies it as `Hold.CHAT_OPEN` (`fact.api.candidates`, and `scheduler_refusal` for its own start); a
person's Run now is never refused by it. `chat_open` (`fact.api.chat_open_notifications`) brings a forgotten one to
the Inbox.
"""

from collections.abc import Collection, Sequence

from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunOutcome
from fact.core.models import RunOutputRow
from fact.core.run_history import RunRecord, newest_planning
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def uncommitted_chat(history: Sequence[RunRecord]) -> str | None:
    """Return the run of the task's chat that may be unsettled, from its counted runs newest first: its last planning run, not committed."""
    last = newest_planning(history)
    return last.run_id if last is not None and last.outcome != RunOutcome.SUCCEEDED else None


async def chat_runs(session: AsyncSession, run_ids: Collection[str]) -> set[str]:
    """Return those of the planning runs `run_ids` whose chat is unsettled: a message said in it, its proposal not settled."""
    ids = sorted(set(run_ids))
    if not ids:
        return set()
    said = set(await session.scalars(select(TaskMessage.run_id).where(TaskMessage.run_id.in_(ids)).distinct()))
    discarded = select(RunOutputRow.run_id).where(
        RunOutputRow.run_id.in_(ids), RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
    )
    return said - set(await session.scalars(discarded))


async def open_chat(session: AsyncSession, history: list[RunRecord]) -> str | None:
    """Return the run of the task's unsettled chat, from its counted runs newest first; None when no chat holds it."""
    run_id = uncommitted_chat(history)
    return run_id if run_id is not None and run_id in await chat_runs(session, [run_id]) else None
