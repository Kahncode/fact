"""
A review, comment or check suite event: signal `github_event` to each open run waiting on that PR or issue.

The runs are found in the database: those whose change set holds the PR (`run_outputs`), those whose session action
opened it (a planning commit waiting for its PR to merge, the `action` output's `prs`), and those whose task is the
issue (a question waits for an answer on it); an issue comment on a PR may be either. The signal carries only which PR
or issue it is about; the run's wait reads GitHub at once (`fact.sdk.wakes`). A run that is not waiting ignores it, and
one Temporal no longer has is only logged: the run's own polls are the fallback.
"""

from fact.api.temporal import connect_temporal, workflow_namespaces
from fact.api.webhooks.payloads import Payload, repository, wake_targets
from fact.core.action_steps import ACTION_KEY
from fact.core.change_set_data import change_set_prs
from fact.core.enums import OPEN_RUN_STATUSES
from fact.core.gates import GITHUB_EVENT, GitHubEvent, wake_target
from fact.core.logging import get_logger
from fact.core.models import Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.tasks.base import GITHUB_PREFIX
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.service import RPCError

log = get_logger(__name__)


async def waiting_runs(session: AsyncSession, repo: str, numbers: list[int]) -> dict[str, list[int]]:
    """Return the workflow id of each open run on one of the PRs or issues `numbers` of `repo`, with which ones."""
    wanted = {wake_target(repo, n) for n in numbers}
    found: dict[str, list[int]] = {}
    tasks = [f"{GITHUB_PREFIX}{repo}#{n}".lower() for n in numbers]
    by_task = await session.execute(
        select(Run.workflow_id, Run.task_key).where(
            Run.status.in_(OPEN_RUN_STATUSES), func.lower(Run.task_key).in_(tasks)
        )
    )
    for workflow_id, task_key in by_task:
        found.setdefault(workflow_id, []).append(int(task_key.rsplit("#", 1)[1]))
    by_pr = await session.execute(
        select(Run.workflow_id, RunOutputRow.data)
        .join(RunOutputRow, RunOutputRow.run_id == Run.id)
        .where(Run.status.in_(OPEN_RUN_STATUSES), RunOutputRow.key.in_([CHANGE_SET_KEY, ACTION_KEY]))
    )
    for workflow_id, data in by_pr:
        for pr in change_set_prs(data):
            if wake_target(pr.repo, pr.number) in wanted:
                found.setdefault(workflow_id, []).append(pr.number)
    return {workflow_id: sorted(set(numbers)) for workflow_id, numbers in found.items()}


async def wake_runs(state: State, event: str, payload: Payload) -> list[str]:
    """Signal each open run waiting on what the delivery is about; return the workflow ids signalled."""
    repo, numbers = repository(payload), wake_targets(event, payload)
    if repo is None or not numbers:
        return []
    async with state.sessions() as session:
        runs = await waiting_runs(session, repo, numbers)
        namespaces = await workflow_namespaces(session, runs)
    if not runs:
        return []
    woken = []
    for workflow_id, found in runs.items():
        try:
            client = await connect_temporal(state.temporal, namespaces.get(workflow_id))  # the run's project's
        except HTTPException as exc:
            log.warning("webhook_wake_failed", github_event=event, error=str(exc.detail))
            return woken
        for number in found:
            try:
                await client.get_workflow_handle(workflow_id).signal(
                    GITHUB_EVENT, GitHubEvent(repo=repo, number=number, event=event)
                )
            except RPCError as exc:  # ended meanwhile, or gone from Temporal
                log.info("webhook_wake_skipped", workflow_id=workflow_id, error=str(exc))
                continue
            woken.append(workflow_id)
    log.info("webhook_woke_runs", github_event=event, repo=repo, numbers=numbers, runs=woken)
    return woken
