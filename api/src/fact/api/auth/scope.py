"""
A pool token reaches only its own pool's runs (`docs/spec/access.md`, Auth).

A pool is keyed `<project>/<pool>` and serves its project alone (`fact.core.pools`). A `runner` route about a run calls
`require_run_pool` once it has the run: a caller with pool tokens (`Caller.pools`, one per pool a runner serves) none of
whose pools is the one the run's project uses (its `runner_pool`, `fact.api.pools`) gets 403. A route about a project
calls `require_project_pool`: a pool token reaches its own pool's project. The runner's project list keeps only
`pool_projects`, which, as every route about the pools a runner serves (`caller_pools`), only pool tokens reach: the
factory's own credential serves no pool. The factory project is on every pool (its AI edit runs on its subject's pool, and every pool's runners
serve it), and a run working for another project (`Run.for_project_id`, an AI edit) is on that project's pool, or on
the factory's when it started there (`Run.factory_pool`).
A run token (`Caller.run_id`) reaches only its own run: `require_run_pool` and `require_artifact_pool` refuse (403) any
other, `require_run_project` any other project than its run's, `require_project_run` (a run's scores) any run of
another project, and `require_run_task` any task outside its run's
project (an issue of another repository than the project's task repository, an internal task of another project); a
pool token never writes a task (`require_run_task`). Every other caller that passed the route's class (the factory's own `service` credential) reaches any run and project.
"""

from http import HTTPStatus

from fact.api.auth.authenticator import Caller
from fact.api.pools import project_config, read_member
from fact.api.project_home import HomeError
from fact.api.projects import ref_of
from fact.core.factory_project import is_factory
from fact.core.models import Project, Run
from fact.core.pools import pool_owner
from fact.core.settings_sections import ProjectRef
from fact.core.tasks import parse_key
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

RUNS_PREFIX = "runs/"


def pool_limit(request: Request) -> frozenset[str] | None:
    """Return the pools a runner's pool tokens limit it to; None for any other credential, which they do not limit."""
    caller: Caller | None = getattr(request.state, "caller", None)
    return caller.pools if caller is not None else None


def caller_pools(request: Request) -> frozenset[str]:
    """
    Return the pools of a runner's pool tokens: the only pools it serves; 403 for any other credential.

    The factory's own credential (the local token, the service token) is never a runner credential and serves no pool
    (`docs/spec/runner-pools.md`, A runner decides how it runs a pool).
    """
    pools = pool_limit(request)
    if pools is None:
        raise HTTPException(HTTPStatus.FORBIDDEN, "only a runner's pool tokens serve a pool")
    return pools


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
    pools = pool_limit(request)
    if pools is None:
        return
    if ref is not None and is_factory(ref.name):
        return
    if ref is None or ref.name not in _owners(pools):
        raise HTTPException(HTTPStatus.FORBIDDEN, f"tokens of pools {_named(pools)} reach only those pools' projects")


async def pool_projects(request: Request, refs: list[ProjectRef]) -> list[ProjectRef]:
    """
    Return the projects a pool token's runner serves: those owning its pools, and the factory project (on every pool).

    The factory project is on every pool because its AI edit runs on its subject's. Any other caller is refused (403).
    """
    owners = _owners(caller_pools(request))
    return [ref for ref in refs if ref.name in owners or is_factory(ref.name)]


async def require_run_pool(request: Request, session: AsyncSession, run: Run) -> None:
    """Refuse (403) a pool token on a run of another pool, and a run token on another run."""
    if (own := caller_run(request)) is not None and own != run.id:
        raise _other_run(own)
    # the pool of the project it works for, unless it started on the factory's
    owner = run.project_id if run.factory_pool else run.for_project_id or run.project_id
    await require_member_pool(request, await session.get(Project, owner))


async def require_member_pool(request: Request, project: Project | None) -> None:
    """Refuse (403) a pool token unless the project's pool is one of its pools (its runs run there)."""
    pools = pool_limit(request)
    if pools is None:
        return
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
    pools = pool_limit(request)
    if pools is None:
        return
    run = await session.scalar(select(Run).where(Run.id == run_id)) if run_id else None
    if run is None:
        raise _refused(pools)
    await require_run_pool(request, session, run)


async def _run_project(session: AsyncSession, run_id: str) -> Project:
    run = await session.get(Run, run_id)
    project = await session.get(Project, run.project_id) if run is not None else None
    if project is None:
        raise _other_run(run_id)
    return project


async def require_project_run(request: Request, session: AsyncSession, run: Run) -> None:
    """Refuse (403) a run token on a run of another project than its own run's: a scoring run scores its project's."""
    if (own := caller_run(request)) is not None and (await _run_project(session, own)).id != run.project_id:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a token of run {own} reaches only its project's runs")


async def require_run_project(request: Request, session: AsyncSession, name: str) -> None:
    """Refuse (403) a run token on a project other than its run's, and a pool token on one of another pool."""
    if (own := caller_run(request)) is not None and (await _run_project(session, own)).name.lower() != name.lower():
        raise _other_run(own)
    if (pools := pool_limit(request)) is not None:
        project = await session.scalar(select(Project).where(Project.name == name))
        ref = ref_of(project) if project is not None else None
        await require_project_pool(request, ref)
        # a project's token of a pool it does not run on is refused too, as `require_run_pool` does
        if ref is not None and not is_factory(ref.name):
            member = await read_member(request.app.state.settings, ref)
            if member.pool not in pools:
                raise HTTPException(
                    HTTPStatus.FORBIDDEN, f"tokens of pools {_named(pools)} reach only those pools' projects"
                )


async def require_run_task(request: Request, session: AsyncSession, key: str) -> None:
    """
    Refuse (403) a run token on a task outside its run's project, or of a dry run, and a pool token on any task.

    An internal task's key names its project; an issue must be in the repository the project's tasks come from.
    """
    if (pools := pool_limit(request)) is not None:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"tokens of pools {_named(pools)} write no task")
    if (own := caller_run(request)) is None:
        return
    if (run := await session.get(Run, own)) is not None and run.dry:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"run {own} is a dry run: it writes no task")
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
    if (pools := pool_limit(request)) is not None:
        raise HTTPException(
            HTTPStatus.FORBIDDEN, f"tokens of pools {_named(pools)} notify through /runner/notifications"
        )
    if (own := caller_run(request)) is not None and run_id != own:
        raise _other_run(own)


def refuse_pool_token(request: Request) -> None:
    """Refuse (403) a pool token before the body is read: a route dependency, on a route only a run token reaches."""
    if (pools := pool_limit(request)) is not None:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"tokens of pools {_named(pools)} cannot call this route")
