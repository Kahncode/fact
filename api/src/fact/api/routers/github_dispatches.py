"""
A `github` pool's dispatch record (`docs/spec/09-runners-and-harnesses.md`, GitHub runners: Dispatch).

`PUT /api/v1/runs/{run_id}/github-dispatch` (`service`: the factory project's `dispatch_github_runner`; a project run's
job is recorded by `routers.runner_github_jobs`, which its runner calls with the run's token) records the Actions run
the run's runner workflow was dispatched as, in table `github_dispatches`, which the job's OIDC exchange
checks (`fact.api.github_jobs`). Recording it again changes nothing, so a retried activity is harmless; 409 when that
Actions run is recorded as another run's job, 404 for an unknown run.
"""

from typing import Annotated

from fact.api.auth import SERVICE
from fact.api.auth.policy import service
from fact.api.deps import get_session
from fact.api.github_jobs import DispatchConflictError, record_dispatch
from fact.core.models import Run
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
Session = Annotated[AsyncSession, Depends(get_session)]


class GitHubDispatchIn(BaseModel):
    repository: str = Field(min_length=3, max_length=300)  # `owner/repo`, the run's home the job runs in
    actions_run_id: int = Field(gt=0)


class GitHubDispatchOut(GitHubDispatchIn):
    run_id: str


@router.put("/runs/{run_id}/github-dispatch", dependencies=[SERVICE, service()])
async def record_github_dispatch(run_id: str, body: GitHubDispatchIn, session: Session) -> GitHubDispatchOut:
    """Record the Actions run of the run's GitHub runners job (idempotent)."""
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    try:
        await record_dispatch(session, run_id, body.repository, body.actions_run_id)
    except DispatchConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return GitHubDispatchOut(run_id=run_id, repository=body.repository, actions_run_id=body.actions_run_id)
