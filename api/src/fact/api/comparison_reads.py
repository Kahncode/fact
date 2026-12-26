"""
What the comparisons' routes answer, read from their runs (`fact.api.comparison_runs`).

The list counts in the database. One comparison reads the runs that count for it alone, at most its tasks by its arms
by its `runs_each`, without their text. Its runs are a page. A comparison reads the same once its experiment or a task
is gone: nothing here reads the project's config but why a waiting one waits.
"""

from collections.abc import Sequence

from fact.api.analysis_requests import runs_left
from fact.api.authors import author_name
from fact.api.candidates import candidates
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
    ComparisonWait,
    NotCounted,
    ReportLine,
)
from fact.api.experiments import latest_scores
from fact.api.pools import project_member
from fact.api.run_start import ACTIVE_STATUSES, active_run_id
from fact.core.access_models import User
from fact.core.benchmarks import BenchmarkTask
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.enums import RunOutcome, RunTrigger
from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import analyze_comparison_name, internal_key
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

BACKGROUND = (RunTrigger.SCORE, RunTrigger.BENCHMARK)


async def comparison_rows(
    session: AsyncSession, project: Project, *, limit: int, offset: int
) -> tuple[list[ComparisonRow], int]:
    """Return a page of the project's comparisons, newest first, and how many it has."""
    mine = Comparison.project_id == project.id
    query = select(Comparison).where(mine).order_by(Comparison.id.desc()).limit(limit).offset(offset)
    rows = list(await session.scalars(query))
    total = await session.scalar(select(func.count()).select_from(Comparison).where(mine)) or 0
    tasks = await tasks_of(session, [row.id for row in rows])
    scopes = {row.id: scope_of(row, tasks[row.id]) for row in rows}
    progress = await progress_of(session, list(scopes.values()))
    people = await _people(session, rows)
    lines = await report_lines(session, project, [row.id for row in rows])
    found = [_row(row, tasks[row.id], scopes[row.id], progress[row.id], people) for row in rows]
    return [each.model_copy(update={"latest_report": lines.get(each.id)}) for each in found], total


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
        experiment=row.experiment,
        variants=row.variants,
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
    found = results(measured, scope.arms, scope.tasks, names)
    waits = await _waits_for(settings, session, project) if listed.state == ComparisonState.WAITING else None
    report = await latest_report(session, project, row.id)
    line = ReportLine(next_step=report.next_step, summary=report.summary) if report is not None else None
    return ComparisonOut(
        **listed.model_dump(exclude={"latest_report"}),
        latest_report=line,
        report=report,
        runs_left_to_score=await runs_left(settings, session, project, row.experiment, row.id),
        analysis_run_id=await active_run_id(
            session, project.name, internal_key(project.name, analyze_comparison_name(row.id))
        ),
        waits_for=waits,
        too_few_runs=too_few(found),
        score_names=names,
        results=found,
        task_results=await _task_results(session, tasks, scope, measured, names),
    )


def _score_names(row: Comparison, runs: Sequence[MeasuredRun]) -> list[str]:
    names = {name for run in runs if run.succeeded for name in run.scores}
    return sorted(names, key=lambda name: (name not in row.scorers, name))


async def measured_runs(session: AsyncSession, counted: Sequence[CountedRun]) -> list[MeasuredRun]:
    """Return the runs with what they measured."""
    ids = [run.run_id for run in counted]
    query = select(Run.id, Run.cost_usd, Run.cost_unknown_steps, Run.machine_seconds).where(Run.id.in_(ids))
    numbers = {run_id: rest for run_id, *rest in await session.execute(query)}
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
        select(BenchmarkTask.task_key, MirroredTask.title, BenchmarkTask.deleted_at)
        .outerjoin(MirroredTask, MirroredTask.key == BenchmarkTask.task_key)
        .where(BenchmarkTask.task_key.in_(keys))
    )
    known = {key: (title, deleted) for key, title, deleted in await session.execute(query)}
    found: list[ComparedTask] = []
    for task in tasks:
        title, deleted = known.get(task.task_key, (None, None))
        own = [run for run in measured if run.task_key == task.task_key]
        found.append(
            ComparedTask(
                key=task.task_key,
                title=title,
                deleted=deleted is not None,
                left_out=task.left_out,
                results=results(own, scope.arms, [task.task_key], names) if task.left_out is None else [],
            )
        )
    return found


async def _waits_for(settings: Settings, session: AsyncSession, project: Project) -> ComparisonWait | None:
    """Say why the project starts none of a waiting comparison's runs, as `start_next` would find it."""
    member = await project_member(settings, session, project.name)
    if member is None:
        return None
    if member.paused:
        return ComparisonWait.PAUSED
    if await candidates(settings, session, member):
        return ComparisonWait.READY_TASKS
    going = select(Run.id).where(
        Run.project_id == project.id, Run.status.in_(ACTIVE_STATUSES), Run.trigger.in_(BACKGROUND)
    )
    return ComparisonWait.BACKGROUND_RUNS if await session.scalar(going.limit(1)) is not None else None


async def comparison_runs(
    session: AsyncSession, row: Comparison, *, limit: int, offset: int
) -> tuple[list[ComparedRun], int]:
    """Return a page of the comparison's runs, newest first, and how many it has: those that count nowhere too."""
    tasks = (await tasks_of(session, [row.id]))[row.id]
    left_out = {task.task_key for task in tasks if task.left_out is not None}
    scope = scope_of(row, tasks, whole=True)
    listed = listed_ids(scope).subquery()
    total = await session.scalar(select(func.count()).select_from(listed)) or 0
    query = (
        select(
            Run.id,
            Run.task_key,
            listed.c.arm.label("variant"),
            Run.status,
            Run.outcome,
            Run.cost_usd,
            Run.machine_seconds,
            Run.created_at,
            Run.config_version,
            Run.fact_version,
            (Run.created_at < scope.started_at).label("before"),
        )
        .join(listed, listed.c.run_id == Run.id)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(limit)
        .offset(offset)
    )
    found = [
        ComparedRun(**run._asdict(), not_counted=_not_counted(run.outcome, run.task_key in left_out))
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
        found[key].append(ComparisonUse(id=comparison_id, experiment=experiment))
    return found
