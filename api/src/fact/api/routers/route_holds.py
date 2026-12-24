"""
`POST /api/v1/runner/projects/{project}/route-holds/release`: a new config version of the project is current.

It releases the routing holds another version answered (`fact.api.routing_holds`).

A project's runner, which hosts its versions (`fact.worker.process`), calls it with the build id of the version it made
current, with its pool tokens, for a project of its pools only. A version made current again
(a restart) releases nothing it held itself. After the response, the key it makes current is recorded for the project's
benchmarks, which fill its new points when it changed (`fact.api.benchmark_triggers.version_current`).
"""

from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.benchmark_triggers import version_current
from fact.api.deps import get_session
from fact.api.projects import registered_ref
from fact.api.quiet import served_again
from fact.api.routers.runner_projects import own_project
from fact.api.routing_holds import release_routing_holds
from fact.api.scheduler import start_ready
from fact.api.waiting_starts import waiting_runs
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


class RouteHoldsRelease(BaseModel):
    build_id: str = Field(min_length=1, max_length=200)  # the version now current
    # the fact version of the worker that made it current (`fact.core.version.VERSION`); None: the API's own
    fact_version: str | None = Field(default=None, max_length=32)


class RouteHoldsReleased(BaseModel):
    released: list[str]  # the keys of the tasks released


@router.post("/runner/projects/{project}/route-holds/release", dependencies=[RUNNER, runner(pool=True)])
async def runner_release_route_holds(
    project: str, body: RouteHoldsRelease, request: Request, session: Session, background: BackgroundTasks
) -> RouteHoldsReleased:
    """
    Release the project's routing holds another version than `build_id` answered; 403 for a project of no pool of its.

    The tasks released are offered to the scheduler at once, after the response, as are the starts that waited for a
    runner to serve the project (`fact.api.waiting_starts`), and every ready task of one its runners had left out while
    it was quiet (`fact.api.quiet`).
    """
    await own_project(request, session, project)
    ref = await registered_ref(session, project)
    if ref is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    released = await release_routing_holds(request.app.state.settings, session, ref, body.build_id)
    woke = await served_again(session, ref.name)
    if released or woke or await waiting_runs(session, ref.name):
        background.add_task(start_ready, request.app.state, ref.name)
    background.add_task(version_current, request.app.state, ref.name, body.build_id, body.fact_version)
    return RouteHoldsReleased(released=released)
