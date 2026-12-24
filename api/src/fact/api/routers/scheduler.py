"""
The scheduler: `start_next` by hand, what it would do, and (dev only) its on/off switch.

- `POST /scheduler/run-next`: one `start_next` per project now, ignoring only the switch; what each started or why not.
- `GET /scheduler`: whether this API has the switch (dev) and whether it is on.
- `GET /scheduler/preview`: the first candidates in start order, why each waits and how many more there are, from the task mirror (no GitHub), with
  each runner pool's cap, active runs and connected runners.
- `GET /scheduler/active`: runs queued, running or waiting, for the worker's keep-awake.
- `POST /scheduler/on|off` (`dev_router`, mounted only in dev): flip the switch, kept in the database
  (`fact.api.scheduler_switch`, on when never set); `on` then fills every pool (`start_all`, after the response).
"""

from typing import Annotated

from fact.api import audit
from fact.api.auth import SERVICE, USER
from fact.api.auth.policy import factory_admin, service
from fact.api.deps import get_session
from fact.api.projects import registered
from fact.api.run_counts import active_by_project
from fact.api.scheduler import NextStart, start_all, start_next
from fact.api.scheduler_preview import SchedulerPreview, preview
from fact.api.scheduler_switch import is_on, set_on
from fact.core.settings import Settings
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
dev_router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


class SchedulerState(BaseModel):
    switch: bool  # dev: `fact scheduler on|off` switches `start_next`; elsewhere it is always on
    on: bool | None = None  # dev only: the switch; None where there is none


class ActiveRuns(BaseModel):
    active: int


async def _state(request: Request, session: AsyncSession) -> SchedulerState:
    settings: Settings = request.app.state.settings
    dev = settings.is_dev_environment()
    return SchedulerState(switch=dev, on=await is_on(session) if dev else None)


@router.post("/scheduler/run-next", dependencies=[USER, factory_admin()])
async def scheduler_run_next(request: Request, session: Session) -> list[NextStart]:
    """Call `start_next` once for every project, whether the scheduler is on or off; say what each started or why not."""
    await audit.record(session, request, "scheduler.run_next", "scheduler")
    await session.commit()
    state = request.app.state
    return [await start_next(state, ref.name, ignore_switch=True) for ref in await registered(session)]


@router.get("/scheduler/preview", dependencies=[USER, factory_admin()])
async def scheduler_preview(request: Request, session: Session) -> SchedulerPreview:
    """List each project's first ready tasks in start order, why each waits if it does, and how many more there are."""
    return await preview(request.app.state.settings, session)


@router.get("/scheduler/active", dependencies=[SERVICE, service()])
async def active_runs(session: Session) -> ActiveRuns:
    return ActiveRuns(active=sum((await active_by_project(session)).values()))


@router.get("/scheduler", dependencies=[USER, factory_admin()])
async def scheduler_state(request: Request, session: Session) -> SchedulerState:
    return await _state(request, session)


@dev_router.post("/scheduler/on", dependencies=[USER, factory_admin()])
async def scheduler_on(request: Request, session: Session, background: BackgroundTasks) -> SchedulerState:
    await audit.record(session, request, "scheduler.on", "scheduler")
    await set_on(session, on=True)
    background.add_task(start_all, request.app.state)
    return await _state(request, session)


@dev_router.post("/scheduler/off", dependencies=[USER, factory_admin()])
async def scheduler_off(request: Request, session: Session) -> SchedulerState:
    await audit.record(session, request, "scheduler.off", "scheduler")
    await set_on(session, on=False)
    return await _state(request, session)
