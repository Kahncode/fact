"""
A project run's credentials and reads for its control activities (`docs/spec/19-cloud.md`, Control and runners).

`POST /api/v1/runner/runs/{run_id}/run-token` (`runner`; never a run token) issues a run token
(`fact.api.auth.run_tokens`) to the worker running the run's control activities: the control worker with its service
credential today, the run's runner with its pool token once they move there (403 for a pool token of another pool,
`fact.api.auth.scope`). The worker names the project whose version it serves and the workflow id of the activity
asking: a run of another project (403), of another workflow (403: a workflow that lies about its run id in an
activity's input gets nothing), or ended more than `run_tokens.ENDED_GRACE` ago (409) gets none: within the grace
the bookkeeping after its end (the task report, the run-end notification, the cost comment) still gets one, after a
restart of the worker too. Each call issues a new token, valid `run_tokens.LIFETIME`:
the worker keeps it and asks again before it expires.

`GET /api/v1/runner/runs/{run_id}` (`runner`, a run token of that run too) is the run as the run page reads it
(`GET /runs/{run_id}`), for the cost comment.
"""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER, run_tokens
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_artifacts, get_session
from fact.api.routers.runs import get_run
from fact.api.run_schemas import RunDetail
from fact.core.artifacts import ArtifactStore
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
Session = Annotated[AsyncSession, Depends(get_session)]
Store = Annotated[ArtifactStore, Depends(get_artifacts)]
log = get_logger(__name__)


class RunTokenIn(BaseModel):
    project: str = Field(min_length=1, max_length=200)  # the project whose version runs the activity
    workflow_id: str = Field(min_length=1, max_length=200)  # the workflow that scheduled the activity


class RunTokenOut(BaseModel):
    token: str
    expires_at: datetime


async def _own_run(request: Request, session: AsyncSession, run_id: str, body: RunTokenIn) -> Run:
    """Return the active run `run_id` of `body.project` and `body.workflow_id`; refuse any other."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    project = await session.scalar(select(Project).where(func.lower(Project.name) == body.project.lower()))
    if project is None or run.project_id != project.id:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"run {run_id} is not a run of project {body.project}")
    if run.workflow_id != body.workflow_id:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"run {run_id} is not the run of workflow {body.workflow_id}")
    if not run_tokens.live(run.status, run.ended_at, datetime.now(UTC)):
        raise HTTPException(HTTPStatus.CONFLICT, f"run {run_id} has ended: it gets no run token")
    return run


@router.post("/runner/runs/{run_id}/run-token", dependencies=[RUNNER, runner()])
async def issue_run_token(run_id: str, body: RunTokenIn, request: Request, session: Session) -> RunTokenOut:
    """Issue a token reaching only this run, for its control activities."""
    run = await _own_run(request, session, run_id, body)
    token, expires_at = await run_tokens.create(session, run.id)
    log.info("run_token_issued", run_id=run.id, project=body.project)
    return RunTokenOut(token=token, expires_at=expires_at)


@router.get("/runner/runs/{run_id}", dependencies=[RUNNER, runner(run=True)])
async def runner_run(run_id: str, request: Request, session: Session, store: Store) -> RunDetail:
    """Return the run with its steps, as the run page reads it, for a runner of its pool or its own run token."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    return await get_run(run_id, request, session, store)
