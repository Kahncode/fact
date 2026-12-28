"""
What the comparisons' routes answer, read from their runs (`fact.api.comparison_runs`).

The list counts in the database. One comparison reads the runs that count for it alone, at most its tasks by its arms
by its `runs_each`, without their text. Its runs are a page. A comparison reads the same once its experiment or a task
is gone: the project's config only says why a waiting one waits, and whether it can be compared again.
"""

from collections.abc import Sequence

from fact.api.analysis_requests import runs_left
from fact.api.authors import author_name
from fact.api.benchmark_config import config_now
from fact.api.comparison_machines import different_machines
from fact.api.comparison_reports import latest_report, report_lines
from fact.api.comparison_results import MeasuredRun, results, too_few
from fact.api.comparison_runs import (
    CountedRun,
    Progress,
    Scope,
    counted_runs,
    listed_ids,
    progress_of,
    scope_of,
    tasks_of,
)
from fact.api.comparison_schemas import (
    ComparedRun,
    ComparedTask,
    ComparisonOut,
    ComparisonRow,
    ComparisonState,
    ComparisonUse,
    ComparisonVerdict,
    CountedTaskRun,
    NotCounted,
)
from fact.api.comparison_steps import undeclared, wanted_runs
from fact.api.comparison_waits import Waiting, waiting_of
from fact.api.experiments import latest_scores
from fact.api.run_start import active_run_id
from fact.core.access_models import User
from fact.core.benchmarks import BenchmarkTask
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.enums import RunOutcome
from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import analyze_comparison_name, internal_key
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def comparison_rows(
    session: AsyncSession, project: Project, experiment: str | None = None, *, limit: int, offset: int
) -> tuple[list[ComparisonRow], int]:
    """Return a page of the project's comparisons, or of `experiment`'s, newest first, and how many there are."""
    mine = [Comparison.project_id == project.id]
    if experiment is not None:
        mine.append(Comparison.experiment == experiment)
    query = select(Comparison).where(*mine).order_by(Comparison.id.desc()).limit(limit).offset(offset)
    rows = list(await session.scalars(query))
    total = await session.scalar(select(func.count()).select_from(Comparison).where(*mine)) or 0
    tasks = await tasks_of(session, [row.id for row in rows])
    scopes = {row.id: scope_of(row, tasks[row.id]) for row in rows}
    progress = await progress_of(session, list(scopes.values()))
    people = await _people(session, rows)
    lines = await report_lines(session, project, [row.id for row in rows])
    found = [_row(row, tasks[row.id], scopes[row.id], progress[row.id], people) for row in rows]
    return [each.model_copy(update={"verdict": lines.get(each.id)}) for each in found], total


async def _people(session: AsyncSession, rows: Sequence[Comparison]) -> dict[int, str]:
    ids = {user for row in rows for user in (row.started_by_user, row.stopped_by_user) if user is not None}
    if not ids:
        return {}
    return {user.id: author_name(user) for user in await session.scalars(select(User).where(User.id.in_(ids)))}


def _state(row: Comparison, progress: Progress) -> ComparisonState:
    if row.ending is not None:
        return ComparisonState(row.ending)
    return ComparisonState.RUNNING if progress.going else ComparisonState.WAITING


def _row(
    row: Comparison, tasks: Sequence[ComparisonTask], scope: Scope, progress: Progress, people: dict[int, str]
) -> ComparisonRow:
    return ComparisonRow(
        id=row.id,
        experiment=row.experiment or None,
        setups=list(scope.named),
        reference=scope.reference_arm,
        tasks=[task.task_key for task in tasks],
        runs_each=row.runs_each,
        state=_state(row, progress),
        runs_ended=progress.ended,
        runs=scope.total,
        started_at=row.started_at,
        started_by=people.get(row.started_by_user or 0),
        ended_at=row.ended_at,
        stopped_by=people.get(row.stopped_by_user or 0),
        end_reason=row.end_reason,
    )


async def comparison_out(settings: Settings, session: AsyncSession, project: Project, row: Comparison) -> ComparisonOut:
    """Return one comparison with its results over every task and per task."""
    tasks = (await tasks_of(session, [row.id]))[row.id]
    scope = scope_of(row, tasks)
    counted = await counted_runs(session, [scope])
    ended = sum(run.ended for run in counted)
    listed = _row(row, tasks, scope, Progress(ended, len(counted) - ended), await _people(session, [row]))
    measured = await measured_runs(session, counted)
    names = _score_names(row, measured)
    found = results(measured, scope.arms, scope.reference_arm, scope.tasks, names)
    waiting = Waiting()
    if listed.state == ComparisonState.WAITING:
        following = {each.setup.pool for each in wanted_runs({row.id: (scope, counted)}, set())}
        waiting = await waiting_of(settings, session, project, row, following)
    report = await latest_report(session, project, row.id)
    config = await config_now(settings, session, project.name)
    by_task = await _task_results(session, tasks, scope, measured, names)
    for task in by_task:
        task.runs = [_task_run(run) for run in counted if run.task_key == task.key]
    return ComparisonOut(
        **listed.model_dump(exclude={"verdict"}),
        verdict=ComparisonVerdict(next_step=report.next_step, summary=report.summary) if report is not None else None,
        report=report,
        runs_left_to_score=await runs_left(settings, session, project, row.experiment, row.id),
        analysis_run_id=await active_run_id(
            session, project.name, internal_key(project.name, analyze_comparison_name(row.id))
        ),
        waits_for=waiting.reason,
        waits_for_pool=waiting.pool,
        ready_tasks=waiting.ready_tasks,
        more_ready=waiting.more_ready,
        ahead=waiting.ahead,
        declared=config is not None and undeclared(scope, config) is None,
        cost_usd=await _cost(session, counted),
        too_few_runs=too_few(found),
        machines=await different_machines(session, scope, counted),
        score_names=names,
        results=found,
        task_results=by_task,
    )


def _task_run(run: CountedRun) -> CountedTaskRun:
    return CountedTaskRun(id=run.run_id, setup=run.arm, status=run.status, outcome=run.outcome)


async def _cost(session: AsyncSession, counted: Sequence[CountedRun]) -> float:
    query = select(func.sum(Run.cost_usd)).where(Run.id.in_([run.run_id for run in counted]))
    return float(await session.scalar(query) or 0)


def _score_names(row: Comparison, runs: Sequence[MeasuredRun]) -> list[str]:
    names = {name for run in runs if run.succeeded for name in run.scores}
    return sorted(names, key=lambda name: (name not in row.scorers, name))


async def measured_runs(session: AsyncSession, counted: Sequence[CountedRun]) -> list[MeasuredRun]:
    """Return the runs with what they measured."""
    ids = [run.run_id for run in counted]
    query = select(Run.id, Run.cost_usd, Run.cost_unknown_steps, Run.machine_seconds).where(Run.id.in_(ids))
    rows = await session.execute(query)
    numbers = {run_id: (cost, unknown, seconds) for run_id, cost, unknown, seconds in rows}
    scores = await latest_scores(session, ids)
    found: list[MeasuredRun] = []
    for run in counted:
        cost, unknown, seconds = numbers[run.run_id]
        found.append(
            MeasuredRun(
                task_key=run.task_key,
                arm=run.arm,
                ended=run.ended,
                succeeded=run.succeeded,
                cost_usd=None if unknown else float(cost),
                machine_seconds=seconds,
                scores=scores.get(run.run_id, {}),
            )
        )
    return found


async def _task_results(
    session: AsyncSession,
    tasks: Sequence[ComparisonTask],
    scope: Scope,
    measured: Sequence[MeasuredRun],
    names: Sequence[str],
) -> list[ComparedTask]:
    keys = [task.task_key for task in tasks]
    query = (
        select(BenchmarkTask.task_key, MirroredTask.title, BenchmarkTask.copied_from, BenchmarkTask.deleted_at)
        .outerjoin(MirroredTask, MirroredTask.key == BenchmarkTask.task_key)
        .where(BenchmarkTask.task_key.in_(keys))
    )
    rows = await session.execute(query)
    known = {key: (title, copied_from, deleted) for key, title, copied_from, deleted in rows}
    found: list[ComparedTask] = []
    for task in tasks:
        title, copied_from, deleted = known.get(task.task_key, (None, None, None))
        own = [run for run in measured if run.task_key == task.task_key]
        found.append(
            ComparedTask(
                key=task.task_key,
                title=title,
                copied_from=copied_from,
                deleted=deleted is not None,
                left_out=task.left_out,
                results=results(own, scope.arms, scope.reference_arm, [task.task_key], names)
                if task.left_out is None
                else [],
            )
        )
    return found


async def comparison_runs(
    session: AsyncSession, row: Comparison, *, limit: int, offset: int
) -> tuple[list[ComparedRun], int]:
    """Return a page of the comparison's runs, newest first, and how many it has: those that count nowhere too."""
    tasks = (await tasks_of(session, [row.id]))[row.id]
    left_out = {task.task_key for task in tasks if task.left_out is not None}
    scope = scope_of(row, tasks, whole=True)
    listed = listed_ids(scope).subquery()
    total = await session.scalar(select(func.count()).select_from(listed)) or 0
    setup = (listed.c.variant, listed.c.pool)
    query = (
        select(
            Run.id,
            Run.task_key,
            Run.status,
            Run.outcome,
            Run.cost_usd,
            Run.machine_seconds,
            Run.created_at,
            Run.ended_at,
            Run.config_version,
            Run.fact_version,
            (Run.created_at < scope.started_at).label("before"),
            *setup,
        )
        .join(listed, listed.c.run_id == Run.id)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(limit)
        .offset(offset)
    )
    found = [
        ComparedRun(
            **run._asdict(),
            setup=scope.names[run.variant, run.pool],
            not_counted=_not_counted(run.outcome, run.task_key in left_out),
        )
        for run in await session.execute(query)
    ]
    return found, total


def _not_counted(outcome: str | None, left_out: bool) -> NotCounted | None:  # noqa: FBT001 - a fact of its task
    if outcome == RunOutcome.STOPPED:
        return NotCounted.STOPPED
    return NotCounted.TASK_LEFT_OUT if left_out else None


async def using(session: AsyncSession, task_keys: Sequence[str]) -> dict[str, list[ComparisonUse]]:
    """Return the comparisons going now that run each of the benchmark tasks, the oldest first."""
    query = (
        select(ComparisonTask.task_key, Comparison.id, Comparison.experiment)
        .join(Comparison, Comparison.id == ComparisonTask.comparison_id)
        .where(ComparisonTask.task_key.in_(task_keys), ComparisonTask.left_out.is_(None), Comparison.ended_at.is_(None))
        .order_by(Comparison.id)
    )
    found: dict[str, list[ComparisonUse]] = {key: [] for key in task_keys}
    for key, comparison_id, experiment in await session.execute(query):
        found[key].append(ComparisonUse(id=comparison_id, experiment=experiment or None))
    return found
