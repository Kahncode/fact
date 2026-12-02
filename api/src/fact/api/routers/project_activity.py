"""`GET /project-activity`: the viewer's own projects' activity (`listed`), for Home's cards and the Projects page."""

from datetime import UTC, datetime
from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.access import listed_ids
from fact.api.auth.policy import listed
from fact.api.deps import get_session
from fact.api.project_activity import ProjectActivity, project_activity
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER, listed()])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/project-activity")
async def list_project_activity(request: Request, session: Session) -> list[ProjectActivity]:
    """Each project's runs going and tasks next up, its PRs merged on each of the last 7 UTC days, failures and cost."""
    return await project_activity(request.app.state, session, datetime.now(UTC), listed_ids(request.state.viewer))
