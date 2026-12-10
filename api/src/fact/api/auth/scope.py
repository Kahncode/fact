"""
A pool token reaches only its own pool's runs (`docs/spec/19-cloud.md`, Auth).

A pool is keyed `<project>/<pool>` and serves its project alone (`fact.core.pools`). A `runner` route about a run calls
`require_run_pool` once it has the run: a caller with pool tokens (`Caller.pools`, one per pool a runner serves) none of
whose pools is the one the run's project uses (its `runner_pool`, `fact.api.pools`) gets 403. A route about a project
calls `require_project_pool`: a pool token reaches its own pool's project. The runner's project list keeps only
`pool_projects`. The factory project is on every pool (its AI edit runs on its subject's pool, and every pool's runners
serve it), and a run working for another project (`Run.for_project_id`, an AI edit) is on that project's pool.
A run token (`Caller.run_id`) reaches only its own run: `require_run_pool` and `require_artifact_pool` refuse (403) any
other. Every other caller that passed the route's class (the factory's own `service` credential) reaches any run and project.
"""

from http import HTTPStatus

from fact.api.auth.authenticator import Caller
from fact.api.pools import read_member
from fact.api.projects import ref_of
from fact.core.factory_project import is_factory
from fact.core.models import Project, Run
from fact.core.pools import pool_owner
from fact.core.settings import ProjectRef
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

RUNS_PREFIX = "runs/"


def caller_pools(request: Request) -> frozenset[str] | None:
    """Return the pools a runner's pool tokens limit it to; None for any other credential."""
    caller: Caller | None = getattr(request.state, "caller", None)
    return caller.pools if caller is not None else None


def _owners(pools: frozenset[str]) -> set[str]:
    return {pool_owner(p) for p in pools}


def _named(pools: frozenset[str]) -> str:
    return ", ".join(sorted(pools))


def caller_run(request: Request) -> str | None:
    """Return the run a run token limits the caller to; None for any other credential."""
    caller: Caller | None = getattr(request.state, "caller", None)
    return caller.run_id if caller is not None else None


def _other_run(run_id: str) -> HTTPException:
    return HTTPException(HTTPStatus.FORBIDDEN, f"a token of run {run_id} reaches only that run")


def _refused(pools: frozenset[str]) -> HTTPException:
    return HTTPException(HTTPStatus.FORBIDDEN, f"tokens of pools {_named(pools)} reach only those pools' runs")


async def require_project_pool(request: Request, ref: ProjectRef | None) -> None:
    """Refuse (403) pool tokens on a project owning none of their pools, or on no project."""
    pools = caller_pools(request)
    if pools is None:
        return
    if ref is not None and is_factory(ref.name):
        return
    if ref is None or ref.name not in _owners(pools):
        raise HTTPException(HTTPStatus.FORBIDDEN, f"tokens of pools {_named(pools)} reach only those pools' projects")


async def pool_projects(request: Request, refs: list[ProjectRef]) -> list[ProjectRef]:
    """
    Return the projects a pool token's runner serves: those owning its pools, and the factory project (on every pool).

    The factory project is on every pool because its AI edit runs on its subject's. Any other caller gets every project.
    """
    pools = caller_pools(request)
    if pools is None:
        return refs
    owners = _owners(pools)
    return [ref for ref in refs if ref.name in owners or is_factory(ref.name)]


async def require_run_pool(request: Request, session: AsyncSession, run: Run) -> None:
    """Refuse (403) a pool token on a run of another pool, and a run token on another run."""
    if (own := caller_run(request)) is not None and own != run.id:
        raise _other_run(own)
    pools = caller_pools(request)
    if pools is None:
        return
    project = await session.get(Project, run.for_project_id or run.project_id)  # the pool of the project it works for
    if project is None or project.name not in _owners(pools):
        raise _refused(pools)
    member = await read_member(request.app.state.settings, ref_of(project))
    if member.pool not in pools:
        raise _refused(pools)


async def require_artifact_pool(request: Request, session: AsyncSession, key: str) -> None:
    """Refuse (403) a pool token on an artifact outside `runs/<run id>/` of its pool's runs, a run token outside its run's."""
    run_id = key.removeprefix(RUNS_PREFIX).partition("/")[0] if key.startswith(RUNS_PREFIX) else ""
    if (own := caller_run(request)) is not None and own != run_id:
        raise _other_run(own)
    pools = caller_pools(request)
    if pools is None:
        return
    run = await session.scalar(select(Run).where(Run.id == run_id)) if run_id else None
    if run is None:
        raise _refused(pools)
    await require_run_pool(request, session, run)
