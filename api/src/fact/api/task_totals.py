"""
A task's totals over every run of it, for the Tasks page and a task's page: run count, machine time, human wait, cost.

One grouped query over `runs` per call, never one per task. The cost is the sum of the runs' known costs
(`runs.cost_usd`) with the agent steps whose cost is unknown counted apart (`runs.cost_unknown_steps`): an unknown
cost is never read as 0.
"""

from decimal import Decimal

from fact.core.models import Project, Run
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

CENT_FRACTION = Decimal("0.000001")  # the precision `runs.cost_usd` stores


class TaskTotals(BaseModel):
    """Every run of a task added up; a task fact never ran has `runs` 0 and nothing else."""

    runs: int = 0
    machine_seconds: float = 0.0
    human_wait_seconds: float = 0.0
    cost_usd: Decimal = Decimal(0)  # the known costs only
    cost_unknown_steps: int = 0  # agent steps that reported no cost, over every run


async def task_totals(session: AsyncSession, project: str, key: str | None = None) -> dict[str, TaskTotals]:
    """Return the totals of the project's tasks that have runs (or of `key` alone), by lower-cased task key."""
    task = func.lower(Run.task_key)
    query = (
        select(
            task,
            func.count(Run.id),
            func.coalesce(func.sum(Run.machine_seconds), 0),
            func.coalesce(func.sum(Run.human_wait_seconds), 0),
            func.coalesce(func.sum(Run.cost_usd), 0),
            func.coalesce(func.sum(Run.cost_unknown_steps), 0),
        )
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project)
        .group_by(task)
    )
    if key is not None:
        query = query.where(task == key.lower())
    rows = (await session.execute(query)).all()
    return {
        row[0]: TaskTotals(
            runs=row[1],
            machine_seconds=float(row[2]),
            human_wait_seconds=float(row[3]),
            cost_usd=Decimal(str(row[4])).quantize(CENT_FRACTION),
            cost_unknown_steps=int(row[5]),
        )
        for row in rows
    }
