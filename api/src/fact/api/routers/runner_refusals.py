"""
The refusals a runner sends of what it cannot load, and their resolution, as `runner` routes only its pool tokens pass.

`POST /api/v1/runner/notifications` records the `error` notification of a project version it refused (a sandbox that does
not build, which only a runner sees; `fact.worker.refusals`), keyed `version_refused:<project>:...`, only for a project
of its pool (403); a key it sent before changes nothing. With no project it records:

- a `machine` refusal of its own machine, keyed `machine_refused:runner:<its machine id>:<cause>` (any other key or
  machine id is 403): addressed to the projects of its pools, a `runner_problem` of each one keyed
  `machine_refused:<project>:<machine id>:<cause>` (of the project of the pool the refusal names alone when it names one
  of the runner's);
- a `factory` refusal of a project of its pools (a `fact` range, a shared home: the factory's to fix), keyed
  `factory_refused:<cause>:<subject>` and naming the project in `refusal.project`.

`POST /api/v1/runner/notifications/resolve` resolves a `machine` one once the same cause passes on it, the projects' too.
`POST /api/v1/runner/refusals/resolve` resolves the `version_refused:<project>:` refusals of a project of its pools, by
key or every one of the project with the `factory` ones naming it, once a version of it loads.

Each keeps its projects' stored problems after the response (`fact.api.project_problem_inbox.keep_soon`), so a refusal
has the severity their banners show.
"""

from collections.abc import Collection
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_pools, require_project_pool
from fact.api.deps import get_session
from fact.api.notification_resolve import key_prefix, resolve
from fact.api.project_problem_inbox import keep_soon
from fact.api.projects import registered_ref
from fact.api.routers.notifications import NotificationCreate, record_notification
from fact.api.routers.runner_projects import own_project
from fact.core.enums import NotificationType
from fact.core.models import Notification
from fact.core.pools import pool_owner
from fact.core.refusals import (
    FACTORY_REFUSED,
    MACHINE_REFUSED,
    VERSION_REFUSED,
    Refusal,
    RefusalClass,
    runner_machine_prefix,
)
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])

Session = Annotated[AsyncSession, Depends(get_session)]
REFUSAL_PREFIX = "version_refused:"


class RunnerRefusal(BaseModel):
    # None: a `machine` refusal of the runner's own machine, or a `factory` one naming its project in `refusal.project`
    project: str | None = Field(default=None, min_length=1)
    title: str = Field(min_length=1, max_length=300)
    body: str = ""
    dedupe_key: str = Field(min_length=1, max_length=300)
    refusal: Refusal | None = None


class RefusalResolve(BaseModel):
    """The refusals to resolve: the one keyed `dedupe_key`, or every one of `project` (`version_refused:<project>:`)."""

    dedupe_key: str | None = Field(default=None, min_length=1, max_length=300)
    project: str | None = Field(default=None, min_length=1, pattern=r"^[^:]+$")

    @model_validator(mode="after")
    def _one(self) -> RefusalResolve:
        if (self.dedupe_key is None) == (self.project is None):
            msg = "give exactly one of dedupe_key and project"
            raise ValueError(msg)
        return self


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


def _addressed_projects(request: Request, refusal: Refusal | None) -> list[str]:
    """
    Return the projects a runner's own `machine` refusal is addressed to.

    The project of the pool it names when that is one of the runner's pools, else every project of its pools.
    """
    pools = caller_pools(request)
    named = refusal.pool if refusal is not None else None
    owners = {pool_owner(named)} if named in pools and named else {pool_owner(p) for p in pools}
    return sorted(o for o in owners if o)


def project_machine_key(project: str, factory_key: str) -> str:
    """`machine_refused:runner:<id>:<cause>` as a project's: `machine_refused:<project>:<id>:<cause>`."""
    _, _, machine_id, cause = factory_key.split(":")
    return f"{MACHINE_REFUSED}{project}:{machine_id}:{cause}"


async def _record_machine(body: RunnerRefusal, request: Request, session: AsyncSession) -> list[str]:
    names = _addressed_projects(request, body.refusal)
    for name in names:
        notification = NotificationCreate(
            notification_type=NotificationType.RUNNER_PROBLEM,
            **body.model_dump(exclude={"refusal", "project", "dedupe_key"}),
            project=name,
            dedupe_key=project_machine_key(name, body.dedupe_key),
            refusal=body.refusal,
        )
        await record_notification(notification, Response(), session)
    return names


async def _record_factory(body: RunnerRefusal, request: Request, session: AsyncSession) -> list[str]:
    """
    Record a `factory` refusal of a project of its pools (a `fact` range, a shared home): the factory's to fix.

    Addressed to the factory with no project, naming the project in `refusal.project` (`fact.api.project_problems`' `factory_held`); refused (403) for a project not of its pools.
    """
    refusal = body.refusal
    if refusal is None or refusal.refusal_class != RefusalClass.FACTORY or not refusal.project:
        raise HTTPException(HTTPStatus.FORBIDDEN, "a runner's factory refusal names a project of its pools")
    await own_project(request, session, refusal.project)
    notification = NotificationCreate(
        notification_type=NotificationType.ERROR, **body.model_dump(exclude={"refusal"}), refusal=refusal
    )
    await record_notification(notification, Response(), session)
    return [refusal.project]


@router.post("/runner/notifications", status_code=status.HTTP_204_NO_CONTENT)
async def runner_notification(
    body: RunnerRefusal, request: Request, session: Session, background: BackgroundTasks
) -> None:
    """
    Record the `error` notification of a project version, or its own machine, the runner refused; once per key.

    After the response its projects' stored problems are kept: the refusal gets the severity their banners show.
    """
    background.add_task(_keep, request, await _record(body, request, session))


async def _keep(request: Request, projects: Collection[str]) -> None:
    await keep_soon(request.app.state.settings, request.app.state.sessions, projects)


async def _record(body: RunnerRefusal, request: Request, session: AsyncSession) -> list[str]:
    """Record the refusal; return the projects it is about."""
    if body.project is None and body.dedupe_key.startswith(FACTORY_REFUSED):
        return await _record_factory(body, request, session)
    if body.project is None:
        _own_machine_key(request, body.dedupe_key, body.refusal)
        return await _record_machine(body, request, session)
    if not body.dedupe_key.startswith(f"{REFUSAL_PREFIX}{body.project}:"):
        raise HTTPException(HTTPStatus.BAD_REQUEST, f"a runner's key starts with {REFUSAL_PREFIX}{body.project}:")
    await require_project_pool(request, await registered_ref(session, body.project))
    notification = NotificationCreate(
        notification_type=NotificationType.ERROR, **body.model_dump(exclude={"refusal"}), refusal=body.refusal
    )
    await record_notification(notification, Response(), session)
    return [body.project]


def _like_escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.post("/runner/notifications/resolve", status_code=status.HTTP_204_NO_CONTENT)
async def runner_resolve(
    body: RunnerResolve, request: Request, session: Session, background: BackgroundTasks
) -> Response:
    """Resolve a `machine` refusal of the runner's own machine, its projects': the cause passes now."""
    _own_machine_key(request, body.dedupe_key)
    _, _, machine_id, cause = body.dedupe_key.split(":")
    machine, why = (_like_escaped(part) for part in (machine_id, cause))
    pattern = f"{_like_escaped(MACHINE_REFUSED)}%:{machine}:{why}"  # any project's
    of_projects = and_(
        Notification.notification_type == NotificationType.RUNNER_PROBLEM,
        Notification.dedupe_key.like(pattern, escape="\\"),
    )
    await resolve(session, of_projects)
    await session.commit()
    background.add_task(_keep, request, _addressed_projects(request, None))  # what is left may weigh less now
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
async def runner_resolve_refusals(
    body: RefusalResolve, request: Request, session: Session, background: BackgroundTasks
) -> Response:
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
        about = [project]
        match = or_(key_prefix(f"{VERSION_REFUSED}{project}:"), Notification.id.in_(naming))
    elif key.startswith(FACTORY_REFUSED):
        found = await _open_factory_refusals(session, Notification.dedupe_key == key)
        for notification in found:
            await own_project(request, session, _naming(notification) or "")
        about = [name for n in found if (name := _naming(n))]
        match = Notification.id.in_([n.id for n in found])
    elif key.startswith(VERSION_REFUSED):
        about = [key.removeprefix(VERSION_REFUSED).partition(":")[0]]
        await own_project(request, session, about[0])
        match = Notification.dedupe_key == key
    else:
        raise HTTPException(
            HTTPStatus.BAD_REQUEST, f"a runner resolves here only {VERSION_REFUSED} and {FACTORY_REFUSED} refusals"
        )
    await resolve(session, Notification.notification_type == NotificationType.ERROR, match)
    await session.commit()
    background.add_task(_keep, request, about)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
