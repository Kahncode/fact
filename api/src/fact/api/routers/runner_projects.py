"""
What a runner reads and reports about its pool's projects, as `runner` routes its pool token passes.

`GET /api/v1/runner/projects` lists the projects it loads (`fact.worker.registry`): with a pool token, those on its
pool (`fact.api.auth.scope.pool_projects`). `POST /api/v1/runner/notifications` records the `error` notification of a
project version it refused (a sandbox that does not build, which only a runner sees; `fact.worker.refusals`), keyed
`version_refused:<project>:...`, only for a project of its pool (403); a key it sent before changes nothing. With no
project it records a factory-addressed `machine` refusal of its own machine, keyed
`machine_refused:runner:<its machine id>:<cause>` (any other key or machine id is 403), and
`POST /api/v1/runner/notifications/resolve` resolves one once the same cause passes on it.
`GET /api/v1/runner/pools` lists the pools it may serve, keyed `<project>/<pool>`, with what each is (its type, cap and
sandbox limits, `fact.core.pools`): with pool tokens, those of its tokens; else every pool of the factory and its
projects. `GET /api/v1/runner/active-runs` counts the runs queued, running or waiting of its pool's projects, for its keep-awake
(`fact.worker.keep_awake`).
"""

from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_pools, pool_projects, require_project_pool
from fact.api.deps import get_session
from fact.api.notification_resolve import resolve
from fact.api.pools import all_pools
from fact.api.projects import registered, registered_ref
from fact.api.routers.notifications import NotificationCreate, create_notification
from fact.api.routers.scheduler import ActiveRuns
from fact.api.run_counts import active_by_project
from fact.core.enums import NotificationType
from fact.core.models import Notification
from fact.core.pools import RunnerPoolSettings, pool_owner, unkeyed
from fact.core.refusals import MACHINE_REFUSED, Refusal, RefusalClass, runner_machine_prefix
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner()])

Session = Annotated[AsyncSession, Depends(get_session)]
REFUSAL_PREFIX = "version_refused:"


class RunnerProject(BaseModel):
    name: str
    home_repo: str
    path: str | None  # the project's checkout on the API's machine, if it has one


class RunnerServedPool(BaseModel):
    """A pool a runner may serve: its key, its owner and its settings as its owner declares them."""

    key: str  # `<project>/<pool>`
    project: str
    settings: RunnerPoolSettings  # its `name` the pool's own, in its project


class RunnerRefusal(BaseModel):
    project: str | None = Field(default=None, min_length=1)  # None: a `machine` refusal of the runner's own machine
    title: str = Field(min_length=1, max_length=300)
    body: str = ""
    dedupe_key: str = Field(min_length=1, max_length=300)
    refusal: Refusal | None = None


class RunnerResolve(BaseModel):
    dedupe_key: str = Field(min_length=1, max_length=300)


def _own_machine_key(request: Request, key: str, refusal: Refusal | None = None) -> None:
    """Refuse (403) a key that is not a `machine` refusal of the caller's own machine (any machine's, for the factory)."""
    caller: Caller | None = getattr(request.state, "caller", None)
    machine_id = caller.machine_id if caller is not None else None
    prefix = runner_machine_prefix(machine_id) if machine_id else f"{MACHINE_REFUSED}runner:"
    if not key.startswith(prefix) or len(key.split(":")) != 4:  # noqa: PLR2004 - machine_refused:runner:<id>:<cause>
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a runner refuses with no project only as {prefix}<cause>")
    if refusal is not None and (
        refusal.refusal_class != RefusalClass.MACHINE or refusal.machine_id != key.split(":")[2]
    ):
        raise HTTPException(HTTPStatus.FORBIDDEN, "a runner refuses with no project only its own machine")


@router.get("/runner/projects")
async def runner_projects(request: Request, session: Session) -> list[RunnerProject]:
    """List the projects the runner loads, by name: its pool's with a pool token, else every one."""
    refs = await pool_projects(request, await registered(session))
    return [RunnerProject(name=r.name, home_repo=r.home, path=r.path.as_posix() if r.path else None) for r in refs]


@router.get("/runner/pools")
async def runner_pools(request: Request, session: Session) -> list[RunnerServedPool]:
    """List the pools the runner may serve: its pool tokens' (unknown ones left out), else every pool."""
    allowed = caller_pools(request)
    found = await all_pools(request.app.state.settings, session)
    return [
        RunnerServedPool(key=p.name, project=pool_owner(p.name), settings=unkeyed(p))
        for p in found
        if allowed is None or p.name in allowed
    ]


@router.get("/runner/active-runs")
async def runner_active_runs(request: Request, session: Session) -> ActiveRuns:
    """Count the runs queued, running or waiting of the runner's pool's projects (every project's for the factory)."""
    names = {r.name for r in await pool_projects(request, await registered(session))}
    active = await active_by_project(session)
    return ActiveRuns(active=sum(n for project, n in active.items() if project in names))


@router.post("/runner/notifications", status_code=status.HTTP_204_NO_CONTENT)
async def runner_notification(body: RunnerRefusal, request: Request, session: Session) -> Response:
    """Record the `error` notification of a project version, or its own machine, the runner refused; once per key."""
    if body.project is None:
        _own_machine_key(request, body.dedupe_key, body.refusal)
    else:
        if not body.dedupe_key.startswith(f"{REFUSAL_PREFIX}{body.project}:"):
            raise HTTPException(HTTPStatus.BAD_REQUEST, f"a runner's key starts with {REFUSAL_PREFIX}{body.project}:")
        await require_project_pool(request, await registered_ref(session, body.project))
    notification = NotificationCreate(
        notification_type=NotificationType.ERROR, **body.model_dump(exclude={"refusal"}), refusal=body.refusal
    )
    await create_notification(notification, Response(), session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/runner/notifications/resolve", status_code=status.HTTP_204_NO_CONTENT)
async def runner_resolve(body: RunnerResolve, request: Request, session: Session) -> Response:
    """Resolve a `machine` refusal of the runner's own machine: the same cause passes on it now."""
    _own_machine_key(request, body.dedupe_key)
    await resolve(session, Notification.dedupe_key == body.dedupe_key)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
