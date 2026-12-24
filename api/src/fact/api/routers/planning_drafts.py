"""
Discard a planning draft (`planning-sessions.md`, Drafts): `POST /projects/{project}/tasks/{key}/draft/discard`.

A draft is what an uncommitted planning session keeps between runs: the proposal, the conversation, the work branch
and the agent's saved session (`fact.api.planning_sessions.latest_draft`). Discard deletes it: it cancels the planning
run when one is open (reason `discarded`; that run pushes nothing more, `fact.sdk.checkpoints`) and waits for it to
end, since a checkpoint push already under way finishes and would recreate the branch; then it deletes the work
branch in each of the project's repositories where it exists, through the App
(`fact.api.draft_branches`), marks the run's `proposal` output `discarded` (after which `latest_draft` finds none and
Plan starts afresh), closes a session task `dropped` and resolves a `draft_saved` sent before it was retired. The runs and the
conversation stay, as history.

The work branch is the draft's own (`fact.core.tasks.draft_branch`): a planning session's `fact/plan/<...>`, never
the task's branch, which Discard never touches; an AI edit's, its own session task's branch. Refused (409) unless the
task's last run is an uncommitted planning run (open or ended, not discarded already), and while the work branch has
an open PR.
"""

import asyncio
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_task
from fact.api.deps import get_session
from fact.api.draft_branches import delete_branches, open_prs
from fact.api.events import ChangeType, changed
from fact.api.mirror.store import find
from fact.api.notification_resolve import draft_resolved
from fact.api.planning_sessions import DROPPED, close_session_task, proposal_settled
from fact.api.routers.human import rpc_error
from fact.api.run_start import ACTIVE_STATUSES
from fact.api.temporal import run_client
from fact.core.enums import OutputType, RunOutcome, RunTrigger
from fact.core.github import GitHubApp, GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Repository, Run, RunOutputRow
from fact.core.run_output_keys import DISCARDED, PROPOSAL_KEY
from fact.core.tasks import draft_branch, is_session_task, parse_key
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.client import WorkflowFailureError
from temporalio.service import RPCError

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]

STOP_WAIT = 120.0  # seconds a Discard waits for the cancelled run to end (its checkpoint push to settle)


class DraftDiscarded(BaseModel):
    run_id: str  # the planning run whose draft was discarded
    cancelled: bool  # it was open, and was cancelled
    deleted_branches: list[str]  # the repositories the work branch was deleted from


async def last_run(session: AsyncSession, project_id: int, key: str) -> Run | None:
    """Return the task's newest run that is open or started; a start that never reached Temporal is skipped."""
    query = (
        select(Run)
        .where(Run.project_id == project_id, func.lower(Run.task_key) == key.lower())
        .where(or_(Run.status.in_(ACTIVE_STATUSES), Run.started_at.is_not(None)))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


async def _draft_run(session: AsyncSession, project_id: int, key: str) -> Run:
    """Return the run holding the task's draft; 409 when its last run is not an uncommitted planning run."""
    run = await last_run(session, project_id, key)
    if run is None or run.trigger != RunTrigger.PLAN or run.outcome == RunOutcome.SUCCEEDED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{key} has no planning draft: its last run is no uncommitted plan"
        )
    if await proposal_settled(session, run.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{key}'s planning draft is gone: discarded, or its task answered"
        )
    return run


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


async def discard(
    request: Request, session: AsyncSession, project_id: int, key: str, repos: list[str]
) -> DraftDiscarded:
    """
    Discard the draft of task `key`, whose runs are in project `project_id`, its work branch in `repos`; not committed.

    The module docstring's steps, for planning's Discard and AI edit's (`fact.api.routers.ai_edit`): 409 when the task
    has no draft or its work branch has an open PR; the caller audits and commits.
    """
    run = await _draft_run(session, project_id, key)
    discarded = await end_draft(request, session, run, repos, DISCARDED)
    task = await find(session, key) if is_session_task(key) else None
    if task is not None and task.state == "open":
        await close_session_task(session, task, DROPPED)
    return discarded


async def end_draft(request: Request, session: AsyncSession, run: Run, repos: list[str], state: str) -> DraftDiscarded:
    """
    End the planning `run`'s draft, not committed: cancel the run (reason `state`), delete its work branch, mark it.

    `state` is the `proposal` output's (`discarded` by Discard, `answered` by an answer on the task,
    `fact.api.chat_answers`). 409 while the work branch has an open PR, before anything changes.
    """
    key = run.task_key
    branch, app = draft_branch(key), _app(request)
    await _refuse_open_pr(app, repos, branch)  # before anything changes
    cancelled = run.status in ACTIVE_STATUSES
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


async def project_repos(session: AsyncSession, row: Project) -> list[str]:
    """Return the project's repositories, its home first: where a work branch may be."""
    repos = list(await session.scalars(select(Repository.full_name).where(Repository.project_id == row.id)))
    return list(dict.fromkeys([row.home_repo, *repos]))


@router.post("/projects/{project}/tasks/{key:path}/draft/discard", dependencies=[project("write", by_task())])
async def discard_draft(project: str, key: str, request: Request, session: Session) -> DraftDiscarded:
    """Discard the task's planning draft (module docstring); 409 when it has none or its work branch has an open PR."""
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    row = await session.scalar(select(Project).where(Project.name == project))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    discarded = await discard(request, session, row.id, key, await project_repos(session, row))
    detail = {"run_id": discarded.run_id, "deleted": discarded.deleted_branches}
    await audit.record(session, request, "task.discard", key, detail=detail)
    await session.commit()
    return discarded
