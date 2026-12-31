"""
The Inbox's rows over HTTP: a page of one row per task, for a project and across the viewer's projects.

Who sees what is the notifications' (`fact.api.routers.notification_inbox`): across projects those of the person's own,
and the factory's own for a factory admin; one project's is a project read, a public one's visitor included.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import listed, project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.inbox_rows import InboxPage, InboxQuery, inbox_page
from fact.api.routers.notification_inbox import visible_to
from fact.core.models import Notification, Project
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/inbox", dependencies=[listed()])
async def list_inbox(request: Request, session: Session, query: Annotated[InboxQuery, Query()]) -> InboxPage:
    """List a page of the inbox across projects, one row per task, with how many open rows each filter has."""
    return await inbox_page(session, visible_to(request.state.viewer), query)


@router.get("/projects/{project}/inbox", dependencies=[project("read", by_project(), anonymous=True)])
async def list_project_inbox(
    project: str, request: Request, session: Session, query: Annotated[InboxQuery, Query()]
) -> InboxPage:
    """List a page of one project's inbox, one row per task, with how many open rows each filter has."""
    del project  # the policy resolved it
    found: Project = request.state.project
    return await inbox_page(session, Notification.project_id == found.id, query)
