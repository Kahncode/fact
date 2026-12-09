"""
The pull requests phase: the change sets a finished run left open, read again so their end is recorded.

Once a run's workflow has closed, no workflow records its change set again, and the API gets no PR webhook for it:
a run that ends `succeeded` with its change set open sends `prs_ready` and stops, and one that ends `failed`,
`needs_human` or `stopped` with a PR open leaves it for a person to merge or close by hand. So each pass reads,
through `GET /repos/{repo}/pulls/{number}`, the PRs of every finished run whose change set is still `open`, whatever
the run's outcome. Once they all merged or closed, it records the change set's end (`merged`, else `closed`) as the
workflow would have; a change set merged after its run ended was merged by a person, so it is recorded a human review
(`MergeReview.HUMAN_REVIEW`, the output's `MERGE_REVIEW_FIELD`). Recording the end resolves the run's `prs_ready` if it sent one
(`fact.api.notification_resolve.output_recorded`), and closes an AI edit's session task, `completed` once its PR merged
and `dropped` once it was closed unmerged (`fact.api.planning_sessions.edit_change_set_ended`). A change set recorded
ended is not read again, so an Undo stays. A
repository under the rate floor, or a PR the token cannot read, is left for a later pass.
"""

from dataclasses import dataclass, field

import httpx
from fact.api.notification_resolve import output_recorded
from fact.api.planning_sessions import edit_change_set_ended
from fact.api.sync.budget import SyncContext
from fact.api.sync.github import repo_client
from fact.core.enums import ChangeSetState, MergeReview, OutputType, RunStatus
from fact.core.github import GitHubError
from fact.core.github.app import split_full_name
from fact.core.logging import get_logger
from fact.core.models import Run, RunOutputRow, utcnow
from fact.core.types import CHANGE_SET_KEY, MERGE_REVIEW_FIELD
from sqlalchemy import select

log = get_logger(__name__)


@dataclass
class PullRequests:
    read: int = 0  # change sets read
    ended: list[str] = field(default_factory=list)  # run ids whose change set was recorded ended
    finished: bool = True  # False: the time box cut it


async def _open_change_sets(ctx: SyncContext) -> list[RunOutputRow]:
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(
            Run.status == RunStatus.FINISHED,
            RunOutputRow.key == CHANGE_SET_KEY,
            RunOutputRow.output_type == OutputType.CHANGE_SET,
            RunOutputRow.state == ChangeSetState.OPEN,
        )
        .order_by(RunOutputRow.updated_at)  # the longest unread first, should a time box cut the phase
    )
    return list((await ctx.session.scalars(query)).all())


async def _pr_state(ctx: SyncContext, repo: str, number: int) -> str | None:
    """Return `open`, `merged` or `closed`; None when it cannot be read now."""
    if ctx.budgets.low(repo, "core"):
        return None
    owner, name = split_full_name(repo)
    async with repo_client(ctx.app, repo, ctx.budgets) as client:
        pr = (await client.get(f"/repos/{owner}/{name}/pulls/{number}")).json()
    if pr.get("merged") or pr.get("merged_at"):
        return ChangeSetState.MERGED
    return ChangeSetState.CLOSED if pr.get("state") == "closed" else ChangeSetState.OPEN


async def _ended(ctx: SyncContext, row: RunOutputRow) -> str | None:
    """Return the change set's end once every PR merged or closed; None while one is open or unread."""
    states = []
    for pr in row.data.get("prs", []):
        state = await _pr_state(ctx, pr["repo"], pr["number"])
        if state in (None, ChangeSetState.OPEN):
            return None
        states.append(state)
    if not states:
        return None
    return ChangeSetState.MERGED if all(s == ChangeSetState.MERGED for s in states) else ChangeSetState.CLOSED


async def read_pull_requests(ctx: SyncContext) -> PullRequests:
    """Record the end of each open change set of a finished run whose PRs all merged or closed, committing each."""
    found = PullRequests()
    for row in await _open_change_sets(ctx):
        if ctx.deadline.passed():
            found.finished = False
            break
        try:
            state = await _ended(ctx, row)
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("task_sync_pull_requests_failed", run_id=row.run_id, error=str(exc))
            continue
        found.read += 1
        if state is None:
            continue
        row.state, row.updated_at = state, utcnow()
        if state == ChangeSetState.MERGED:  # no run is left to merge it: a person did
            row.data = {**row.data, MERGE_REVIEW_FIELD: MergeReview.HUMAN_REVIEW.value}
        await output_recorded(ctx.session, row.run_id, row.output_type, state)
        await edit_change_set_ended(ctx.session, row.run_id, state)
        await ctx.session.commit()
        found.ended.append(row.run_id)
    return found
