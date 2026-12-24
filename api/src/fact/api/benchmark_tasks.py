"""
A project's benchmark tasks (`fact.core.benchmarks`): copies of tasks, or written by hand, kept in the factory database.

`add_benchmark` makes `fact:<project>/bench-<n>`: an internal task whose mirror row holds the title, body, work type,
complexity and labels (fact's own `fact:*` labels left out: they are a task's state, not what routing reads), and a
`BenchmarkTask` row its base SHA per repository and `copied_from`. `copy_task` reads what a copy takes from a task as
its source has it now (`find_task`, `find_internal`): nothing else of the original comes along, and the copy never
reads it again. Its base SHAs are its first run's, else each default branch's head (`fact.api.benchmark_bases`).

A deleted benchmark task's row is closed (`deleted`) and its `BenchmarkTask` marked: its runs and points stay history.
"""

from dataclasses import dataclass, field

from fact.api.benchmark_bases import first_run_results, task_bases
from fact.api.internal_tasks import create_internal_task
from fact.api.mirror.derived import refresh
from fact.api.mirror.store import find
from fact.api.projects import registered
from fact.api.run_start import StartError
from fact.api.run_start_internal import find_internal
from fact.api.run_start_search import find_task
from fact.core.benchmarks import DELETED, BenchmarkTask, bench_task_name, is_benchmark_task
from fact.core.dry_run import is_sha
from fact.core.github.app import GitHubApp
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.project_config import ProjectConfig
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import internal_key, is_internal, parse_key
from fact.core.types import Complexity, TaskType
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

FACT_LABELS = "fact:"  # fact's own labels: a task's state, never copied


@dataclass(frozen=True)
class TaskCopy:
    """What a benchmark task holds: the task's text and routing fields, and where each repository starts."""

    title: str
    body: str
    work_type: TaskType
    complexity: Complexity
    labels: list[str] = field(default_factory=list)
    base_sha: dict[str, str] = field(default_factory=dict)  # full name -> commit
    copied_from: str | None = None


async def copy_task(  # noqa: PLR0913 - where the task is read from, each a keyword
    settings: Settings, session: AsyncSession, project: Project, *, config: ProjectConfig, key: str, app: GitHubApp
) -> TaskCopy:
    """Read task `key` of `project` as its source has it now, with its base SHAs; 404 when it has no such task."""
    if is_benchmark_task(key):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{key} is a benchmark task already")
    projects = await registered(session)
    try:
        if is_internal(key):
            found = await find_internal(settings, session, projects, key, project.name)
        else:
            found = await find_task(settings, projects, key, project.name, trust=False)
    except StartError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    if found.built_in:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{key} runs a built-in workflow: never benchmarked")
    task = found.check.task
    results = await first_run_results(session, project.id, task.key)
    return TaskCopy(
        title=task.title,
        body=task.body,
        work_type=task.type,
        complexity=task.complexity,
        labels=[label for label in task.labels if not label.lower().startswith(FACT_LABELS)],
        base_sha=await task_bases(app, config.repositories, results),
        copied_from=task.key,
    )


def check_bases(config: ProjectConfig, base_sha: dict[str, str]) -> dict[str, str]:
    """Return the base SHAs by the config's full names; 422 unless each repository of the project has a full SHA."""
    given = {name.lower(): sha for name, sha in base_sha.items()}
    names = [repo.full_name for repo in config.repositories]
    if missing := [name for name in names if not is_sha(given.get(name.lower(), ""))]:
        detail = f"a benchmark task names a full commit SHA for each repository: none for {', '.join(missing)}"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return {name: given[name.lower()] for name in names}


async def add_benchmark(session: AsyncSession, project: Project, copy: TaskCopy) -> BenchmarkTask:
    """Make the project's next benchmark task from `copy`, and commit it."""
    name = bench_task_name(await _next_number(session, project))
    await create_internal_task(
        session,
        project.name,
        name,
        title=copy.title,
        body=copy.body,
        work_type=copy.work_type,
        complexity=copy.complexity,
        labels=copy.labels,
    )
    row = BenchmarkTask(
        project_id=project.id,
        task_key=internal_key(project.name, name),
        base_sha=dict(copy.base_sha),
        copied_from=copy.copied_from,
    )
    session.add(row)
    await session.commit()
    return row


async def _next_number(session: AsyncSession, project: Project) -> int:
    keys = await session.scalars(select(BenchmarkTask.task_key).where(BenchmarkTask.project_id == project.id))
    numbers = [int(parse_key(key).id.removeprefix("bench-")) for key in keys]
    return max(numbers, default=0) + 1


async def benchmark_tasks(session: AsyncSession, project: Project) -> list[tuple[BenchmarkTask, MirroredTask]]:
    """Return the project's benchmark tasks not deleted, with their mirror rows, oldest first."""
    query = (
        select(BenchmarkTask, MirroredTask)
        .join(MirroredTask, MirroredTask.key == BenchmarkTask.task_key)
        .where(BenchmarkTask.project_id == project.id, BenchmarkTask.deleted_at.is_(None))
        .order_by(BenchmarkTask.id)
        .options(undefer(MirroredTask.body))
    )
    return [(row[0], row[1]) for row in await session.execute(query)]


async def benchmark_task(session: AsyncSession, project: Project, key: str) -> tuple[BenchmarkTask, MirroredTask]:
    """Return the project's benchmark task `key` with its mirror row; 404 for none, or a deleted one."""
    bench = await session.scalar(
        select(BenchmarkTask).where(
            BenchmarkTask.project_id == project.id, BenchmarkTask.task_key == key, BenchmarkTask.deleted_at.is_(None)
        )
    )
    row = await find(session, key) if bench is not None else None
    if bench is None or row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project.name} has no benchmark task {key}")
    return bench, row


async def delete_benchmark(session: AsyncSession, project: Project, key: str) -> None:
    """Delete the benchmark task: its row closed `deleted`, its runs and points kept; commits."""
    bench, row = await benchmark_task(session, project, key)
    bench.deleted_at = utcnow()
    row.state, row.close_reason, row.closed_at = "closed", DELETED, utcnow()
    await refresh(session, [key])
    await session.commit()
