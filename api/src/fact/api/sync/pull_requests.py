"""
The pull requests phase: the change sets a finished run left open, read again so their end is recorded.

Once a run's workflow has closed, no workflow records its change set again: a run that ends `succeeded` with its change
set open sends `prs_ready` and stops (a chat's sends nothing), and one that ends
`failed`, `needs_human` or `stopped` with a PR open leaves it for a person to merge or close by hand. Two paths record
its end, through the same code (`record_if_ended`): the API's `pull_request` `closed` webhook, at once, for the change
sets holding that PR (`fact.api.webhooks.change_set_ends`), and each pass here, the backstop, which reads the PRs of
every finished run of its project whose change set is still `open`, whatever the run's outcome. Both read each PR through
`GET /repos/{repo}/pulls/{number}`. Once they all merged or closed, the change set's end is recorded (`merged`, else
`closed`) as the workflow would have, with how it merged (the output's `MERGE_REVIEW_FIELD`): a PR another run of the
task holds in a change set recorded `merged` (a later run that reused and merged it) merged as that run recorded; one
the App's bot user merged that no run recorded yet is left for a later pass, the run that merged it records it once its
step returns; any other was merged by a person after its run ended, a human review (`MergeReview.HUMAN_REVIEW`).
Recording the end resolves the run's `prs_ready` if it sent one (`fact.api.notification_resolve.output_recorded`), and
sends the run's hint, so an open page shows it, and
closes the session task of a chat that opened a `.fact/` PR, `completed` once it merged and `dropped`
once it was closed unmerged with no plan written
(`fact.api.planning_sessions.chat_change_set_ended`). That chat's work branch is deleted first
(`fact.api.chat_branches`). A change set recorded ended is not read again, so an Undo stays,
and the second path to see a PR changes nothing. A repository under the rate floor, or a PR the token cannot read, is
left for a later pass. A change set naming a repository that is none of its run's project's
(`fact.api.repository_confirmations.project_repositories`) is never read: its runner recorded it, and the App would
answer for another project's repository.
"""

from dataclasses import dataclass, field
from typing import Any

import httpx
from fact.api import analytics_runs
from fact.api.chat_branches import delete_ended_branch
from fact.api.event_topics import ChangeType
from fact.api.events import changed
from fact.api.notification_resolve import output_recorded
from fact.api.planning_sessions import chat_change_set_ended
from fact.api.repository_confirmations import outside_project
from fact.api.sync.budget import Budgets, SyncContext
from fact.api.sync.github import repo_client
from fact.core.change_set_data import StoredPR, change_set_prs
from fact.core.enums import ChangeSetState, MergeReview, OutputType, RunStatus
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.github.app_models import split_full_name
from fact.core.github.authorship import by_app
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY, MERGE_REVIEW_FIELD
from sqlalchemy import Select, and_, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass
class PullRequests:
    read: int = 0  # change sets read
    ended: list[str] = field(default_factory=list)  # run ids whose change set was recorded ended
    finished: bool = True  # False: the time box cut it


@dataclass(frozen=True)
class PrReads:
    """What reading a change set's PRs works with: the session it records in, the App, the rate budgets."""

    session: AsyncSession
    app: GitHubApp
    budgets: Budgets


def finished_open_change_sets(project_id: int | None = None) -> Select[RunOutputRow]:
    """Select the open change sets of finished runs (of one project, given its id), the longest unread first."""
    query = select(RunOutputRow).join(Run, Run.id == RunOutputRow.run_id)
    if project_id is not None:
        query = query.where(Run.project_id == project_id)
    return query.where(
        Run.status == RunStatus.FINISHED,
        RunOutputRow.key == CHANGE_SET_KEY,
        RunOutputRow.output_type == OutputType.CHANGE_SET,
        RunOutputRow.state == ChangeSetState.OPEN,
    ).order_by(RunOutputRow.updated_at)  # the longest unread first, should a time box cut the phase


@dataclass(frozen=True)
class _Ended:
    state: str  # `merged` or `closed`
    merge_review: MergeReview | None = None  # how it merged; None unless merged


async def _read_pr(ctx: PrReads, repo: str, number: int) -> dict[str, Any] | None:
    """Return the PR as `GET /repos/{repo}/pulls/{number}` returns it; None when it cannot be read now."""
    if ctx.budgets.low(repo, "core"):
        return None
    owner, name = split_full_name(repo)
    async with repo_client(ctx.app, repo, ctx.budgets) as client:
        return dict((await client.get(f"/repos/{owner}/{name}/pulls/{number}")).json())


def _pr_state(pr: dict[str, Any]) -> str:
    if pr.get("merged") or pr.get("merged_at"):
        return ChangeSetState.MERGED
    return ChangeSetState.CLOSED if pr.get("state") == "closed" else ChangeSetState.OPEN


async def _recorded_merged(ctx: PrReads, row: RunOutputRow) -> dict[tuple[str, int], MergeReview]:
    """Return how each PR another run of the same task recorded merged merged, by (repo, number)."""
    this = select(Run.project_id, Run.task_key).where(Run.id == row.run_id).subquery()
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .join(this, and_(this.c.project_id == Run.project_id, this.c.task_key == Run.task_key))
        .where(
            RunOutputRow.run_id != row.run_id,
            RunOutputRow.output_type == OutputType.CHANGE_SET,
            RunOutputRow.state == ChangeSetState.MERGED,
        )
        .order_by(RunOutputRow.updated_at)  # the latest record wins
    )
    found: dict[tuple[str, int], MergeReview] = {}
    for other in (await ctx.session.scalars(query)).all():
        review = MergeReview(other.data.get(MERGE_REVIEW_FIELD) or MergeReview.HUMAN_REVIEW)  # as `merge_review()`
        for pr in change_set_prs(other.data):
            found[pr.repo, pr.number] = review
    return found


async def _merge_review(
    ctx: PrReads, row: RunOutputRow, prs: list[tuple[StoredPR, dict[str, Any]]]
) -> MergeReview | None:
    """
    Return how the change set whose PRs (`prs`, each as stored and as GitHub returns it) all merged merged; None: leave it.

    A PR another run recorded merged merged as that run recorded it; one the App's bot user merged that no run recorded
    yet waits for the run that merged it to record it; any other a person merged, after its run ended.
    """
    recorded = await _recorded_merged(ctx, row)
    slug = None
    reviews = []
    for ref, pr in prs:
        review = recorded.get((ref.repo, ref.number))
        if review is None:
            if slug is None:
                slug = (await ctx.app.app_info()).slug
            if by_app({"user": pr.get("merged_by")}, slug):
                return None
            review = MergeReview.HUMAN_REVIEW
        reviews.append(review)
    return MergeReview.HUMAN_REVIEW if MergeReview.HUMAN_REVIEW in reviews else MergeReview.AUTO_MERGED


async def _ended(ctx: PrReads, row: RunOutputRow) -> _Ended | None:
    """Return the change set's end once every PR merged or closed; None while one is open, unread or to read again."""
    prs = []
    for ref in change_set_prs(row.data):
        pr = await _read_pr(ctx, ref.repo, ref.number)
        if pr is None or _pr_state(pr) == ChangeSetState.OPEN:
            return None
        prs.append((ref, pr))
    if not prs:
        return None
    if not all(_pr_state(pr) == ChangeSetState.MERGED for _, pr in prs):
        return _Ended(ChangeSetState.CLOSED)
    review = await _merge_review(ctx, row, prs)
    return None if review is None else _Ended(ChangeSetState.MERGED, review)


async def _names_outside(session: AsyncSession, row: RunOutputRow) -> bool:
    """Whether the change set names a repository that is none of its run's project's."""
    project = await session.scalar(select(Project).join(Run, Run.project_id == Project.id).where(Run.id == row.run_id))
    repos = [ref.repo for ref in change_set_prs(row.data)]
    outside = await outside_project(session, project, repos) if project is not None else repos
    if outside:
        log.debug("change_set_outside_project", run_id=row.run_id, repos=outside)
    return bool(outside)


async def record_if_ended(ctx: PrReads, row: RunOutputRow) -> bool:
    """
    Record the end of an open change set whose PRs all merged or closed; return whether it did. The caller commits.

    A change set recorded ended already (`row.state` no longer `open`) is left as it is. Raises the GitHub errors.
    """
    if row.state != ChangeSetState.OPEN or await _names_outside(ctx.session, row):
        return False
    ended = await _ended(ctx, row)
    if ended is None:
        return False
    repos = sorted({pr.repo for pr in change_set_prs(row.data)})
    await delete_ended_branch(ctx.session, ctx.app, row.run_id, repos)  # first: refused, a later pass does it all again
    state, was = ended.state, row.state
    row.state, row.updated_at = state, utcnow()
    if ended.merge_review is not None:
        row.data = {**row.data, MERGE_REVIEW_FIELD: ended.merge_review.value}
    await output_recorded(ctx.session, row.run_id, row.output_type, state)
    await analytics_runs.change_set_merged(ctx.session, row, was)
    await chat_change_set_ended(ctx.session, row.run_id, state)
    await _hint_run(ctx.session, row.run_id)
    return True


async def _hint_run(session: AsyncSession, run_id: str) -> None:
    """Have open pages read the run again: its output is a table no hint tracks, and a finished run is not polled."""
    project_id = await session.scalar(select(Run.project_id).where(Run.id == run_id))
    changed(session, ChangeType.RUN, [run_id], project_id)


async def read_pull_requests(ctx: SyncContext) -> PullRequests:
    """Record the end of each open change set of the project's finished runs whose PRs all merged or closed, committing each."""
    found, reads = PullRequests(), PrReads(ctx.session, ctx.app, ctx.budgets)
    for row in (await ctx.session.scalars(finished_open_change_sets(ctx.project_id))).all():
        if ctx.deadline.passed():
            found.finished = False
            break
        try:
            ended = await record_if_ended(reads, row)
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("task_sync_pull_requests_failed", run_id=row.run_id, error=str(exc))
            continue
        found.read += 1
        if ended:
            await ctx.session.commit()
            found.ended.append(row.run_id)
    return found
