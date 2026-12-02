"""
A GitHub runners job's credentials (`docs/spec/09-runners-and-harnesses.md`, GitHub runners: Credentials).

`POST /api/v1/runner/github-job/credentials` (`runner`, policy `github_job()`) takes the job's GitHub Actions OIDC
token as its Bearer credential, verified against GitHub's JWKS with fact's audience (`fact.core.github.oidc`; 401
otherwise), and answers only for the active run fact dispatched that job for, from the runner workflow on the default
branch (`fact.api.github_jobs`; 403 otherwise). It returns that run's credentials: a `<namespace>:worker` Temporal JWT
whose subject is the run, the harness credentials from the API's settings, and a run token (`fact.api.auth.run_tokens`)
that gets the run's push tokens and artifact URLs, and nothing of another run. The job asks again for a fresh JWT.
503 while the API has no Temporal JWT key. Never log a token, the OIDC token included: the job's log is public.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER, run_tokens
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import github_job
from fact.api.deps import get_session
from fact.api.github_jobs import JobRefusedError, job_run, runner_workflows
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.core.logging import get_logger
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
Session = Annotated[AsyncSession, Depends(get_session)]
CLAUDE_TOKEN_VAR = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 (its variable's name)
log = get_logger(__name__)


class IssuedToken(BaseModel):
    token: str
    expires_at: datetime


class GitHubJobCredentials(BaseModel):
    """What a GitHub runners job runs its run with; never logged, never in a Temporal payload."""

    run_id: str
    temporal: IssuedToken  # a `<namespace>:worker` Temporal JWT, subject `run:<run id>`
    harness: dict[str, str]  # environment variables of the agent sessions: `CLAUDE_CODE_OAUTH_TOKEN`
    session: IssuedToken  # a run token: Bearer for `POST /runner/runs/{run_id}/github-token` and `/artifact-urls`


def _harness(request: Request) -> dict[str, str]:
    token = request.app.state.settings.claude_code_oauth_token
    return {CLAUDE_TOKEN_VAR: token.get_secret_value()} if token is not None else {}


@router.post("/runner/github-job/credentials", dependencies=[RUNNER, github_job()])
async def github_job_credentials(request: Request, session: Session) -> GitHubJobCredentials:
    """Exchange the job's OIDC token for its run's credentials."""
    caller: Caller = request.state.caller
    job = caller.github_job
    if job is None:  # `github_job()` refused it already
        raise HTTPException(HTTPStatus.FORBIDDEN, "not a GitHub runners job")
    try:
        run = await job_run(session, job, runner_workflows(request.app.state.settings))
    except JobRefusedError as exc:
        log.warning("github_job_refused", actions_run_id=job.run_id, repository=job.repository, reason=str(exc))
        raise HTTPException(HTTPStatus.FORBIDDEN, str(exc)) from exc
    signer: TemporalJwtSigner | None = getattr(request.app.state, "temporal_jwt", None)
    if signer is None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, "the API has no Temporal JWT key (FACT_TEMPORAL_JWT_KEY)")
    jwt = signer.issue(f"run:{run.id}")
    token, expires_at = await run_tokens.create(session, run.id)
    log.info("github_job_credentials_issued", run_id=run.id, actions_run_id=job.run_id)
    return GitHubJobCredentials(
        run_id=run.id,
        temporal=IssuedToken(token=jwt.token, expires_at=jwt.expires_at),
        harness=_harness(request),
        session=IssuedToken(token=token, expires_at=expires_at),
    )
