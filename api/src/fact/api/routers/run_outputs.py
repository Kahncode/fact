"""What a run produced: one output per run and key, recorded (and recorded again as it changes) by its steps."""

from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.lookups import run_or_404
from fact.api.run_outputs import outside_repositories, save_output
from fact.api.run_schemas import OutputIn, OutputOut
from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Key = Annotated[str, Path(max_length=100)]


@router.put("/runs/{run_id}/outputs/{key}", dependencies=[RUNNER, runner(run=True)])
async def record_output(run_id: str, key: Key, body: OutputIn, request: Request, session: Session) -> OutputOut:
    """
    Create the run's output `key`, or replace what it says: a step records it again as it changes (idempotent).

    A change set recorded `merged` or `closed` resolves the run's `prs_ready`. One naming a repository that is none of
    the project's is refused (403): a run gets no token to open a PR there.
    """
    run = await run_or_404(session, run_id)
    await require_run_pool(request, session, run)
    if outside := await outside_repositories(session, run, body):
        detail = f"not a repository of the run's project: {', '.join(outside)}"
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail)
    return OutputOut.model_validate(await save_output(session, run_id, key, body))
