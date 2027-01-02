"""
What moves a comparison on (`docs/spec/benchmarks.md`, Its runs): its next runs, the tasks it leaves out, its end.

`settle` works out from the runs that count (`fact.api.comparison_runs`) which tasks run no more (their run succeeded
without reaching the experiment's code, or the task was deleted) and which comparisons are done. It runs at each
benchmark run's end, before each background start and at each foreman pass over the project, and is safe to repeat:
nothing is kept but in the database. A comparison that finishes asks for its report in the same transaction, so it is
asked once whatever restarts (`fact.api.analysis_requests` starts it once its runs are scored).

`wanted_runs` is what the comparisons still going miss: on each task with no run going, the setup with the fewest runs
next, so the setups take turns and a version made current meanwhile falls on all of them alike. The oldest comparison
goes first. A run whose setup's pool takes none now waits for it, and so do that task's other setups
(`startable`). `end_undeclared` ends those whose experiment, variant or pool the project no longer declares.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace

from fact.api.comparison_runs import CountedRun, Scope, counted_runs, open_scopes, unreached
from fact.api.forced_starts import declares
from fact.api.mirror.store import find_many
from fact.api.pool_loads import pool_loads
from fact.api.version_needs import task_needs
from fact.core.analysis_models import AnalysisRequest
from fact.core.benchmarks import BenchmarkTask, Forced
from fact.core.comparisons import Comparison, ComparisonEnding, ComparisonTask
from fact.core.db import changed_rows
from fact.core.enums import OPEN_RUN_STATUSES, RunTrigger
from fact.core.experiments import DEFAULT_VARIANT
from fact.core.harness_needs import Needs
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.pool_choice import refusal
from fact.core.project_config import ProjectConfig, project_pools
from fact.core.setups import Setup, short_pool
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

UNREACHED = "A run of this task succeeded without reaching the experiment's code, so it measured nothing of a variant."
TASK_DELETED = "The benchmark task was deleted."
NO_TASK_LEFT = "Every task was left out, so there was nothing more to run."


@dataclass(frozen=True)
class WantedRun:
    """A run a comparison misses: one of its setups on `task_key`."""

    comparison_id: int
    task_key: str
    experiment: str
    setup: Setup

    @property
    def forced(self) -> Forced | None:
        """The variant it forces; None for the default."""
        if self.setup.variant == DEFAULT_VARIANT:
            return None
        return Forced(experiment=self.experiment, variant=self.setup.variant)


Going = dict[int, tuple[Scope, list[CountedRun]]]  # each comparison going, over the tasks it keeps, with their runs


@dataclass(frozen=True)
class _Standing:
    """Where a comparison not ended yet stands, from its runs."""

    scope: Scope  # over the tasks it keeps
    runs: list[CountedRun]  # of those tasks
    left_out: dict[str, str]  # the tasks it runs no more, with why

    @property
    def done(self) -> bool:
        wanted = len(self.scope.tasks) * len(self.scope.arms) * self.scope.runs_each
        return sum(run.ended for run in self.runs) >= wanted  # with no task kept too


async def settle(session: AsyncSession, project_id: int) -> Going:
    """Leave out the tasks and end the comparisons their runs say; return those still going with their runs. Commits."""
    standings = await _standings(session, project_id)
    if not standings:
        return {}
    for scope_id, standing in standings.items():
        await _leave_out(session, scope_id, standing.left_out)
        if not standing.scope.tasks:
            await end(session, [scope_id], ComparisonEnding.ENDED_EARLY, NO_TASK_LEFT)
        elif standing.done and await end(session, [scope_id], ComparisonEnding.FINISHED):
            await _ask_report(session, scope_id)
    await session.commit()
    return _going(standings)


async def still_going(session: AsyncSession, project_id: int) -> Going:
    """Return what `settle` would, writing nothing: for the scheduler's preview."""
    return _going(await _standings(session, project_id))


def _going(standings: dict[int, _Standing]) -> Going:
    return {scope_id: (each.scope, each.runs) for scope_id, each in standings.items() if not each.done}


async def _standings(session: AsyncSession, project_id: int) -> dict[int, _Standing]:
    scopes = await open_scopes(session, project_id)
    if not scopes:
        return {}
    runs: dict[int, list[CountedRun]] = {scope_id: [] for scope_id in scopes}
    for run in await counted_runs(session, list(scopes.values())):
        runs[run.scope_id].append(run)
    live = await _live_tasks(session, {key for scope in scopes.values() for key in scope.tasks})
    standings: dict[int, _Standing] = {}
    for scope_id, scope in scopes.items():
        out = dict.fromkeys(unreached(runs[scope_id]), UNREACHED)
        out |= dict.fromkeys((key for key in scope.tasks if key not in live), TASK_DELETED)
        kept = tuple(key for key in scope.tasks if key not in out)
        counted = [run for run in runs[scope_id] if run.task_key in kept]
        standings[scope_id] = _Standing(_over(scope, kept), counted, out)
    return standings


async def _ask_report(session: AsyncSession, comparison_id: int) -> None:
    """Ask for the report of a comparison that just finished; the caller commits it with the end."""
    row = await session.get_one(Comparison, comparison_id)
    session.add(
        AnalysisRequest(
            project_id=row.project_id,
            experiment=row.experiment,
            comparison_id=row.id,
            scorers=list(row.scorers),
            by_cron=True,
            requested_at=utcnow(),
        )
    )


async def settle_project(state: State, project: str) -> None:
    """`settle` for a project by name: as one of its benchmark runs ends, and at the foreman's pass, which a restart missed."""
    async with state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == project))
        if project_id is not None:
            await settle(session, project_id)


def _over(scope: Scope, tasks: tuple[str, ...]) -> Scope:
    return replace(scope, tasks=tasks)


async def _live_tasks(session: AsyncSession, keys: set[str]) -> set[str]:
    query = select(BenchmarkTask.task_key).where(BenchmarkTask.task_key.in_(keys), BenchmarkTask.deleted_at.is_(None))
    return set(await session.scalars(query))


async def _leave_out(session: AsyncSession, comparison_id: int, reasons: dict[str, str]) -> None:
    for key, reason in reasons.items():
        of_task = (ComparisonTask.comparison_id == comparison_id, ComparisonTask.task_key == key)
        await session.execute(update(ComparisonTask).where(*of_task).values(left_out=reason))
        log.info("comparison_task_left_out", comparison=comparison_id, task_key=key, reason=reason)


async def end(session: AsyncSession, ids: Sequence[int], ending: ComparisonEnding, reason: str | None = None) -> bool:
    """
    End those of the comparisons still going, and say whether any was; the caller commits.

    One that ended meanwhile keeps its own end.
    """
    going = (Comparison.id.in_(ids), Comparison.ended_at.is_(None))
    values = {"ended_at": utcnow(), "ending": ending, "end_reason": reason}
    ended = await changed_rows(session, update(Comparison).where(*going).values(**values))
    if ended:
        log.info("comparison_ended", comparisons=list(ids), ending=ending, reason=reason)
    return bool(ended)


def wanted_runs(going: Going, busy: set[str]) -> list[WantedRun]:
    """Return the next run each comparison misses on each of its tasks not in `busy`, the oldest comparison's first."""
    found: list[WantedRun] = []
    for scope_id, (scope, runs) in going.items():
        made = Counter((run.task_key, run.arm) for run in runs)
        for key in scope.tasks:
            arm = min(scope.arms, key=lambda each, key=key: made[key, each])
            if key not in busy and made[key, arm] < scope.runs_each:
                found.append(WantedRun(scope_id, key, scope.experiment, scope.setup(arm)))
    return found


async def wanted_needs(session: AsyncSession, project: str, wanted: Sequence[WantedRun]) -> dict[str, Needs]:
    """Return what the `wanted` runs' tasks need of a pool, by key, as far as their workflows are known."""
    rows = await find_many(session, {each.task_key for each in wanted})
    return await task_needs(session, project, list(rows.values()))


async def startable(
    session: AsyncSession, project: str, config: ProjectConfig, wanted: Sequence[WantedRun]
) -> list[WantedRun]:
    """Return those of the `wanted` runs whose pool takes a run now."""
    if not wanted:
        return []
    loads = {load.pool: load for load in await pool_loads(session, project_pools(project, config))}
    needs = await wanted_needs(session, project, wanted)

    def takes(each: WantedRun) -> bool:
        load = loads.get(each.setup.pool)
        return load is not None and refusal(load, needs=needs.get(each.task_key, ()), kept=True) is None

    return [each for each in wanted if takes(each)]


async def busy_tasks(session: AsyncSession, keys: set[str]) -> set[str]:
    """Return those of the tasks with a work run in progress: a task has one at a time."""
    going = (Run.status.in_(OPEN_RUN_STATUSES), Run.trigger != RunTrigger.PLAN)
    query = select(Run.task_key).where(Run.task_key.in_(keys), *going).distinct()
    return set(await session.scalars(query))


def undeclared(scope: Scope, config: ProjectConfig) -> str | None:
    """Return why `config` no longer declares what the comparison compares; None when it does."""
    if scope.experiment and scope.experiment not in config.experiments:
        return f"The project no longer declares the experiment {scope.experiment}."
    pools = {pool.name for pool in config.pools}
    for setup in scope.setups:
        if scope.experiment and not declares(config, Forced(experiment=scope.experiment, variant=setup.variant)):
            return f"The project no longer declares the variant {setup.variant} of {scope.experiment}."
        if short_pool(setup.pool) not in pools:
            return f"The project no longer declares the runner pool {short_pool(setup.pool)}."
    return None


async def end_undeclared(session: AsyncSession, project_id: int, config: ProjectConfig) -> None:
    """End the comparisons still going of an experiment, a variant or a pool `config` no longer declares; commits."""
    for scope_id, scope in (await open_scopes(session, project_id)).items():
        if (reason := undeclared(scope, config)) is not None:
            await end(session, [scope_id], ComparisonEnding.ENDED_EARLY, reason)
    await session.commit()
