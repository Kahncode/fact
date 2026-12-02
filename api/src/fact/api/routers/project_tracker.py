"""
A project's task tracker, for the Tasks page (`11-ui-and-notifications.md`, Tasks).

Where its tasks are, and the tracker's own search for what the page searches in fact's copy (`fact.api.tracker_links`).

`GET /projects/{project}/tracker` takes the page's text and filters and answers the tracker's list of the project's
tasks and the same search in the tracker; all None for a project that names no task source.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.project_home import HomeError, project_settings
from fact.api.projects import registered_ref
from fact.api.tracker_links import TrackerQuery, search_url, tasks_url
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class TrackerLinks(BaseModel):
    task_source_type: str | None  # the project's task source: `github`; None when it names none
    tasks_url: str | None  # the tracker's list of the project's tasks
    search_url: str | None  # the tracker's search for the page's text and filters


@router.get("/projects/{project}/tracker", dependencies=[project("read", by_project())])
async def project_tracker(
    project: str, request: Request, session: Session, query: Annotated[TrackerQuery, Query()]
) -> TrackerLinks:
    """Link the project's task tracker: its list of tasks and its own search for the Tasks page's text and filters."""
    ref = await registered_ref(session, project)
    if ref is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    try:
        source = (await project_settings(request.app.state.settings, ref)).task_source
    except HomeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return TrackerLinks(
        task_source_type=source.type if source else None,
        tasks_url=tasks_url(source),
        search_url=search_url(source, query),
    )
