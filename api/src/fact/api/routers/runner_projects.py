"""
What a runner reads and reports about its pool's projects, as `runner` routes its pool token passes.

`GET /api/v1/runner/projects` lists the projects it loads (`fact.worker.registry`): with a pool token, those on its
pool (`fact.api.auth.scope.pool_projects`). `POST /api/v1/runner/notifications` records the `error` notification of a
project version it refused (a sandbox that does not build, which only a runner sees; `fact.worker.refusals`), keyed
`version_refused:<project>:...`, only for a project of its pool (403); a key it sent before changes nothing.
`GET /api/v1/runner/active-runs` counts the runs queued, running or waiting of its pool's projects, for its keep-awake
(`fact.worker.keep_awake`).
"""

from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.scope import pool_projects, require_project_pool
from fact.api.deps import get_session
from fact.api.projects import registered, registered_ref
from fact.api.routers.notifications import NotificationCreate, create_notification
from fact.api.routers.scheduler import ActiveRuns
from fact.api.run_counts import active_by_project
from fact.core.enums import NotificationKind
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER])

Session = Annotated[AsyncSession, Depends(get_session)]
REFUSAL_PREFIX = "version_refused:"


class RunnerProject(BaseModel):
    name: str
    home_repo: str
    path: str | None  # the project's checkout on the API's machine, if it has one


class RunnerRefusal(BaseModel):
    project: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=300)
    body: str = ""
    dedupe_key: str = Field(min_length=1, max_length=300)


@router.get("/runner/projects")
async def runner_projects(request: Request, session: Session) -> list[RunnerProject]:
    """List the projects the runner loads, by name: its pool's with a pool token, else every one."""
    refs = await pool_projects(request, await registered(session))
    return [RunnerProject(name=r.name, home_repo=r.home, path=r.path.as_posix() if r.path else None) for r in refs]


@router.get("/runner/active-runs")
async def runner_active_runs(request: Request, session: Session) -> ActiveRuns:
    """Count the runs queued, running or waiting of the runner's pool's projects (every project's for the factory)."""
    names = {r.name for r in await pool_projects(request, await registered(session))}
    active = await active_by_project(session)
    return ActiveRuns(active=sum(n for project, n in active.items() if project in names))


@router.post("/runner/notifications", status_code=status.HTTP_204_NO_CONTENT)
async def runner_notification(body: RunnerRefusal, request: Request, session: Session) -> Response:
    """Record the `error` notification of a project version the runner refused; once per `dedupe_key`."""
    if not body.dedupe_key.startswith(f"{REFUSAL_PREFIX}{body.project}:"):
        raise HTTPException(HTTPStatus.BAD_REQUEST, f"a runner's key starts with {REFUSAL_PREFIX}{body.project}:")
    await require_project_pool(request, await registered_ref(session, body.project))
    notification = NotificationCreate(kind=NotificationKind.ERROR, **body.model_dump())
    await create_notification(notification, Response(), session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
