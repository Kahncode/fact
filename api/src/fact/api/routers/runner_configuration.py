"""
`POST /runs/{id}/runner-configuration-error`: a step of the run found its machine not set up for its work.

The worker's `pause_misconfigured_pool` control activity calls it (`fact.sdk.runner_configuration`,
`docs/spec/runner-pools.md`, A runner configuration error pauses its pool). The run's pool, the one its slot is in, is paused as fact's own pause
(`set_by` `fact`), with no end: a runner neither shortens nor clears it, only a person resumes it
(`DELETE /pools/{project}/{pool}/pause`). The reason names the machine and what it lacks. The pause is recorded as the
pool's in the audit log, and kept as a project problem, whose Inbox item is its one notification. The same error again,
from another run or an activity's retry, records and notifies nothing more.

An error a workflow's code raised (`fact.sdk.workflow_errors`) comes with its `file` and `line`: the same pause, whose reason
names them instead of the machine, which has nothing to fix.
"""

from typing import Annotated

from fact.api import pool_pauses
from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.pools import run_pools
from fact.api.project_problem_inbox import keep_soon
from fact.api.routers.pool_pauses import PAUSE_REASON_MAX_CHARS
from fact.core.models import Project, Run
from fact.core.pool_pause import PoolPause, machine_reason
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


class RunnerConfigurationErrorIn(BaseModel):
    reason: str = Field(min_length=1, max_length=PAUSE_REASON_MAX_CHARS)  # what it lacks and the fix, never a value
    machine: str | None = Field(default=None, max_length=200)  # its machine id; None: not known
    stage_id: str | None = Field(default=None, max_length=100)  # the step that raised it
    file: str | None = Field(default=None, max_length=500)  # of an error of the workflow's code; None: the machine's
    line: int | None = Field(default=None, ge=1)
    home_sha: str | None = Field(default=None, max_length=40)  # the home's commit holding `file`; None: not its own


@router.post("/runs/{run_id}/runner-configuration-error", dependencies=[RUNNER, runner(run=True)])
async def pause_misconfigured_pool(
    run_id: str, body: RunnerConfigurationErrorIn, request: Request, session: Session, background: BackgroundTasks
) -> PoolPause:
    """Pause the run's pool until a person resumes it: a machine of it is not set up, or its workflow's code failed."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    project = await session.get_one(Project, run.project_id)
    settings = request.app.state.settings
    pool = run.pool or next((p.name for p in await run_pools(settings, session, run)), None)
    if not pool:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {project.name} has no runner pool to pause")
    name = project.name
    reason = machine_reason(body.machine, body.reason) if body.machine and body.file is None else body.reason
    detail = {"machine": body.machine, "step": body.stage_id, "reason": body.reason}
    pause, changed = await pool_pauses.pause_misconfigured(
        session, pool, reason, run, detail, where=(body.file, body.line, body.home_sha)
    )
    if changed:
        background.add_task(keep_soon, settings, request.app.state.sessions, [name])
    return pause
