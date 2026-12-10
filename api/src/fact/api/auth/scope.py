"""
A pool token reaches only its own pool's runs (`docs/spec/19-cloud.md`, Auth).

A `runner` route about a run calls `require_run_pool` once it has the run: a caller with a pool token
(`Caller.pool`) whose pool is not the one the run's project names in `runner_pool` (`fact.api.pools`) gets 403.
A route about a project calls `require_project_pool`, and the runner's project list keeps only `pool_projects`.
The factory project is on every pool (its AI edit runs on its subject's pool, and every pool's runners serve it), and a
run working for another project (`Run.for_project_id`, an AI edit) is on that project's pool.
A run token (`Caller.run_id`) reaches only its own run: `require_run_pool` and `require_artifact_pool` refuse (403) any
other. Every other caller that passed the route's class (the factory's own `service` credential) reaches any run and project.
"""

import asyncio
from http import HTTPStatus

from fact.api.auth.authenticator import Caller
from fact.api.pools import read_member
from fact.api.projects import ref_of
from fact.core.factory_project import is_factory
from fact.core.models import Project, Run
from fact.core.settings import ProjectRef
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

RUNS_PREFIX = "runs/"


def caller_pool(request: Request) -> str | None:
    """Return the pool a pool token limits the caller to; None for any other credential."""
    caller: Caller | None = getattr(request.state, "caller", None)
    return caller.pool if caller is not None else None


def caller_run(request: Request) -> str | None:
    """Return the run a run token limits the caller to; None for any other credential."""
    caller: Caller | None = getattr(request.state, "caller", None)
    return caller.run_id if caller is not None else None


def _other_run(run_id: str) -> HTTPException:
    return HTTPException(HTTPStatus.FORBIDDEN, f"a token of run {run_id} reaches only that run")


def _refused(pool: str) -> HTTPException:
    return HTTPException(HTTPStatus.FORBIDDEN, f"a token of pool {pool} reaches only that pool's runs")


async def require_project_pool(request: Request, ref: ProjectRef | None) -> None:
    """Refuse (403) a pool token on a project of another pool, or on no project."""
    pool = caller_pool(request)
    if pool is None:
        return
    if ref is not None and is_factory(ref.name):
        return
    if ref is None or (await read_member(request.app.state.settings, ref)).pool != pool:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a token of pool {pool} reaches only that pool's projects")


async def pool_projects(request: Request, refs: list[ProjectRef]) -> list[ProjectRef]:
    """
    Return the projects a pool token's runner serves: those naming its pool, and the factory project (on every pool).

    The factory project is on every pool because its AI edit runs on its subject's. Any other caller gets every project.

    A project whose `.fact/project.yaml` the API never could read is on no pool, and none of its tasks starts.
    """
    pool = caller_pool(request)
    if pool is None:
        return refs
    settings = request.app.state.settings
    found = await asyncio.gather(*(read_member(settings, ref) for ref in refs))
    return [ref for ref, member in zip(refs, found, strict=True) if member.pool == pool or is_factory(ref.name)]


async def require_run_pool(request: Request, session: AsyncSession, run: Run) -> None:
    """Refuse (403) a pool token on a run of another pool, and a run token on another run."""
    if (own := caller_run(request)) is not None and own != run.id:
        raise _other_run(own)
    pool = caller_pool(request)
    if pool is None:
        return
    project = await session.get(Project, run.for_project_id or run.project_id)  # the pool of the project it works for
    if project is None:
        raise _refused(pool)
    member = await read_member(request.app.state.settings, ref_of(project))
    if member.pool != pool:
        raise _refused(pool)


async def require_artifact_pool(request: Request, session: AsyncSession, key: str) -> None:
    """Refuse (403) a pool token on an artifact outside `runs/<run id>/` of its pool's runs, a run token outside its run's."""
    run_id = key.removeprefix(RUNS_PREFIX).partition("/")[0] if key.startswith(RUNS_PREFIX) else ""
    if (own := caller_run(request)) is not None and own != run_id:
        raise _other_run(own)
    pool = caller_pool(request)
    if pool is None:
        return
    run = await session.scalar(select(Run).where(Run.id == run_id)) if run_id else None
    if run is None:
        raise _refused(pool)
    await require_run_pool(request, session, run)
