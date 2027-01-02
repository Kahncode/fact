"""
Which chat a run is part of, and the projects its agent may reach there (`docs/spec/chat-access.md`).

A chat may take several runs, as a message to a draft starts the next one. It is named by its first: the oldest of its
task's session runs since its last session that was settled (committed, answered, ended or discarded), whatever work
run went beside or after them. A later chat on the same task is another chat, which nothing allowed before holds for.
"""

from fact.api.auth.access import ChatScope
from fact.api.counted_runs import open_or_started
from fact.core.chat_request_models import ChatGrant
from fact.core.enums import RunOutcome, RunTrigger
from fact.core.models import Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def first_run(session: AsyncSession, run: Run) -> str:
    """Return the id of the first run of the chat `run` is part of."""
    of_task = (
        Run.project_id == run.project_id,
        func.lower(Run.task_key) == run.task_key.lower(),
        Run.trigger == RunTrigger.PLAN,
        Run.created_at < run.created_at,
        open_or_started(),
    )
    settled = exists().where(
        RunOutputRow.run_id == Run.id, RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
    )
    ended = or_(Run.outcome == RunOutcome.SUCCEEDED, settled)
    before = await session.scalar(select(func.max(Run.created_at)).where(*of_task, ended))
    query = select(Run.id).where(*of_task)
    if before is not None:
        query = query.where(Run.created_at > before)
    return await session.scalar(query.order_by(Run.created_at, Run.id).limit(1)) or run.id


async def scope_of(session: AsyncSession, run: Run, user_id: int) -> ChatScope:
    """Return what the person's token reaches in the chat of `run`."""
    chat = await first_run(session, run)
    granted = select(ChatGrant.granted_project_id).where(
        ChatGrant.chat_run_id == chat, ChatGrant.user_id == user_id, ChatGrant.granted_project_id.is_not(None)
    )
    others = {each for each in await session.scalars(granted) if each is not None}
    return ChatScope(run.id, chat, run.project_id, run.task_key, frozenset({run.project_id, *others}))
