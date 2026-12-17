"""
Each project's spend of the day against its daily budget (`runner-pools.md`, Budgets), read from state on each read.

`spends` sums, for each project given with its `budget_usd_per_day`, the costs its runs' steps reported since 00:00 UTC
(`fact.core.budget.day_spend`): a run's cost is its project's, or the one it works for (`runs.for_project_id`). An
agent step with no reported cost counts nothing and is counted apart; a step without a harness has no cost. Nothing
ticks: the scheduler, a run's hold, the banner and Settings each read it, so the hold ends with the first read after
00:00 UTC, or after an admin's Lift for today (`projects.budget_lifted_at`). Times come from `now`, which tests
replace to move the clock.
"""

from collections.abc import Mapping
from datetime import datetime

from fact.core.budget import DaySpend, day_spend, day_start
from fact.core.enums import StepStatus
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, Step
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


def now() -> datetime:
    """Return the API's time for budgets (a test replaces `utcnow` here)."""
    return utcnow()


def cost_project(run: Run) -> int:
    """Return the id of the project whose budget `run`'s cost counts against."""
    return run.for_project_id or run.project_id


async def spends(session: AsyncSession, budgets: Mapping[str, float | None]) -> dict[str, DaySpend]:
    """Return, by project name, the day's spend of each project of `budgets` (its `budget_usd_per_day`, None: none)."""
    if not budgets:
        return {}
    at = now()
    rows = await session.execute(
        select(Project.id, Project.name, Project.budget_lifted_at).where(Project.name.in_(budgets))
    )
    projects = {pid: (name, lifted) for pid, name, lifted in rows.all()}
    if not projects:
        return {}
    owner = func.coalesce(Run.for_project_id, Run.project_id)
    query = (
        select(owner, Step.ended_at, Step.cost_usd)
        .join(Run, Run.id == Step.run_id)
        .where(
            owner.in_(projects),
            Step.status == StepStatus.FINISHED,
            Step.ended_at >= day_start(at),
            or_(Step.cost_usd.is_not(None), Step.harness.is_not(None)),
        )
    )
    costs: dict[int, list] = {pid: [] for pid in projects}
    for pid, ended, cost in (await session.execute(query)).all():
        costs[pid].append((ended, cost))
    return {
        name: day_spend(costs[pid], budgets[name], at, lifted_at=lifted) for pid, (name, lifted) in projects.items()
    }


async def held_spends(session: AsyncSession, budgets: Mapping[str, float | None]) -> dict[str, DaySpend]:
    """Return the day's spend of each project of `budgets` that sets one; none for a project without a budget."""
    return await spends(session, {name: budget for name, budget in budgets.items() if budget is not None})
