"""
An experiment's forced runs (`docs/spec/experiments.md`, Run on a task), listed on its page apart from the arms.

They are the live runs a person started with one of its variants, which no arm counts (`fact.api.experiments`).

Each shows its task, its variant, how it ended (or that it is still going), its cost, its scores and whether it reached
the experiment's code (an exposure to it). A dry run is never one: a comparison's are its own (`fact.api.comparison_reads`).
"""

from datetime import datetime

from fact.api.experiments import latest_scores
from fact.core.enums import RunOutcome, RunStatus
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from pydantic import BaseModel
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

LISTED = 50  # the newest forced runs an experiment's page lists


class ForcedRun(BaseModel):
    run_id: str
    task_key: str
    task_title: str | None = None  # its mirror row's, once mirrored
    variant: str
    status: RunStatus
    outcome: RunOutcome | None  # None while it runs
    cost_usd: float
    scores: dict[str, float] = {}  # each score's latest value, by name
    reached: bool  # it was exposed: its workflow reached the experiment's code
    created_at: datetime


async def forced_runs(session: AsyncSession, project: Project, name: str) -> list[ForcedRun]:
    """Return the newest live runs of the project forced into experiment `name`, running ones included."""
    exposure = and_(RunExposure.run_id == Run.id, RunExposure.experiment == name)
    query = (
        select(Run, MirroredTask.title, RunExposure.run_id.label("exposed"))
        .outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
        .outerjoin(RunExposure, exposure)
        .where(Run.project_id == project.id, Run.forced_experiment == name, Run.dry.is_(False))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(LISTED)
    )
    rows = (await session.execute(query)).all()
    scores = await latest_scores(session, [run.id for run, _, _ in rows])
    return [
        ForcedRun(
            run_id=run.id,
            task_key=run.task_key,
            task_title=title,
            variant=run.forced_variant or "",
            status=run.status,
            outcome=run.outcome,
            cost_usd=float(run.cost_usd),
            scores=scores.get(run.id, {}),
            reached=exposed is not None,
            created_at=run.created_at,
        )
        for run, title, exposed in rows
    ]
