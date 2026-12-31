"""
End a planning draft: cancel its run, delete its work branch and settle its `proposal` output.

Discard (`fact.api.routers.planning_drafts`) and an answer on the task (`fact.api.chat_answers`) end one with
`end_draft`; a gate's chat (`fact.api.gate_chat_ends`) takes the steps it needs.
"""

import asyncio

from fact.api.draft_branches import delete_branches, open_prs
from fact.api.events import ChangeType, changed
from fact.api.notification_resolve import draft_resolved
from fact.api.temporal import rpc_error, run_client
from fact.core.enums import OPEN_RUN_STATUSES, OutputType
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY
from fact.core.tasks import planning_branch
from fastapi import HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.client import WorkflowFailureError
from temporalio.service import RPCError

log = get_logger(__name__)

STOP_WAIT = 120.0  # seconds a Discard waits for the cancelled run to end (its checkpoint push to settle)


class DraftDiscarded(BaseModel):
    run_id: str  # the planning run whose draft was discarded
    cancelled: bool  # it was open, and was cancelled
    deleted_branches: list[str]  # the repositories the work branch was deleted from


async def mark_proposal(session: AsyncSession, run_id: str, state: str) -> None:
    """Set the run's `proposal` output's state (`discarded`, `answered`), creating an empty one when it stored none."""
    query = select(RunOutputRow).where(RunOutputRow.run_id == run_id, RunOutputRow.key == PROPOSAL_KEY)
    row = await session.scalar(query)
    if row is None:
        session.add(RunOutputRow(run_id=run_id, key=PROPOSAL_KEY, output_type=OutputType.PROPOSAL, state=state))
        return
    row.state, row.updated_at = state, utcnow()


def _app(request: Request) -> GitHubApp:
    try:
        return github_app.shared_app(request.app.state.settings)
    except GitHubAppConfigError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"The GitHub App is not configured: {exc}") from exc


def _github_failed(exc: GitHubError) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, f"GitHub refused the work branch's cleanup: {exc}")


async def _refuse_open_pr(app: GitHubApp, repos: list[str], branch: str) -> None:
    """Refuse (409) while `branch` has an open PR in one of `repos`."""
    try:
        found = await open_prs(app, repos, branch)
    except GitHubError as exc:
        raise _github_failed(exc) from exc
    if found:
        detail = (
            f"The work branch {branch} has an open PR ({', '.join(found)}): its plan is being committed, or close it"
        )
        raise HTTPException(status.HTTP_409_CONFLICT, detail)


async def cancel_run(state: State, session: AsyncSession, run: Run, reason: str) -> None:
    """
    Cancel the run and wait for its workflow to end; 503 when it has not within `STOP_WAIT`, nothing deleted yet.

    A checkpoint push under way when the cancel lands is shielded and completes (`fact.sdk.checkpoints`): deleting
    the work branch before the run ends could see that push recreate it.
    """
    client = await run_client(state.temporal, session, run)
    handle = client.get_workflow_handle(run.workflow_id)
    try:
        await handle.cancel(reason=reason)
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    try:
        await asyncio.wait_for(handle.result(), STOP_WAIT)
    except TimeoutError as exc:
        detail = f"Run {run.id} is still stopping: try again once it has ended"
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail) from exc
    except (WorkflowFailureError, RPCError) as exc:  # a cancelled workflow's result raises: it ended all the same
        log.debug("draft_run_ended", run_id=run.id, error=str(exc))


async def end_draft(request: Request, session: AsyncSession, run: Run, repos: list[str], state: str) -> DraftDiscarded:
    """
    End the planning `run`'s draft, not committed: cancel the run (reason `state`), delete its work branch, mark it.

    `state` is the `proposal` output's (`discarded` by Discard, `answered` by an answer on the task,
    `fact.api.chat_answers`). 409 while the work branch has an open PR, before anything changes.
    """
    key = run.task_key
    branch, app = planning_branch(key), _app(request)
    await _refuse_open_pr(app, repos, branch)  # before anything changes
    cancelled = run.status in OPEN_RUN_STATUSES
    if cancelled:  # and ended, before the branch goes, so no checkpoint pushes after it
        await cancel_run(request.app.state, session, run, state)
    try:
        deleted = await delete_branches(app, repos, branch)
    except GitHubError as exc:
        raise _github_failed(exc) from exc
    await mark_proposal(session, run.id, state)
    changed(session, ChangeType.RUN, [run.id], run.project_id)  # its chat is settled: the open lists and counts drop it
    await draft_resolved(session, key)
    log.info("draft_ended", task_key=key, run_id=run.id, state=state, cancelled=cancelled, deleted=deleted)
    return DraftDiscarded(run_id=run.id, cancelled=cancelled, deleted_branches=deleted)
