"""
Where a chat on results is (`docs/spec/experiments.md`, A chat on the results), read from its task's runs.

- `none`: its task is open and has neither a draft nor a PR (a start that never ran): starting again reuses it;
- `running`: its last run is open (queued, running or waiting for the person);
- `draft`: its last run is a session that ended without opening its PR, its draft kept
  (`fact.api.planning_sessions.latest_draft`): a message resumes it;
- `open_pr`: a run of it opened its PR, still open: a message starts a new session on the same work branch and PR
  (`fact.api.chat_continuation`);
- `ended`: its task closed, with its last run and the PR it opened, if any.
"""

from dataclasses import dataclass
from typing import Literal

from fact.api.counted_runs import last_open_or_started
from fact.api.planning_sessions import latest_draft
from fact.api.task_prs import OpenPR, open_prs
from fact.core.change_set_data import change_set_prs
from fact.core.enums import OPEN_RUN_STATUSES, ChangeSetState, OutputType
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

ResultsChatState = Literal["none", "draft", "open_pr", "running", "ended"]


@dataclass(frozen=True)
class ChatStands:
    """Where a results chat is: its state, last run and the PR a run of it opened."""

    state: ResultsChatState
    run: Run | None = None  # its last run that started (or is starting): the running one, the draft's
    pr: OpenPR | None = None  # its open PR, once a run opened it; an ended chat's, merged or closed
    pr_state: ChangeSetState = ChangeSetState.OPEN


async def chat_state(session: AsyncSession, project: str, task: MirroredTask) -> ChatStands:
    """Read where the chat of `task` is (module docstring)."""
    return await (_open(session, project, task) if task.state == "open" else _ended(session, task))


async def _open(session: AsyncSession, project: str, task: MirroredTask) -> ChatStands:
    run = await last_open_or_started(session, task.key)
    owner = await session.scalar(select(Project).where(Project.name == project))
    prs = (await open_prs(session, owner, task.key))[0] if owner is not None else []
    pr = prs[0] if prs else None
    if run is not None and run.status in OPEN_RUN_STATUSES:
        return ChatStands("running", run, pr)
    if owner is not None and await latest_draft(session, owner.id, task.key) is not None:
        return ChatStands("draft", run, pr)
    return ChatStands("open_pr" if pr is not None else "none", run, pr)


async def _ended(session: AsyncSession, task: MirroredTask) -> ChatStands:
    run = await last_open_or_started(session, task.key)
    found = await _last_pr(session, task.key)
    if found is None:
        return ChatStands("ended", run)
    return ChatStands("ended", run, pr=found[0], pr_state=found[1])


async def _last_pr(session: AsyncSession, key: str) -> tuple[OpenPR, ChangeSetState] | None:
    """Return the PR the task's newest change set holds, with that change set's state (open, merged, closed)."""
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(func.lower(Run.task_key) == key.lower())
        .where(RunOutputRow.key == CHANGE_SET_KEY, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .order_by(RunOutputRow.updated_at.desc(), RunOutputRow.id.desc())
    )
    for row in await session.scalars(query):
        if prs := change_set_prs(row.data):
            found = OpenPR(prs[0].repo, prs[0].number, prs[0].url)
            return found, ChangeSetState(row.state or ChangeSetState.OPEN)
    return None
