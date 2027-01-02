"""
A chat open on a ready task holds it from the scheduler (`docs/spec/planning-sessions.md`, The scheduler leaves the task alone).

A task's chat holds it once the chat has a message and until it is settled: the task's newest counted run is a planning
run (trigger `plan`) that has not committed (its outcome is not `succeeded`), a message of the conversation was said in
it (`task_messages.run_id`), and neither Discard, End chat nor an answer on the task (`fact.api.chat_answers`) marked its
`proposal` output settled (`discarded`, `answered`, `ended`). That is its planning run open,
or the draft it left (`fact.api.planning_sessions.latest_draft`), also while paused. A committed or discarded session,
a planning run opened with no message yet, or any later run (Run now) holds nothing.

The scheduler applies it as `Hold.CHAT_OPEN` (`fact.api.candidates`, and `scheduler_refusal` for its own start); a
person's Run now is never refused by it. `chat_open` (`fact.api.chat_open_notifications`) brings a forgotten one to
the Inbox.
"""

from collections.abc import Collection

from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunOutcome, RunTrigger
from fact.core.models import RunOutputRow
from fact.core.run_history import RunRecord
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def may_hold_chat(newest: RunRecord | None) -> bool:
    """Whether the task's newest counted run may be an unsettled chat: a planning run that did not commit."""
    return newest is not None and newest.trigger == RunTrigger.PLAN and newest.outcome != RunOutcome.SUCCEEDED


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
    newest = history[0] if history else None
    if newest is None or not may_hold_chat(newest):
        return None
    return newest.run_id if newest.run_id in await chat_runs(session, [newest.run_id]) else None
