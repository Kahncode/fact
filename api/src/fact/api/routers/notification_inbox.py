"""
The inbox: notifications listed, read one by one and marked read (`fact.api.routers.notifications` records them).

A person sees only the notifications of their own projects (`listed`), and a factory admin those about no project too
(the factory's problems); one outside that is not found. The service sees every one. One project's Inbox is also read
under the project (`GET /projects/{project}/notifications`, and one item of it): a project read, so a `viewer` and,
on a public project, an anonymous visitor read the same items a member sees (`docs/spec/access.md`, Public
projects). `GET /needs-you-counts` counts the tasks that need a person in each project,
which the switcher, the tabs and Home's cards show without loading the inbox. Marking an item read changes it for
everyone, so it is a write: a person who may not write its project gets 403.

A project's problem (`fact.api.project_problem_items.is_problem`) is stored as a notification but is in none of these,
resolved ones included: its project's banner shows it, and `GET /problems-to-fix` gives Home's row of each project with
one to fix.
"""

from enum import StrEnum
from typing import Annotated

from fact.api.analytics_tasks import Resolution, inbox_items_resolved
from fact.api.auth import USER
from fact.api.auth.access import Action, Principal, Viewer, acts_in, can, listed_ids, lists_unaddressed
from fact.api.auth.policy import listed, project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.notification_resolve import read_resolves
from fact.api.project_problem_items import is_problem
from fact.api.project_problem_rows import ProblemRow, to_fix
from fact.api.routers.notifications import NotificationOut, _out
from fact.core.enums import INFORMATIONAL_NOTIFICATION_TYPES, NotificationSeverity, NotificationType
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project, Run
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, String, cast, false, func, literal, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
LIST_DEFAULT = 100
LIST_MAX = 500


class ResolvedFilter(StrEnum):
    """Which notifications to list by resolution: the inbox (`false`, the default), the resolved ones, or all."""

    UNRESOLVED = "false"
    RESOLVED = "true"
    ALL = "all"


class NotificationFilter(BaseModel):
    """The inbox's scope: one view, filtered (`docs/spec/ui-inbox.md`, Inbox)."""

    project: str | None = None  # a project's name: only the notifications addressed to it
    resolved: ResolvedFilter = ResolvedFilter.UNRESOLVED
    unread: bool = False  # only those not read yet
    notification_type: NotificationType | None = None
    severity: NotificationSeverity | None = None


class ProjectNotificationFilter(BaseModel):
    """One project's Inbox, filtered as the inbox is, its project the path's."""

    resolved: ResolvedFilter = ResolvedFilter.UNRESOLVED
    unread: bool = False
    notification_type: NotificationType | None = None
    severity: NotificationSeverity | None = None


class NotificationList(BaseModel):
    """A page of the list, and how many match its filters over every page (the badge's number)."""

    items: list[NotificationOut]
    count: int


class NeedsYouCount(BaseModel):
    """How many tasks of a project need a person, one per task as the inbox groups its items."""

    project: str
    tasks: int


Filter = Annotated[NotificationFilter, Query()]


def _visible(viewer: Viewer) -> ColumnElement[bool] | None:
    """Return what the viewer may see of the notifications (`listed`), None for every one (the service)."""
    ids = listed_ids(viewer)
    if ids is None:
        return None
    unaddressed = Notification.project_id.is_(None) if lists_unaddressed(viewer) else false()
    return or_(Notification.project_id.in_(ids), unaddressed)


def _filtered[*Ts](query: Select[*Ts], scope: NotificationFilter, visible: ColumnElement[bool] | None) -> Select[*Ts]:
    query = query.where(not_(is_problem()))
    if visible is not None:
        query = query.where(visible)
    if scope.project is not None:
        project_ids = select(Project.id).where(Project.name == scope.project)
        query = query.where(Notification.project_id.in_(project_ids))
    if scope.resolved == ResolvedFilter.UNRESOLVED:
        query = query.where(Notification.resolved_at.is_(None))
    elif scope.resolved == ResolvedFilter.RESOLVED:
        query = query.where(Notification.resolved_at.is_not(None))
    if scope.unread:
        query = query.where(Notification.read_at.is_(None))
    if scope.notification_type is not None:
        query = query.where(Notification.notification_type == scope.notification_type)
    if scope.severity is not None:
        query = query.where(Notification.severity == scope.severity)
    return query


@router.get("/notifications", dependencies=[USER, listed()])
async def list_notifications(
    request: Request,
    session: Session,
    scope: Filter,
    *,
    limit: Annotated[int, Query(ge=0, le=LIST_MAX)] = LIST_DEFAULT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationList:
    """
    Newest first, a page of at most `limit` after skipping `offset`; by default the inbox: the unresolved ones.

    `resolved=true` lists the resolved ones, `resolved=all` every one (the history); `project`, `notification_type`, `severity`
    and `unread=true` narrow it. `count` is how many match the filters over every page; `limit=0` returns it alone
    (the badge).
    """
    return await _page(session, scope, _visible(request.state.viewer), limit, offset)


@router.get("/needs-you-counts", dependencies=[USER, listed()])
async def needs_you_counts(request: Request, session: Session) -> list[NeedsYouCount]:
    """
    How many tasks need the person in each project their pages list; a project where none does is left out.

    A task counts once however many unresolved notifications ask about it, an item about no task as one of its own (its
    run's items together), and what only informs not at all.
    """
    task = func.coalesce(Notification.task_key, Run.task_key)
    row = func.coalesce(
        "task:" + func.lower(task), literal("run:") + Notification.run_id, cast(Notification.id, String)
    )
    query = (
        select(Project.name, func.count(row.distinct()))
        .select_from(Notification)
        .join(Project, Project.id == Notification.project_id)
        .outerjoin(Run, Run.id == Notification.run_id)
        .where(Notification.notification_type.not_in(list(INFORMATIONAL_NOTIFICATION_TYPES)))
        .group_by(Project.name)
        .order_by(Project.name)
    )
    rows = await session.execute(_filtered(query, NotificationFilter(), _visible(request.state.viewer)))
    return [NeedsYouCount(project=name, tasks=tasks) for name, tasks in rows]


@router.get("/problems-to-fix", dependencies=[USER, listed()])
async def problems_to_fix(request: Request, session: Session) -> list[ProblemRow]:
    """
    Home's row of each project with a problem a person must fix: the most severe, and how many more the project has.

    Only of the projects the person may write (`acts_in`), as their devices are told; the service gets every one.
    Never for a pause, whoever or whatever set it. The most severe first, then by project name; a project with none is
    left out.
    """
    query = select(Project.id, Project.name)
    viewer: Viewer = request.state.viewer
    if viewer.principal is not Principal.SERVICE:
        query = query.where(Project.id.in_(acts_in(viewer)))
    names = dict((await session.execute(query)).all())
    return [each.row() for each in await to_fix(session, names)]


async def _page(
    session: AsyncSession, scope: NotificationFilter, visible: ColumnElement[bool] | None, limit: int, offset: int
) -> NotificationList:
    count = await session.scalar(_filtered(select(func.count()).select_from(Notification), scope, visible)) or 0
    if limit == 0:
        return NotificationList(items=[], count=count)
    order = (Notification.created_at.desc(), Notification.id.desc())
    query = _filtered(select(Notification), scope, visible).order_by(*order).offset(offset).limit(limit)
    return NotificationList(items=await _out(session, *(await session.scalars(query)).all()), count=count)


@router.get("/projects/{project}/notifications", dependencies=[USER, project("read", by_project(), anonymous=True)])
async def list_project_notifications(  # noqa: PLR0913 - the route's parameters
    project: str,
    request: Request,
    session: Session,
    scope: Annotated[ProjectNotificationFilter, Query()],
    *,
    limit: Annotated[int, Query(ge=0, le=LIST_MAX)] = LIST_DEFAULT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationList:
    """
    One project's Inbox, as `GET /notifications?project=` lists it to a member: what a project read shows.

    A `viewer` and, on a public project, an anonymous visitor read the same items; answering one stays a member's.
    """
    del project  # the policy resolved it
    found: Project = request.state.project
    return await _page(
        session, NotificationFilter(**scope.model_dump()), Notification.project_id == found.id, limit, offset
    )


async def _notification_or_404(
    session: AsyncSession, notification_id: int, visible: ColumnElement[bool] | None
) -> Notification:
    """Return the notification, 404 when it is unknown, a project's problem or not `visible` to the viewer."""
    query = select(Notification).where(Notification.id == notification_id, not_(is_problem()))
    if visible is not None:
        query = query.where(visible)
    notification = await session.scalar(query)
    if notification is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown notification: {notification_id}")
    return notification


@router.get("/notifications/{notification_id}", dependencies=[USER, listed()])
async def get_notification(notification_id: int, request: Request, session: Session) -> NotificationOut:
    """One notification, whatever its filter: what a link to an inbox item (`?item=<id>`) opens."""
    visible = _visible(request.state.viewer)
    return (await _out(session, await _notification_or_404(session, notification_id, visible)))[0]


@router.get(
    "/projects/{project}/notifications/{notification_id}",
    dependencies=[USER, project("read", by_project(), anonymous=True)],
)
async def get_project_notification(
    project: str, notification_id: int, request: Request, session: Session
) -> NotificationOut:
    """One item of the project's Inbox, whatever its filter; another project's is not found."""
    del project  # the policy resolved it
    found: Project = request.state.project
    visible = Notification.project_id == found.id
    return (await _out(session, await _notification_or_404(session, notification_id, visible)))[0]


async def _may_write(session: AsyncSession, viewer: Viewer, notification: Notification) -> None:
    """Refuse (403) a person who sees the notification but may not write its project: a `viewer`."""
    if notification.project_id is None:
        return  # about no project: only a factory admin or the service sees it
    found = await session.get(Project, notification.project_id)
    if found is not None and not can(viewer, found, Action.WRITE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Your role on {found.name} does not allow this")


@router.post("/notifications/{notification_id}/read", dependencies=[USER, listed()])
async def mark_read(notification_id: int, request: Request, session: Session) -> NotificationOut:
    """
    Mark a notification read; reading it again keeps the first time. Reading one that only informs resolves it.

    Read is the item's, not the person's, so it is a write: a `viewer` of its project gets 403.
    """
    viewer = request.state.viewer
    notification = await _notification_or_404(session, notification_id, _visible(viewer))
    await _may_write(session, viewer, notification)
    if notification.read_at is None:
        notification.read_at = utcnow()
        if read_resolves(notification) and notification.resolved_at is None:
            notification.resolved_at = notification.read_at
            item = (notification.project_id, notification.notification_type, notification.created_at)
            inbox_items_resolved(session, [item], Resolution.READ, viewer.user_id)
        await session.commit()
    return (await _out(session, notification))[0]
