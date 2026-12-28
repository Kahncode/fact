"""
What a runner reads and reports about its pool's projects (its refusals: `fact.api.routers.runner_refusals`), as `runner` routes only its pool tokens pass.

The factory's own credential serves no pool: these routes refuse it (403).

`GET /api/v1/runner/projects` lists the projects it loads (`fact.worker.registry`): with a pool token, those on its
pools (`fact.api.auth.scope.pool_projects`), each with its `status`: an `onboarding` one is listed so
`fact runner join` takes its pool's token, and the runner loads it once it is active.
`PUT /api/v1/runner/projects/{project}/repositories` records the repositories a new config version of a project of its
pools lists, and the repository base it names, before the runner serves it
(`fact.api.version_repositories`).
`PUT /api/v1/runner/projects/{project}/version-needs` records the harnesses the workflows of a version it loaded need,
its project's own or fact's built-in ones (`fact.api.version_needs`).
`GET /api/v1/runner/active-runs` counts the runs queued, running or waiting of its pool's projects, for its keep-awake
(`fact.worker.keep_awake`). No route gives a runner a pool's settings: it serves exactly the pools its own settings
name, each as they say (`fact.core.runner_settings`).
"""

from typing import Annotated, Literal

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import pool_projects, require_project_pool
from fact.api.config_pushes import pushes_of
from fact.api.deps import get_session
from fact.api.lookups import project_or_404
from fact.api.projects import registered, registered_ref
from fact.api.quiet import leave_out
from fact.api.run_counts import active_by_project
from fact.api.schemas import ConfigPushes
from fact.api.version_needs import ReportedNeeds, record_needs
from fact.api.version_repositories import VersionRepositories, record_version
from fact.core.enums import ProjectStatus
from fact.core.models import Project
from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])

Session = Annotated[AsyncSession, Depends(get_session)]


class RunnerProject(BaseModel):
    name: str
    home_repo: str
    path: str | None  # the project's checkout on the API's machine, if it has one
    status: Literal["onboarding", "active"] = "active"  # `onboarding`: the runner loads none of it yet
    # the pushes GitHub's webhook recorded for its config, None while webhooks are off (`fact.api.config_pushes`)
    config_pushes: ConfigPushes | None = None


class ActiveRuns(BaseModel):
    active: int


@router.get("/runner/projects")
async def runner_projects(request: Request, session: Session, *, include_quiet: bool = False) -> list[RunnerProject]:
    """
    List the projects the runner loads, by name: those of its pools (onboarding included), with their pushes.

    A quiet project whose last run ended a while ago (`fact.api.quiet.leave_out`) is left out, so its runners stop
    serving it, unless `include_quiet`: a machine joining its pool checks its token there.
    """
    refs = await pool_projects(request, await registered(session, onboarding=True))
    left_out = frozenset[str]() if include_quiet else await leave_out(session, [r.name for r in refs])
    refs = [r for r in refs if r.name not in left_out]
    rows = {p.name: p for p in await session.scalars(select(Project).where(Project.name.in_([r.name for r in refs])))}
    settings = request.app.state.settings
    return [
        RunnerProject(
            name=r.name,
            home_repo=r.home,
            path=r.path.as_posix() if r.path else None,
            status=ProjectStatus(rows[r.name].status).value,
            config_pushes=pushes_of(settings, rows[r.name]),
        )
        for r in refs
        if r.name in rows
    ]


@router.get("/runner/active-runs")
async def runner_active_runs(request: Request, session: Session) -> ActiveRuns:
    """Count the runs queued, running or waiting of the runner's pools' projects."""
    names = {r.name for r in await pool_projects(request, await registered(session))}
    active = await active_by_project(session)
    return ActiveRuns(active=sum(n for project, n in active.items() if project in names))


async def own_project(request: Request, session: AsyncSession, project: str) -> None:
    """Refuse (403) pool tokens on a project owning none of their pools."""
    await require_project_pool(request, await registered_ref(session, project))


@router.put("/runner/projects/{project}/repositories")
async def runner_version_repositories(
    project: str, body: VersionRepositories, request: Request, session: Session
) -> VersionRepositories:
    """Record the repositories of a new version of a project of its pools; one it adds waits to be confirmed."""
    await own_project(request, session, project)
    await record_version(session, await project_or_404(session, project), body)
    await session.commit()
    return body


@router.put("/runner/projects/{project}/version-needs", status_code=status.HTTP_204_NO_CONTENT)
async def runner_version_needs(project: str, body: ReportedNeeds, request: Request, session: Session) -> Response:
    """Record what the workflows of a version of a project of its pools need of a pool."""
    await own_project(request, session, project)
    await record_needs(session, await project_or_404(session, project), body)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
