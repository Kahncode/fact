"""
The kill switch (`docs/spec/operations.md`, Kill switch): halt the factory, release it, and stop every open run.

Policy `factory_admin()` (a factory admin, or the service token, so each works with one `curl` while the UI is down,
`docs/guides/deploy.md`); each write is audited.

- `GET /api/v1/admin/halt`: the halt (`fact.api.factory_halt`), null while the factory is not halted.
- `PUT /api/v1/admin/halt` (`{reason}`): halt the factory: `start_next` starts no task and grants no slot, and every
  start is refused (409). A halt already set stays as it is, its time, author and reason kept.
- `DELETE /api/v1/admin/halt` (`{reason}`): release it, then fill every pool (`start_all`, after the response).
- `POST /api/v1/admin/runs/stop` (`{reason}`): stop every open run gracefully, as Stop does one (a cancel with the
  reason, which the run's handoff note carries); answer the runs it stopped and those Temporal refused. Nothing else
  changes, so a person usually halts first.
"""

from typing import Annotated

from fact.api import audit, factory_halt
from fact.api.auth import USER
from fact.api.auth.authenticator import Caller
from fact.api.auth.classes import AuthClass
from fact.api.auth.policy import factory_admin
from fact.api.authors import LOCAL_AUTHOR, author_of
from fact.api.deps import get_session
from fact.api.factory_halt import HALT_REASON_MAX_CHARS, HaltOut
from fact.api.human_touches import touch
from fact.api.routers.human import run_handle
from fact.api.scheduler import start_all
from fact.core.enums import OPEN_RUN_STATUSES
from fact.core.logging import get_logger
from fact.core.models import Run
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1/admin", dependencies=[USER, factory_admin()])

Session = Annotated[AsyncSession, Depends(get_session)]
SERVICE_AUTHOR = "service token"
SUBJECT = "factory"


class KillSwitchIn(BaseModel):
    reason: str = Field(min_length=1, max_length=HALT_REASON_MAX_CHARS)


class StopFailed(BaseModel):
    run_id: str
    error: str  # why Temporal did not take the stop


class RunsStopped(BaseModel):
    stopped: list[str] = Field(
        default_factory=list
    )  # the runs asked to stop: each ends `stopped` once its note is written
    failed: list[StopFailed] = Field(default_factory=list)


def _reason(body: KillSwitchIn) -> str:
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The reason is blank")
    return reason


async def _setter(request: Request, session: AsyncSession) -> str:
    """Who halts: the person's GitHub login (`signed in locally` for a local sign-in), or the service token."""
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or caller.auth_class is not AuthClass.USER:
        return SERVICE_AUTHOR
    who = await author_of(request, session)
    return "signed in locally" if who == LOCAL_AUTHOR else who


@router.get("/halt")
async def read_halt(session: Session) -> HaltOut | None:
    """Return the factory's halt: since when, who set it and why; null while it is not halted."""
    return await factory_halt.read(session)


@router.put("/halt")
async def halt(body: KillSwitchIn, request: Request, session: Session) -> HaltOut:
    """Halt the factory: nothing new starts and no slot is granted until it is released."""
    reason = _reason(body)
    found, new = await factory_halt.halt(session, await _setter(request, session), reason)
    if new:
        await audit.record(session, request, "factory.halt", SUBJECT, detail={"reason": reason})
        log.warning("factory_halted", set_by=found.set_by, reason=reason)
    await session.commit()
    return found


@router.delete("/halt", status_code=status.HTTP_204_NO_CONTENT)
async def release_halt(body: KillSwitchIn, request: Request, session: Session, background: BackgroundTasks) -> Response:
    """Release the halt, then fill every pool; nothing when the factory is not halted."""
    reason = _reason(body)
    released = await factory_halt.release(session)
    if released is not None:
        detail = {"reason": reason, "halted_at": released.halted_at.isoformat(), "halt_reason": released.reason}
        await audit.record(session, request, "factory.release", SUBJECT, detail=detail)
        await session.commit()
        log.warning("factory_released", reason=reason)
        background.add_task(start_all, request.app.state)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/runs/stop", status_code=status.HTTP_202_ACCEPTED)
async def stop_all(body: KillSwitchIn, request: Request, session: Session) -> RunsStopped:
    """
    Stop every open run gracefully, as Stop does one, with the reason; answer the runs asked and those refused.

    Accepted, not done: each run's own worker handles its cancellation (checkpoint, handoff note, teardown) and its task
    is held as a stopped run's. One that does not end can then be terminated with Stop's "Terminate at once".
    """
    reason = _reason(body)
    run_ids = list(
        await session.scalars(select(Run.id).where(Run.status.in_(OPEN_RUN_STATUSES)).order_by(Run.created_at))
    )
    await audit.record(session, request, "runs.stop_all", SUBJECT, detail={"reason": reason, "runs": run_ids})
    await session.commit()
    result = RunsStopped()
    for run_id in run_ids:
        try:
            run, handle = await run_handle(request, session, run_id)
            await handle.cancel(reason=reason)
        except (RPCError, HTTPException) as exc:
            error = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
            log.warning("run_stop_failed", run_id=run_id, error=error)
            result.failed.append(StopFailed(run_id=run_id, error=error))
            continue
        log.info("run_stopped", run_id=run_id, reason=reason)
        await touch(session, run)
        result.stopped.append(run_id)
    return result
