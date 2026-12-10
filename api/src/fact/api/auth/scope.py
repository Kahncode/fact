"""
A pool token reaches only its own pool's runs (`docs/spec/19-cloud.md`, Auth).

A `runner` route about a run calls `require_run_pool` once it has the run: a caller with a pool token
(`Caller.pool`) whose pool is not the one the run's project names in `runner_pool` (`fact.api.pools`) gets 403.
A route about a project calls `require_project_pool`, and the runner's project list keeps only `pool_projects`.
The factory project is on every pool (its AI edit runs on its subject's pool, and every pool's runners serve it), and a
run working for another project (`Run.for_project_id`, an AI edit) is on that project's pool.
A run token (`Caller.run_id`) reaches only its own run: `require_run_pool` and `require_artifact_pool` refuse (403) any
other, `require_run_project` any other project than its run's, and `require_run_task` any task outside its run's
project (an issue of another repository than the project's task repository, an internal task of another project); a
pool token never writes a task (`require_run_task`). Every other caller that passed the route's class (the factory's own `service` credential) reaches any run and project.
"""

import asyncio
from http import HTTPStatus

from fact.api.auth.authenticator import Caller
from fact.api.pools import project_config, read_member
from fact.api.project_home import HomeError
from fact.api.projects import ref_of
from fact.core.factory_project import is_factory
from fact.core.models import Project, Run
from fact.core.settings import ProjectRef
from fact.core.tasks import parse_key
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


async def _run_project(session: AsyncSession, run_id: str) -> Project:
    run = await session.get(Run, run_id)
    project = await session.get(Project, run.project_id) if run is not None else None
    if project is None:
        raise _other_run(run_id)
    return project


async def require_run_project(request: Request, session: AsyncSession, name: str) -> None:
    """Refuse (403) a run token on a project other than its run's, and a pool token on one of another pool."""
    if (own := caller_run(request)) is not None and (await _run_project(session, own)).name.lower() != name.lower():
        raise _other_run(own)
    if caller_pool(request) is not None:
        project = await session.scalar(select(Project).where(Project.name == name))
        await require_project_pool(request, ref_of(project) if project is not None else None)


async def require_run_task(request: Request, session: AsyncSession, key: str) -> None:
    """
    Refuse (403) a run token on a task outside its run's project, and a pool token on any task.

    An internal task's key names its project; an issue must be in the repository the project's tasks come from.
    """
    if (pool := caller_pool(request)) is not None:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a token of pool {pool} writes no task")
    if (own := caller_run(request)) is None:
        return
    project = await _run_project(session, own)
    try:
        parsed = parse_key(key)
    except ValueError:
        return  # the route answers 422 for it
    if parsed.project is not None:
        if parsed.project.lower() != project.name.lower():
            raise _other_run(own)
        return
    try:
        config = await project_config(request.app.state.settings, ref_of(project))
    except HomeError as exc:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, f"cannot read the project's settings: {exc}") from exc
    source = config.task_source
    if source is None or (parsed.repo or "").lower() != source.repo.lower():
        raise _other_run(own)


def require_run_notification(request: Request, run_id: str | None) -> None:
    """
    Refuse (403) a run token's notification about another run or none, and a pool token's (its route is another).

    `run_id`: the run the notification is about, or the run of the one recorded under the same key.
    """
    if (pool := caller_pool(request)) is not None:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a token of pool {pool} notifies through /runner/notifications")
    if (own := caller_run(request)) is not None and run_id != own:
        raise _other_run(own)


def refuse_pool_token(request: Request) -> None:
    """Refuse (403) a pool token before the body is read: a route dependency, on a route only a run token reaches."""
    if (pool := caller_pool(request)) is not None:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a token of pool {pool} cannot call this route")
