"""Insights over HTTP: every project's numbers together, a project's, and one workflow's (`fact.api.insights`)."""

from datetime import datetime
from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import factory_admin, project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.insight_schemas import Insights, ProjectInsights, WorkflowInsights
from fact.api.insight_workflow import UnknownVersionError, workflow_insights
from fact.api.insights import Window, insights, project_insights
from fact.core import clock
from fact.core.models import Project
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
From = Annotated[datetime | None, Query(alias="from", description="Runs created at or after; default `to` - 30 days")]
To = Annotated[datetime | None, Query(alias="to", description="Runs created before; default now")]
Version = Annotated[
    int | None, Query(ge=1, description="Count only this workflow version's runs in the headline numbers and stages")
]


async def _project_id(session: AsyncSession, project: str) -> int:
    found = await session.scalar(select(Project.id).where(Project.name == project))
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    return found


def _window(start: datetime | None, end: datetime | None) -> Window:
    try:
        return Window.of(start, end, clock.now())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get("/insights", dependencies=[factory_admin()])
async def get_insights(session: Session, start: From = None, end: To = None) -> Insights:
    """Count every project's runs created in [`from`, `to`) together, as a project's insights count its own (Home)."""
    return await insights(session, None, _window(start, end))


@router.get("/projects/{project}/insights", dependencies=[project("read", by_project(), anonymous=True)])
async def get_project_insights(project: str, session: Session, start: From = None, end: To = None) -> ProjectInsights:
    """
    Count the project's runs created in [`from`, `to`): per day by outcome, tasks done, cost, human share and per stage.

    At most 366 days; `days` lists every UTC day of the window, empty ones included.
    """
    window = _window(start, end)
    return await project_insights(session, project, await _project_id(session, project), window)


@router.get(
    "/projects/{project}/workflows/{workflow_type}/insights",
    dependencies=[project("read", by_project(), anonymous=True)],
)
async def get_workflow_insights(  # noqa: PLR0913, PLR0917 - path, window and version
    project: str, workflow_type: str, session: Session, start: From = None, end: To = None, version: Version = None
) -> WorkflowInsights:
    """
    One workflow type's numbers over the window's runs: headline, time per day, stages, versions and manifest.

    With `version`, the headline numbers, the stages and the manifest are that version's (404 for an unknown one).
    """
    window = _window(start, end)
    project_id = await _project_id(session, project)
    try:
        return await workflow_insights(session, project, project_id, workflow_type, window, version=version)
    except UnknownVersionError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{workflow_type} has no version {version}") from exc
