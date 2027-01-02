"""
Which tasks can be copied into a benchmark task: a tracker's done task that fact ran (`docs/spec/benchmarks.md`).

Fact ran it: a run that was no planning chat, and one of those left the commit a copy starts at.

The one rule, as SQL over mirror rows: **Add to benchmarks** refuses by it (`fact.api.benchmark_tasks`), the task's and
the run's reads say by it whether to offer the button, and Add task's search filters by it (`GET /search`).
"""

from fact.api.counted_runs import counts_as_run
from fact.api.mirror.compute import labels_name
from fact.api.task_filter import ShownState
from fact.api.task_groups import closed_state
from fact.core.benchmarks import BENCH_TASK_PREFIX
from fact.core.dry_run import RESULT_KEY
from fact.core.enums import RunTrigger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.base import INTERNAL_PREFIX
from fact.core.tasks.github_fields import HUMAN_LABEL
from sqlalchemy import ColumnElement, Exists, and_, case, exists, func, literal, not_, null, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


def work_runs() -> ColumnElement[bool]:
    """Match the runs that did a task's work: those that count, a planning chat aside."""
    return and_(counts_as_run(), Run.trigger != RunTrigger.PLAN)


def _ran() -> Exists:
    """Match the rows whose task fact ran, in the row's project."""
    runs = select(Run.id).join(Project, Project.id == Run.project_id)
    return exists(runs.where(Project.name == MirroredTask.project, Run.task_key == MirroredTask.key, work_runs()))


def _left_a_commit() -> Exists:
    """Match the rows with a work run that recorded where its result is: a PR, or a dry run's bases."""
    outputs = select(RunOutputRow.run_id).join(Run, Run.id == RunOutputRow.run_id)
    outputs = outputs.join(Project, Project.id == Run.project_id)
    return exists(
        outputs.where(
            Project.name == MirroredTask.project,
            Run.task_key == MirroredTask.key,
            work_runs(),
            RunOutputRow.key.in_((CHANGE_SET_KEY, RESULT_KEY)),
        )
    )


def _refusals() -> list[tuple[ColumnElement[bool], str]]:
    """Return what keeps a row from being copied, each with its reason, the first that holds naming it."""
    internal = MirroredTask.key.startswith(INTERNAL_PREFIX, autoescape=True)
    benchmark = and_(internal, MirroredTask.key.contains(f"/{BENCH_TASK_PREFIX}", autoescape=True))
    state = closed_state()
    return [
        (benchmark, "is a benchmark task already"),
        (internal, "is one of fact's own tasks: only a task of the tracker can be added to the benchmarks"),
        (labels_name(HUMAN_LABEL), "is a task for a person: there is nothing for fact to run again"),
        (MirroredTask.state != "closed", "is still open: only a done task can be added to the benchmarks"),
        (state == ShownState.dropped.value, "was dropped: only a done task can be added to the benchmarks"),
        (state != ShownState.done.value, "was closed without being done: only a done task can be added"),
        (not_(_ran()), "was never run by fact: only a task fact ran has a known commit to start from"),
        (
            not_(_left_a_commit()),
            (
                "has no run of fact that opened a PR, so the commit it started from is not known: "
                "write the benchmark task by hand, with the starting commit"
            ),
        ),
    ]


def addable() -> ColumnElement[bool]:
    """Match the mirror rows that can be copied into a benchmark task."""
    return not_(or_(*(condition for condition, _ in _refusals())))


async def refusal(session: AsyncSession, project: str, key: str) -> str | None:
    """Return why `project`'s task `key` cannot be copied, None when it can; `LookupError` when it has no such task."""
    refusals = _refusals()
    reason = case(*((condition, literal(text)) for condition, text in refusals), else_=null())
    query = select(MirroredTask.key, reason).where(
        func.lower(MirroredTask.key) == key.lower(), MirroredTask.project == project
    )
    found = (await session.execute(query)).first()
    if found is None:
        msg = f"Project {project} has no task {key}"
        raise LookupError(msg)
    return None if found[1] is None else f"{found[0]} {found[1]}"


async def can_add(session: AsyncSession, project: str, key: str) -> bool:
    """Whether `project`'s task `key` can be copied into a benchmark task."""
    query = select(MirroredTask.key).where(
        func.lower(MirroredTask.key) == key.lower(), MirroredTask.project == project, addable()
    )
    return await session.scalar(query) is not None
