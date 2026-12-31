"""
The work branch of a chat whose `.fact/` PR ended: deleted, so the next chat on its task starts from the default branch.

Every chat on a task shares its branch (`fact.core.tasks.planning_branch`), and a commit with a `.fact/` change leaves it
as that PR's. Once the PR merged or closed, the branch would give the next chat the change again: a refused one, or one
a squash merge landed already. GitHub deletes only a merged PR's branch, and only when the repository says so.
"""

from collections.abc import Sequence

from fact.api.counted_runs import last_open_or_started
from fact.api.draft_branches import delete_branches, open_prs
from fact.api.planning_sessions import proposal_settled
from fact.core.enums import RunOutcome, RunTrigger
from fact.core.github.app import GitHubApp
from fact.core.models import Run
from fact.core.tasks import opens_own_pr, planning_branch
from sqlalchemy.ext.asyncio import AsyncSession


async def delete_ended_branch(session: AsyncSession, app: GitHubApp, run_id: str, repos: Sequence[str]) -> None:
    """
    Delete the work branch of the chat run `run_id`, whose PRs in `repos` all ended; raises the GitHub errors.

    Kept while a newer session of the chat goes on or left a draft there (its own end, or Discard, deletes it), or
    while a PR is open from it. A chat that opens its own PR (an AI edit's, on results) has a branch no other takes.
    """
    run = await session.get(Run, run_id)
    if run is None or run.trigger != RunTrigger.PLAN or opens_own_pr(run.task_key):
        return
    newest = await last_open_or_started(session, run.task_key, project_id=run.project_id, trigger=RunTrigger.PLAN)
    if newest is not None and newest.outcome != RunOutcome.SUCCEEDED and not await proposal_settled(session, newest.id):
        return
    branch = planning_branch(run.task_key)
    if not await open_prs(app, repos, branch):
        await delete_branches(app, repos, branch)
