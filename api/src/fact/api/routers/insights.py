"""Insights over HTTP: a project's numbers and one workflow's (`fact.api.insights`)."""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.insight_periods import PeriodDays
from fact.api.insight_schemas import ProjectInsights, WorkflowInsights
from fact.api.insight_workflow import UnknownVersionError, workflow_insights
from fact.api.insights import project_insights
from fact.api.lookups import project_or_404
from fact.core.model_columns import utcnow
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
Days = Annotated[PeriodDays, Query(description="How many full UTC days, ending yesterday")]
Version = Annotated[
    int | None, Query(ge=1, description="Count only this workflow version's runs in the headline numbers and stages")
]


@router.get("/projects/{project}/insights", dependencies=[project("read", by_project(), anonymous=True)])
async def get_project_insights(project: str, session: Session, days: Days = PeriodDays.WEEK) -> ProjectInsights:
    """
    Count the project's runs created in its last full UTC days: per day by outcome, tasks done, cost, human share and per stage.

    The days end yesterday; each is listed, empty ones included.
    """
    return await project_insights(session, await project_or_404(session, project), days, utcnow())


@router.get(
    "/projects/{project}/workflows/{workflow_type}/insights",
    dependencies=[project("read", by_project(), anonymous=True)],
)
async def get_workflow_insights(
    project: str, workflow_type: str, session: Session, days: Days = PeriodDays.WEEK, version: Version = None
) -> WorkflowInsights:
    """
    One workflow type's numbers over its runs created in the last full UTC days: headline, time per day, stages, versions and manifest.

    With `version`, the headline numbers, the stages and the manifest are that version's (404 for an unknown one).
    """
    found = await project_or_404(session, project)
    try:
        return await workflow_insights(session, found, workflow_type, days, utcnow(), version=version)
    except UnknownVersionError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{workflow_type} has no version {version}") from exc
