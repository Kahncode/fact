"""
`POST /api/v1/projects/{project}/route-holds/release`: a new config version of the project is current.

It releases the routing holds another version answered (`fact.api.routing_holds`).

Whoever makes a version current calls it with that version's build id: a project's runner (they host its versions,
`fact.worker.process`) through `POST /api/v1/runner/projects/{project}/route-holds/release` with its pool tokens, for a
project of its pools only, and the control worker (`service`) for the factory project's. A version made current again
(a restart) releases nothing it held itself. After the response, the key it makes current is recorded for the project's
benchmarks, which fill its new points when it changed (`fact.api.benchmark_triggers.version_current`).
"""

from typing import Annotated

from fact.api.auth import RUNNER, SERVICE
from fact.api.auth.policy import runner, service
from fact.api.benchmark_triggers import version_current
from fact.api.deps import get_session
from fact.api.projects import registered_ref
from fact.api.routers.runner_projects import own_project
from fact.api.routing_holds import release_routing_holds
from fact.api.scheduler import start_project_pool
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


@router.post("/projects/{project}/route-holds/release", dependencies=[SERVICE, service()])
async def release_route_holds(
    project: str, body: RouteHoldsRelease, request: Request, session: Session, background: BackgroundTasks
) -> RouteHoldsReleased:
    """
    Release the project's routing holds another version than `build_id` answered; 404 for an unknown project.

    The tasks released are offered to the scheduler at once, after the response.
    """
    return await _release(project, body, request, session, background)


@router.post("/runner/projects/{project}/route-holds/release", dependencies=[RUNNER, runner(pool=True)])
async def runner_release_route_holds(
    project: str, body: RouteHoldsRelease, request: Request, session: Session, background: BackgroundTasks
) -> RouteHoldsReleased:
    """Release them for a runner that made a version of a project of its pools current; 403 for any other project."""
    await own_project(request, session, project)
    return await _release(project, body, request, session, background)


async def _release(
    project: str, body: RouteHoldsRelease, request: Request, session: AsyncSession, background: BackgroundTasks
) -> RouteHoldsReleased:
    ref = await registered_ref(session, project)
    if ref is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    released = await release_routing_holds(request.app.state.settings, session, ref, body.build_id)
    if released:
        background.add_task(start_project_pool, request.app.state, ref.name)
    background.add_task(version_current, request.app.state, ref.name, body.build_id, body.fact_version)
    return RouteHoldsReleased(released=released)
