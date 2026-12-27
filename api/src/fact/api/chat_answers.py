"""
An answer on a task settles its chat (`docs/spec/planning-sessions.md`, How a chat on a task ends: An answer).

Done, Reschedule and Drop are the same routes whether a person clicks them on the task's card or in its chat
(`fact.api.routers.project_task_ready`, `fact.api.routers.project_task_drop`): before writing anything, each settles the
task's chat when one is open (`settle_chat`). The task's newest counted run is then a planning run not committed and
not settled already: it is ended as Discard ends a draft (`fact.api.routers.planning_drafts.end_draft`), its run
cancelled and waited for, its work branch deleted, but its `proposal` output marked `answered`, not `discarded`. The
plan is gone, the conversation stays: the chat leaves the Chats list and the scheduler's hold (`fact.api.open_chats`),
its page still shows it, and the task's next run reads it as it reads every conversation of its task. The card asks
the person to confirm first when the chat holds a plan, since it is discarded.

A session task's chat, or a results chat, is never settled so: Discard ends it, and Drop refuses it. A work branch with an open PR (its plan
being committed) refuses the answer (409), before anything is written.
"""

from fact.api.counted_runs import last_open_or_started
from fact.api.planning_sessions import proposal_settled
from fact.api.repository_confirmations import project_repositories
from fact.api.routers.planning_drafts import end_draft
from fact.core.enums import RunOutcome, RunTrigger
from fact.core.models import Project
from fact.core.run_output_keys import ANSWERED
from fact.core.tasks import is_results_chat_task, is_session_task
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def settle_chat(request: Request, session: AsyncSession, project: str, key: str) -> str | None:
    """Settle the task's open chat, not committed (module docstring); return its run, None when no chat is open."""
    if is_session_task(key) or is_results_chat_task(key):
        return None
    row = await session.scalar(select(Project).where(Project.name == project))
    if row is None:
        return None
    run = await last_open_or_started(session, key, project_id=row.id)
    if run is None or run.trigger != RunTrigger.PLAN or run.outcome == RunOutcome.SUCCEEDED:
        return None
    if await proposal_settled(session, run.id):
        return None
    await end_draft(request, session, run, await project_repositories(session, row), ANSWERED)
    return run.id
