"""
A project's task lists over HTTP: a page of its tasks, the Queue view's groups and the labels its tasks carry.

All read from the task mirror, never the tracker, and filtered, ordered, counted and paged in SQL (`fact.api.task_list`),
so each costs the same however many tasks the project has. `GET /projects/{project}/task-queue` counts the groups of the
Queue view, whose tasks the list gives a page at a time (`queue_group`).
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.projects import registered_ref
from fact.api.task_filter import TaskFilter
from fact.api.task_list import project_labels, queue_summary, task_page
from fact.api.task_schemas import QueueSummary, TaskPage
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


async def _known(session: AsyncSession, project: str) -> None:
    if await registered_ref(session, project) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")


@router.get("/projects/{project}/tasks", dependencies=[project("read", by_project(), anonymous=True)])
async def list_tasks(
    project: str, request: Request, session: Session, filters: Annotated[TaskFilter, Query()]
) -> TaskPage:
    """List a page of the project's tasks from the task mirror, each with its place in the queue and its latest run."""
    await _known(session, project)
    return await task_page(request.app.state, session, project, filters)


@router.get("/projects/{project}/task-queue", dependencies=[project("read", by_project(), anonymous=True)])
async def task_queue(project: str, request: Request, session: Session) -> QueueSummary:
    """Count the tasks of each group of the project's queue, and say what holds the whole project."""
    await _known(session, project)
    return await queue_summary(request.app.state, session, project)


@router.get("/projects/{project}/task-labels", dependencies=[project("read", by_project(), anonymous=True)])
async def task_labels(project: str, session: Session) -> list[str]:
    """List every label the project's tasks carry, open and closed ones, sorted."""
    await _known(session, project)
    return await project_labels(session, project)
