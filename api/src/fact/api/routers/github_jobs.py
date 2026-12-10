"""
A GitHub runners job's credentials (`docs/spec/09-runners-and-harnesses.md`, GitHub runners: Credentials).

`POST /api/v1/runner/github-job/credentials` (`runner`, policy `github_job()`) takes the job's GitHub Actions OIDC
token as its Bearer credential, verified against GitHub's JWKS with fact's audience (`fact.core.github.oidc`; 401
otherwise), and answers only for the active run fact dispatched that job for, from the runner workflow on the default
branch (`fact.api.github_jobs`; 403 otherwise). It returns that run's credentials: a `<namespace>:worker` Temporal JWT
whose subject is the run and a run token (`fact.api.auth.run_tokens`) that gets the run's push tokens, artifact URLs and
step records, and nothing of another run, with the run's project. No harness credential: fact stores none, and the
job fills its harnesses' secrets from the project's Actions secrets (`fact.worker.secrets`).
The job asks again for a fresh JWT. 503 while the API has no Temporal JWT key. Never log a token, the OIDC token
included: the job's log is public.

`GET /api/v1/runner/runs/{run_id}/status` (`runner`, a run token of that run too) is the run's status: the job
watches it, and exits once the run has ended (`finished`, or its run token no longer valid: 401).
"""

from datetime import datetime
from functools import partial
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER, run_tokens
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import github_job, runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.github_jobs import JobRefusedError, job_run, runner_workflows
from fact.api.pools import run_pools
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.core.enums import RunStatus
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
Session = Annotated[AsyncSession, Depends(get_session)]
log = get_logger(__name__)


class IssuedToken(BaseModel):
    token: str
    expires_at: datetime


class GitHubJobCredentials(BaseModel):
    """What a GitHub runners job runs its run with; never logged, never in a Temporal payload."""

    run_id: str
    project: str  # the run's project: its home's `.fact/` is what the job loads
    temporal: IssuedToken  # a `<namespace>:worker` Temporal JWT of the run's namespace alone, subject `run:<run id>`
    session: IssuedToken  # a run token: Bearer for `POST /runner/runs/{run_id}/github-token` and `/artifact-urls`


async def _workflows(settings: Settings, session: AsyncSession, run: Run) -> frozenset[str]:
    """Return the runner workflows a job of `run` may run: its project's `github` pools' (`run_pools`)."""
    return runner_workflows(await run_pools(settings, session, run))


@router.post("/runner/github-job/credentials", dependencies=[RUNNER, github_job()])
async def github_job_credentials(request: Request, session: Session) -> GitHubJobCredentials:
    """Exchange the job's OIDC token for its run's credentials."""
    caller: Caller = request.state.caller
    job = caller.github_job
    if job is None:  # `github_job()` refused it already
        raise HTTPException(HTTPStatus.FORBIDDEN, "not a GitHub runners job")
    try:
        run = await job_run(session, job, partial(_workflows, request.app.state.settings, session))
    except JobRefusedError as exc:
        log.warning("github_job_refused", actions_run_id=job.run_id, repository=job.repository, reason=str(exc))
        raise HTTPException(HTTPStatus.FORBIDDEN, str(exc)) from exc
    signer: TemporalJwtSigner | None = getattr(request.app.state, "temporal_jwt", None)
    if signer is None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, "the API has no Temporal JWT key (FACT_TEMPORAL_JWT_KEY)")
    project = await session.get(Project, run.project_id)
    if project is None:  # the dispatch record keeps its project: never deleted under an active run
        raise HTTPException(HTTPStatus.FORBIDDEN, f"run {run.id} has no project")
    jwt = signer.issue(f"run:{run.id}", [project_namespace(request.app.state.settings.temporal, project.name)])
    token, expires_at = await run_tokens.create(session, run.id)
    log.info("github_job_credentials_issued", run_id=run.id, actions_run_id=job.run_id)
    return GitHubJobCredentials(
        run_id=run.id,
        project=project.name,
        temporal=IssuedToken(token=jwt.token, expires_at=jwt.expires_at),
        session=IssuedToken(token=token, expires_at=expires_at),
    )


class RunnerRunStatus(BaseModel):
    run_id: str
    status: RunStatus


@router.get("/runner/runs/{run_id}/status", dependencies=[RUNNER, runner(run=True)])
async def runner_run_status(run_id: str, request: Request, session: Session) -> RunnerRunStatus:
    """Return the run's status, for a runner of its pool or its own job; 404 for a run that does not exist."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    return RunnerRunStatus(run_id=run.id, status=run.status)
