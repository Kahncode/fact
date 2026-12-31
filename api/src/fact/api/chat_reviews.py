"""
A project's chat in review: its commit also opened its `.fact/` change as a PR, which a person has not settled yet.

`docs/spec/planning-sessions.md`, A plan with a `.fact/` change. Its run ended `succeeded` with its change set `open`,
which the task sync and GitHub's webhook record merged or closed (`fact.api.sync.pull_requests`). Until then the chat
stays in the list (`fact.api.chat_rule`), its session task open, and a message to it starts a session on the PR's branch.
"""

from fact.api.chat_continuation import continuation, conversation
from fact.api.counted_runs import last_open_or_started
from fact.api.mirror.store import find
from fact.api.task_prs import OpenPR
from fact.core.change_set_data import change_set_prs
from fact.core.enums import ChangeSetState, RunOutcome, RunTrigger
from fact.core.models import Project, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _pr_in_review(session: AsyncSession, project: str, key: str) -> OpenPR | None:
    """Return the open PR of the chat on task `key`: its last session's, once committed, whatever other run followed; else None."""
    owner = await session.scalar(select(Project.id).where(Project.name == project))
    run = await last_open_or_started(session, key, project_id=owner, trigger=RunTrigger.PLAN)
    if run is None or run.outcome != RunOutcome.SUCCEEDED:
        return None
    query = select(RunOutputRow.data).where(
        RunOutputRow.run_id == run.id, RunOutputRow.key == CHANGE_SET_KEY, RunOutputRow.state == ChangeSetState.OPEN
    )
    prs = change_set_prs(await session.scalar(query) or {})
    return OpenPR(prs[0].repo, prs[0].number, prs[0].url) if prs else None


async def review_context(settings: Settings, session: AsyncSession, project: str, key: str) -> str:
    """Return the first context of a new session on a chat in review, its conversation, PR and reviews; "" on any other."""
    pr = await _pr_in_review(session, project, key)
    task = await find(session, key) if pr is not None else None
    return await continuation(settings, session, task, pr) if task is not None and pr is not None else ""


async def said_before(session: AsyncSession, key: str) -> str:
    """Return what the chat on task `key` said so far, for a run that goes on with it."""
    return "\n".join(await conversation(session, key))
