"""
Each project's activity, in one read rather than one per project.

For its card on the user home and its row on the Projects page (`docs/spec/ui-home.md`, Home, and Projects and
New project).

- `running` and `next_up` are the scheduler's own answer (`fact.api.scheduler_preview`): its active runs but the paused
  ones, which `paused` counts (`fact.api.run_holds.paused_runs`), and the ready
  tasks it would start in order (waiting only for a slot or a runner, or not at all).
- `merged_days` counts the PRs merged on each of the last 7 UTC days (today included), by the day their change set
  merged, the change sets Insights' change sets merged per day finds (`fact.api.insight_merges`), counting each PR;
  `last_merged_at` is the latest merge, ever.
- `failed_runs` and `cost_usd` count the runs created in the same 7 days, as Insights does: failed is outcome `failed`
  or `needs_human`, and cost adds the known costs, `cost_unknown_steps` counting the steps that reported none.

What needs you is not here: the UI counts it from the open notifications it already reads for the inbox.
"""

from collections import Counter, defaultdict
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fact.api.candidates import project_hold
from fact.api.mirror.reads import offered_counts
from fact.api.pools import Member, members
from fact.api.run_holds import paused_runs
from fact.api.run_predicates import FAILED
from fact.api.scheduler_preview import WAITING_TURN, SchedulerPreview, preview
from fact.api.task_facts import run_held
from fact.api.task_groups import startable
from fact.core.change_set_data import change_set_prs
from fact.core.db import byte_order
from fact.core.enums import ChangeSetState, OutputType
from fact.core.models import Project, Run, RunOutputRow
from fact.core.pool_choice import pick
from fact.core.scheduler import Hold, PoolLoad
from fact.core.settings import Settings
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

DAYS = 7


class DayMerged(BaseModel):
    day: date
    prs: int = 0


class ProjectActivity(BaseModel):
    project: str
    running: int = 0  # runs queued, running or waiting, but the paused ones
    paused: int = 0  # runs that stopped until capacity comes back
    next_up: int = 0  # ready tasks the scheduler would start, in its order
    merged_days: list[DayMerged]  # the last 7 UTC days, oldest first
    last_merged_at: datetime | None = None
    failed_runs: int = 0  # runs created in the 7 days that ended `failed` or `needs_human`
    cost_usd: Decimal = Decimal(0)  # known costs of the runs created in the 7 days
    cost_unknown_steps: int = 0


def window_days(now: datetime) -> list[date]:
    """Return the last `DAYS` UTC days, today included, oldest first."""
    today = now.astimezone(UTC).date()
    return [today - timedelta(days=n) for n in range(DAYS - 1, -1, -1)]


def _start(days: list[date]) -> datetime:
    return datetime(days[0].year, days[0].month, days[0].day, tzinfo=UTC)


async def _merged(session: AsyncSession, start: datetime) -> dict[int, dict[date, int]]:
    """PRs merged since `start`, per project and UTC day."""
    query = (
        select(Run.project_id, RunOutputRow.updated_at, RunOutputRow.data)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(
            RunOutputRow.output_type == OutputType.CHANGE_SET,
            RunOutputRow.state == ChangeSetState.MERGED,
            RunOutputRow.updated_at >= start,
        )
    )
    found: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for project_id, merged_at, data in (await session.execute(query)).all():
        day = merged_at.date()
        found[project_id][day] += max(1, len(change_set_prs(data)))
    return found


async def _last_merged(session: AsyncSession) -> dict[int, datetime]:
    query = (
        select(Run.project_id, func.max(RunOutputRow.updated_at))
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(RunOutputRow.output_type == OutputType.CHANGE_SET, RunOutputRow.state == ChangeSetState.MERGED)
        .group_by(Run.project_id)
    )
    return {row[0]: row[1] for row in (await session.execute(query)).all()}


async def _runs(session: AsyncSession, start: datetime) -> dict[int, tuple[int, Decimal, int]]:
    """Per project, the runs created since `start`: failed, known cost, steps with no cost."""
    query = select(Run.project_id, Run.outcome, Run.cost_usd, Run.cost_unknown_steps).where(Run.created_at >= start)
    found: dict[int, tuple[int, Decimal, int]] = {}
    for project_id, outcome, cost, unknown in (await session.execute(query)).all():
        failed, total, missing = found.get(project_id, (0, Decimal(0), 0))
        found[project_id] = (failed + (outcome in FAILED), total + Decimal(cost or 0), missing + (unknown or 0))
    return found


def _held(found: list[Member], pools: list[PoolLoad]) -> set[str]:
    """Return the projects held whole: by their own hold (a pause, the budget, the `fact` range) or all their pools paused."""
    of_project: dict[str, list[PoolLoad]] = defaultdict(list)
    for pool in pools:
        of_project[pool.project].append(pool)
    return {
        m.project for m in found if project_hold(m) is not None or pick(of_project[m.project]).hold == Hold.POOL_PAUSED
    }


async def _past_the_preview(
    settings: Settings, session: AsyncSession, found: list[Member], planned: SchedulerPreview
) -> dict[str, int]:
    """Count the tasks next up past the ones the preview reads, in each project that has more and would start one."""
    longer = {load.project for load in planned.projects if load.more_ready}
    if not (projects := longer - _held(found, planned.pools)):
        return {}
    capped, chats = await run_held(session, settings.concurrency.max_failed_runs, projects)
    counts = await offered_counts(session, projects, startable(capped, chats))
    read = Counter(e.task.project for e in planned.tasks if e.task.task_hold is None)
    return {name: count - read[name] for name, count in counts.items()}


async def _scheduler(settings: Settings, session: AsyncSession) -> tuple[dict[str, int], dict[str, int]]:
    """Per project name, its active runs and its ready tasks next up."""
    found = await members(settings, session)
    planned = await preview(settings, session, found, background=False)
    running = {load.project: load.active for load in planned.projects}
    next_up = Counter(await _past_the_preview(settings, session, found, planned))
    next_up.update(entry.task.project for entry in planned.tasks if entry.hold in WAITING_TURN)
    return running, next_up


async def _paused(settings: Settings, session: AsyncSession, project_ids: Collection[int] | None) -> dict[int, int]:
    """Count the paused runs of each project of `project_ids` (None: every one) that has some."""
    where = [] if project_ids is None else [Run.project_id.in_(project_ids)]
    paused = await paused_runs(settings, session, *where)
    if not paused:
        return {}
    query = select(Run.project_id, func.count(Run.id)).where(Run.id.in_(paused)).group_by(Run.project_id)
    return {row[0]: int(row[1]) for row in (await session.execute(query)).all()}


async def project_activity(
    state: State, session: AsyncSession, now: datetime, project_ids: Collection[int] | None = None
) -> list[ProjectActivity]:
    """Each project's activity of `project_ids` (None: every registered project), by name."""
    days = window_days(now)
    start = _start(days)
    query = select(Project.id, Project.name).order_by(byte_order(Project.name))
    if project_ids is not None:
        query = query.where(Project.id.in_(project_ids))
    projects = (await session.execute(query)).all()
    merged, last, runs = await _merged(session, start), await _last_merged(session), await _runs(session, start)
    running, next_up = await _scheduler(state.settings, session)
    paused = await _paused(state.settings, session, project_ids)
    found = []
    for project_id, name in projects:
        failed, cost, unknown = runs.get(project_id, (0, Decimal(0), 0))
        per_day = merged.get(project_id, {})
        found.append(
            ProjectActivity(
                project=name,
                running=max(0, running.get(name, 0) - paused.get(project_id, 0)),
                paused=paused.get(project_id, 0),
                next_up=next_up.get(name, 0),
                merged_days=[DayMerged(day=day, prs=per_day.get(day, 0)) for day in days],
                last_merged_at=last.get(project_id),
                failed_runs=failed,
                cost_usd=cost,
                cost_unknown_steps=unknown,
            )
        )
    return found
