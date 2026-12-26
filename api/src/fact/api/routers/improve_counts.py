"""
`GET /projects/{project}/improve-counts`: how many benchmark tasks, comparisons, experiments and scorers it has.

The Improve tab's sidebar shows them on each of its views. Their lists work out every item's points, arms and costs, so
they are read only by the view that shows them.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.experiments import declared, exposed_names
from fact.api.projects import ref_of
from fact.api.routers.projects import find_project
from fact.core.benchmarks import BenchmarkTask
from fact.core.comparisons import Comparison
from fact.core.scorers import ScorerRow
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class ImproveCounts(BaseModel):
    benchmarks: int
    comparisons: int  # those that ended too
    experiments: int  # declared ones, and ended ones a run was exposed to
    scorers: int  # those still defined


@router.get("/projects/{project}/improve-counts", dependencies=[project_policy("read", by_project(), anonymous=True)])
async def improve_counts(project: str, request: Request, session: Session) -> ImproveCounts:
    """Count what each view of the project's Improve tab lists."""
    row = await find_project(session, project)
    experiments = {
        *(await declared(request.app.state.settings, ref_of(row)) or {}),
        *await exposed_names(session, row),
    }
    scorers = select(func.count(ScorerRow.id)).where(ScorerRow.project_id == row.id, ScorerRow.deleted_at.is_(None))
    benchmarks = select(func.count(BenchmarkTask.id)).where(
        BenchmarkTask.project_id == row.id, BenchmarkTask.deleted_at.is_(None)
    )
    comparisons = select(func.count(Comparison.id)).where(Comparison.project_id == row.id)
    return ImproveCounts(
        benchmarks=await session.scalar(benchmarks) or 0,
        comparisons=await session.scalar(comparisons) or 0,
        experiments=len(experiments),
        scorers=await session.scalar(scorers) or 0,
    )
