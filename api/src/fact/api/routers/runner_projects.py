"""
What a runner reads and reports about its pool's projects, as `runner` routes only its pool tokens pass.

The factory's own credential serves no pool: these routes refuse it (403).

`GET /api/v1/runner/projects` lists the projects it loads (`fact.worker.registry`): with a pool token, those on its
pool (`fact.api.auth.scope.pool_projects`) and the factory's. `POST /api/v1/runner/notifications` records the `error` notification of a
project version it refused (a sandbox that does not build, which only a runner sees; `fact.worker.refusals`), keyed
`version_refused:<project>:...`, only for a project of its pool (403); a key it sent before changes nothing. With no
project it records a factory-addressed `machine` refusal of its own machine, keyed
`machine_refused:runner:<its machine id>:<cause>` (any other key or machine id is 403); a runner of a project's pool
(its pool tokens') has it addressed to that project instead, a `runner_problem` in its Inbox keyed
`machine_refused:<project>:<machine id>:<cause>` (to the project of the pool the refusal names when it names one of
the runner's, else to each project of its pools; the factory's own pools keep the factory's), and
`POST /api/v1/runner/notifications/resolve` resolves one once the same cause passes on it, the projects' too.
`PUT /api/v1/runner/projects/{project}/repositories` records the repositories a new config version of a project of its
pools lists, and the repository base it names, before the runner serves it (as the service's `PUT /projects/{project}/repositories`; never the factory
project's for a pool token), and `POST /api/v1/runner/refusals/resolve` resolves the `version_refused:<project>:`
refusals of a project of its pools, by key or every one of the project, once a version of it loads (the runner serves
its projects' versions, `fact.worker.process`). A `factory` refusal of a project of its pools (a `fact` range, a shared
home: the factory's to fix) is recorded through `POST /api/v1/runner/notifications` with no project, keyed
`factory_refused:<cause>:<subject>` and naming the project in `refusal.project`, as the control worker sent it when it
loaded projects; the same resolve route resolves it, by key or with the project's others.
`GET /api/v1/runner/projects/{project}/secrets` names the secrets a project of its pools needs on its runner.
`GET /api/v1/runner/active-runs` counts the runs queued, running or waiting of its pool's projects, for its keep-awake
(`fact.worker.keep_awake`). No route gives a runner a pool's settings: it serves exactly the pools its own settings
name, each as they say (`fact.core.runner_settings`).
"""

from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_pools, pool_projects, require_project_pool
from fact.api.config_pushes import pushes_of
from fact.api.deps import get_session
from fact.api.harness_secrets import CLAUDE_CODE_TOKEN
from fact.api.notification_resolve import key_prefix, resolve
from fact.api.projects import registered, registered_ref
from fact.api.routers.notifications import NotificationCreate, RefusalResolve, record_notification
from fact.api.routers.project_repositories import VersionRepositories, record_version
from fact.api.routers.project_settings import get_project_workflows
from fact.api.routers.projects import find_project
from fact.api.routers.scheduler import ActiveRuns
from fact.api.run_counts import active_by_project
from fact.api.schemas import ConfigPushes
from fact.core.enums import NotificationType
from fact.core.factory_project import FACTORY_PROJECT, is_factory
from fact.core.models import Notification, Project
from fact.core.pools import pool_owner
from fact.core.refusals import (
    FACTORY_REFUSED,
    MACHINE_REFUSED,
    VERSION_REFUSED,
    Refusal,
    RefusalClass,
    runner_machine_prefix,
)
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])

Session = Annotated[AsyncSession, Depends(get_session)]
REFUSAL_PREFIX = "version_refused:"


class RunnerProject(BaseModel):
    name: str
    home_repo: str
    path: str | None  # the project's checkout on the API's machine, if it has one
    # the pushes GitHub's webhook recorded for its config, None while webhooks are off (`fact.api.config_pushes`)
    config_pushes: ConfigPushes | None = None


class RunnerSecrets(BaseModel):
    secrets: list[str]  # names only, never a value


class RunnerRefusal(BaseModel):
    # None: a `machine` refusal of the runner's own machine, or a `factory` one naming its project in `refusal.project`
    project: str | None = Field(default=None, min_length=1)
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
    """List the projects the runner loads, by name: those of its pools, and the factory's, with their config pushes."""
    refs = await pool_projects(request, await registered(session))
    rows = {p.name: p for p in await session.scalars(select(Project).where(Project.name.in_([r.name for r in refs])))}
    settings = request.app.state.settings
    return [
        RunnerProject(
            name=r.name,
            home_repo=r.home,
            path=r.path.as_posix() if r.path else None,
            config_pushes=pushes_of(settings, rows[r.name]) if r.name in rows else None,
        )
        for r in refs
    ]


@router.get("/runner/active-runs")
async def runner_active_runs(request: Request, session: Session) -> ActiveRuns:
    """Count the runs queued, running or waiting of the runner's pools' projects."""
    names = {r.name for r in await pool_projects(request, await registered(session))}
    active = await active_by_project(session)
    return ActiveRuns(active=sum(n for project, n in active.items() if project in names))


def _addressed_projects(request: Request, refusal: Refusal | None) -> tuple[list[str], bool]:
    """
    Return the projects a runner's own `machine` refusal is addressed to, and whether the factory's too.

    The project of the pool it names when that is one of the runner's pools, else every project of its pools; the
    factory's own pools keep it the factory's.
    """
    pools = caller_pools(request)
    named = refusal.pool if refusal is not None else None
    owners = {pool_owner(named)} if named in pools and named else {pool_owner(p) for p in pools}
    projects = sorted(o for o in owners if o and o != FACTORY_PROJECT)
    return projects, not projects or FACTORY_PROJECT in owners


def project_machine_key(project: str, factory_key: str) -> str:
    """`machine_refused:runner:<id>:<cause>` as a project's: `machine_refused:<project>:<id>:<cause>`."""
    _, _, machine_id, cause = factory_key.split(":")
    return f"{MACHINE_REFUSED}{project}:{machine_id}:{cause}"


async def _record_machine(body: RunnerRefusal, request: Request, session: AsyncSession) -> None:
    projects, factory = _addressed_projects(request, body.refusal)
    for name in projects:
        notification = NotificationCreate(
            notification_type=NotificationType.RUNNER_PROBLEM,
            **body.model_dump(exclude={"refusal", "project", "dedupe_key"}),
            project=name,
            dedupe_key=project_machine_key(name, body.dedupe_key),
            refusal=body.refusal,
        )
        await record_notification(notification, Response(), session)
    if factory:
        notification = NotificationCreate(
            notification_type=NotificationType.ERROR, **body.model_dump(exclude={"refusal"}), refusal=body.refusal
        )
        await record_notification(notification, Response(), session)


async def _record_factory(body: RunnerRefusal, request: Request, session: AsyncSession) -> None:
    """
    Record a `factory` refusal of a project of its pools (a `fact` range, a shared home): the factory's to fix.

    Addressed to the factory with no project, as the control worker sent it when it loaded projects, naming the project
    in `refusal.project` (`fact.api.project_problems`' `factory_held`); refused (403) for a project not of its pools.
    """
    refusal = body.refusal
    if refusal is None or refusal.refusal_class != RefusalClass.FACTORY or not refusal.project:
        raise HTTPException(HTTPStatus.FORBIDDEN, "a runner's factory refusal names a project of its pools")
    await own_project(request, session, refusal.project)
    notification = NotificationCreate(
        notification_type=NotificationType.ERROR, **body.model_dump(exclude={"refusal"}), refusal=refusal
    )
    await record_notification(notification, Response(), session)


@router.post("/runner/notifications", status_code=status.HTTP_204_NO_CONTENT)
async def runner_notification(body: RunnerRefusal, request: Request, session: Session) -> Response:
    """Record the `error` notification of a project version, or its own machine, the runner refused; once per key."""
    if body.project is None and body.dedupe_key.startswith(FACTORY_REFUSED):
        await _record_factory(body, request, session)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if body.project is None:
        _own_machine_key(request, body.dedupe_key, body.refusal)
        await _record_machine(body, request, session)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not body.dedupe_key.startswith(f"{REFUSAL_PREFIX}{body.project}:"):
        raise HTTPException(HTTPStatus.BAD_REQUEST, f"a runner's key starts with {REFUSAL_PREFIX}{body.project}:")
    await require_project_pool(request, await registered_ref(session, body.project))
    notification = NotificationCreate(
        notification_type=NotificationType.ERROR, **body.model_dump(exclude={"refusal"}), refusal=body.refusal
    )
    await record_notification(notification, Response(), session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _like_escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.post("/runner/notifications/resolve", status_code=status.HTTP_204_NO_CONTENT)
async def runner_resolve(body: RunnerResolve, request: Request, session: Session) -> Response:
    """Resolve a `machine` refusal of the runner's own machine, the factory's and its projects': the cause passes now."""
    _own_machine_key(request, body.dedupe_key)
    _, _, machine_id, cause = body.dedupe_key.split(":")
    machine, why = (_like_escaped(part) for part in (machine_id, cause))
    pattern = f"{_like_escaped(MACHINE_REFUSED)}%:{machine}:{why}"  # any project's
    of_projects = and_(
        Notification.notification_type == NotificationType.RUNNER_PROBLEM,
        Notification.dedupe_key.like(pattern, escape="\\"),
    )
    await resolve(session, or_(Notification.dedupe_key == body.dedupe_key, of_projects))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def own_project(request: Request, session: AsyncSession, project: str) -> None:
    """Refuse (403) pool tokens on a project owning none of their pools, the factory project included."""
    if is_factory(project) and caller_pools(request) is not None:
        raise HTTPException(HTTPStatus.FORBIDDEN, "a pool token never acts for the factory project's versions")
    await require_project_pool(request, await registered_ref(session, project))


@router.get("/runner/projects/{project}/secrets")
async def runner_secrets(project: str, request: Request, session: Session) -> RunnerSecrets:
    """
    Name the secrets a project of its pools needs on its runner, for `fact runner join` to ask for; never a value.

    Read from the project's workflow code (`fact.api.harness_secrets`). A project with none of its own yet (being
    onboarded, or taking fact's stock workflows) needs the stock ones'. One the code builds is missed here, and named
    in the runner's heartbeat once it loads the project.
    """
    if project not in {pool_owner(p) for p in caller_pools(request)}:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"this pool token is not one of project {project}")
    found = await get_project_workflows(project, request, session)
    return RunnerSecrets(secrets=found.secrets or [CLAUDE_CODE_TOKEN])


@router.put("/runner/projects/{project}/repositories")
async def runner_version_repositories(
    project: str, body: VersionRepositories, request: Request, session: Session
) -> VersionRepositories:
    """Record the repositories of a new version of a project of its pools; one it adds waits to be confirmed."""
    await own_project(request, session, project)
    await record_version(session, await find_project(session, project), body)
    await session.commit()
    return body


async def _open_factory_refusals(session: AsyncSession, *where: ColumnElement[bool]) -> list[Notification]:
    query = select(Notification).where(
        Notification.resolved_at.is_(None),
        Notification.notification_type == NotificationType.ERROR,
        Notification.project_id.is_(None),
        key_prefix(FACTORY_REFUSED),
        *where,
    )
    return list(await session.scalars(query))


def _naming(notification: Notification) -> str | None:
    return (notification.refusal or {}).get("project")


@router.post("/runner/refusals/resolve", status_code=status.HTTP_204_NO_CONTENT)
async def runner_resolve_refusals(body: RefusalResolve, request: Request, session: Session) -> Response:
    """
    Resolve refusals of a project of its pools: the one keyed so, or every one of the project.

    Every one of the project: its version refusals and the `factory` ones naming it, as a version of it loads now. One
    keyed `factory_refused:` is resolved only while each open notification of that key names a project of its pools.
    """
    key = body.dedupe_key or ""
    if body.project is not None:
        project = body.project
        await own_project(request, session, project)
        naming = [n.id for n in await _open_factory_refusals(session) if _naming(n) == project]
        match = or_(key_prefix(f"{VERSION_REFUSED}{project}:"), Notification.id.in_(naming))
    elif key.startswith(FACTORY_REFUSED):
        found = await _open_factory_refusals(session, Notification.dedupe_key == key)
        for notification in found:
            await own_project(request, session, _naming(notification) or FACTORY_PROJECT)
        match = Notification.id.in_([n.id for n in found])
    elif key.startswith(VERSION_REFUSED):
        await own_project(request, session, key.removeprefix(VERSION_REFUSED).partition(":")[0])
        match = Notification.dedupe_key == key
    else:
        raise HTTPException(
            HTTPStatus.BAD_REQUEST, f"a runner resolves here only {VERSION_REFUSED} and {FACTORY_REFUSED} refusals"
        )
    await resolve(session, Notification.notification_type == NotificationType.ERROR, match)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
