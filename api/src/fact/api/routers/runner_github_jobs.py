"""
A `github` pool's job for a project run's control activities (`docs/spec/github-runners.md`, Dispatch).

A project's control activities run on its runners, which hold no GitHub App key (`docs/spec/hosting.md`), so the
API dispatches, finds and cancels the run's GitHub runners job with its App on their behalf; the worker's
`dispatch_github_runner` and `cancel_github_runner` keep the logic (dispatch once, wait for the run to show) and call
these routes with the run's own token (`fact.worker.activities.github_runner.ApiGitHubJobs`):

- `POST /api/v1/runner/runs/{id}/github-job/find`: the Actions run the runner workflow was dispatched as for the run
  (by its `run-name`), recorded in `github_dispatches` once found (`fact.api.github_jobs.record_dispatch`, which the
  job's OIDC exchange checks); `actions_run_id` null while there is none.
- `POST /api/v1/runner/runs/{id}/github-job/dispatch`: dispatch the runner workflow for the run, with the run id, the
  factory SHA and the home SHA as its only inputs; only while the run is active.
- `POST /api/v1/runner/runs/{id}/github-job/cancel`: cancel the run's recorded Actions run (409 for one not recorded as
  this run's); `cancelled` false when it had already completed.

Each takes only the run's project's runner workflows (`.github/workflows/<file>` of its `github` pools,
`fact.api.github_jobs.runner_workflows`; 422 for another) in a confirmed repository (403 for another) of the run's project, for the caller's own run
(`runner(run=True)`: a run token for its run alone, a pool token for its pool's runs); find and cancel also within
`run_tokens.ENDED_GRACE` after the run ended, for its end. 503 while the API has no GitHub App, 502 when GitHub fails.
A dispatch GitHub did not answer, or answered with a server error, is a 500: its outcome is unknown.
"""

from http import HTTPStatus
from typing import Annotated

import httpx
from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.deps import get_session
from fact.api.github_errors import github_or_502, reason_of
from fact.api.github_jobs import WORKFLOWS_DIR, DispatchConflictError, record_dispatch, runner_workflows
from fact.api.lookups import run_or_404
from fact.api.pools import run_pools
from fact.api.routers.runner_github import _app, _run_repositories
from fact.core.enums import RunStatus
from fact.core.github import GitHubError
from fact.core.github.actions import cancel_run, dispatch_inputs, dispatch_workflow, find_run
from fact.core.logging import bind_run, get_logger
from fact.core.models import Run
from fact.core.runner_models import GitHubDispatch
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
Session = Annotated[AsyncSession, Depends(get_session)]
log = get_logger(__name__)
SHA = r"^[0-9a-f]{7,64}$"


class GitHubJobIn(BaseModel):
    repository: str = Field(min_length=3, max_length=300)  # `owner/repo`, the run's home the job runs in
    workflow: str = Field(min_length=1, max_length=200)  # the runner workflow's file, under `.github/workflows/`


class GitHubJobFindIn(GitHubJobIn):
    after: int = Field(default=0, ge=0)  # the run left its Actions runs up to this id, for another pool


class GitHubJobDispatchIn(GitHubJobIn):
    ref: str = Field(min_length=1, max_length=250)  # the home's default branch
    factory_sha: str = Field(pattern=SHA)
    home_sha: str = Field(pattern=SHA)


class GitHubJobFound(BaseModel):
    actions_run_id: int | None  # null while GitHub lists no run of the workflow for the run


class GitHubJobCancelIn(BaseModel):
    repository: str = Field(min_length=3, max_length=300)
    actions_run_id: int = Field(gt=0)


class GitHubJobCancelled(BaseModel):
    cancelled: bool  # false: it had already completed


async def _checked(request: Request, session: AsyncSession, run_id: str, repository: str) -> Run:
    """Return the caller's run once `repository` is a confirmed repository of its project; refuse anything else."""
    allowed = await _run_repositories(request, session, run_id, "control")  # 404, 403, 409 past the grace
    if repository.lower() not in allowed:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"not a repository of the run's project: {repository}")
    return await run_or_404(session, run_id)


async def _job(request: Request, session: AsyncSession, run_id: str, body: GitHubJobIn) -> Run:
    """Return the caller's run once `body` names one of its project's runner workflows in one of its repositories."""
    run = await _checked(request, session, run_id, body.repository)
    workflows = runner_workflows(await run_pools(request.app.state.settings, session, run))
    if f"{WORKFLOWS_DIR}/{body.workflow}" not in workflows:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, f"not a runner workflow of the run's project: {body.workflow}"
        )
    return run


@router.post("/runner/runs/{run_id}/github-job/find", dependencies=[RUNNER, runner(run=True)])
async def find_github_job(run_id: str, body: GitHubJobFindIn, request: Request, session: Session) -> GitHubJobFound:
    """Return the Actions run the run's job was dispatched as, recorded once found; null while there is none."""
    await _job(request, session, run_id, body)
    app = _app(request)
    with bind_run(run_id), github_or_502("cannot find the job on GitHub"):
        token = await app.installation_token(body.repository)
        async with app.api_client(token.token) as client:
            found = await find_run(client, body.repository, body.workflow, run_id, body.after)
    if found is not None:
        try:
            await record_dispatch(session, run_id, body.repository, found)
        except DispatchConflictError as exc:
            raise HTTPException(HTTPStatus.CONFLICT, str(exc)) from exc
    return GitHubJobFound(actions_run_id=found)


@router.post(
    "/runner/runs/{run_id}/github-job/dispatch",
    dependencies=[RUNNER, runner(run=True)],
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
)
async def dispatch_github_job(run_id: str, body: GitHubJobDispatchIn, request: Request, session: Session) -> None:
    """Dispatch the run's runner workflow with its three public inputs; only while the run is active."""
    run = await _job(request, session, run_id, body)
    if run.status == RunStatus.FINISHED:
        raise HTTPException(HTTPStatus.CONFLICT, f"run {run_id} has ended: no job is dispatched for it")
    app = _app(request)
    inputs = dispatch_inputs(run_id, body.factory_sha, body.home_sha)
    with bind_run(run_id), github_or_502("cannot dispatch the job"):
        token = await app.installation_token(body.repository)
    try:
        async with app.api_client(token.token) as client:
            await dispatch_workflow(client, body.repository, body.workflow, body.ref, inputs)
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("github_job_dispatch_failed", run_id=run_id, error=reason_of(exc))
        # No answer, or a server error: GitHub may have taken the dispatch. The worker's client sends a 502 again
        # (`fact.core.http_retry`), which could start a second job; a 500 it does not, and the activity's next attempt
        # looks for the job before it dispatches.
        if isinstance(exc, httpx.HTTPError) or (exc.status_code or 0) >= HTTPStatus.INTERNAL_SERVER_ERROR:
            detail = f"GitHub may or may not have taken the dispatch: {reason_of(exc)}"
            raise HTTPException(HTTPStatus.INTERNAL_SERVER_ERROR, detail) from exc
        raise HTTPException(HTTPStatus.BAD_GATEWAY, f"GitHub refused the dispatch: {reason_of(exc)}") from exc
    log.info("github_job_dispatched", run_id=run_id, repository=body.repository, workflow=body.workflow)


@router.post("/runner/runs/{run_id}/github-job/cancel", dependencies=[RUNNER, runner(run=True)])
async def cancel_github_job(
    run_id: str, body: GitHubJobCancelIn, request: Request, session: Session
) -> GitHubJobCancelled:
    """Cancel the run's recorded Actions run, unless it already completed."""
    await _checked(request, session, run_id, body.repository)
    recorded = await session.scalar(
        select(GitHubDispatch).where(GitHubDispatch.actions_run_id == str(body.actions_run_id))
    )
    if recorded is None or recorded.run_id != run_id or recorded.repository.lower() != body.repository.lower():
        raise HTTPException(HTTPStatus.CONFLICT, f"Actions run {body.actions_run_id} is not run {run_id}'s job")
    app = _app(request)
    with bind_run(run_id), github_or_502("cannot cancel the job on GitHub"):
        token = await app.installation_token(body.repository)
        async with app.api_client(token.token) as client:
            cancelled = await cancel_run(client, body.repository, body.actions_run_id)
    return GitHubJobCancelled(cancelled=cancelled)
