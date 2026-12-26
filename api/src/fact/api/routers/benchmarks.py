"""
Benchmarks' routes (`docs/spec/benchmarks.md`, Benchmarks; `fact.core.benchmarks`).

- `POST /api/v1/projects/{project}/benchmarks` (**Add to benchmarks**, `project(write)`, audited `benchmark.add`):
  a new benchmark task, a copy of a task (`task_key`: its text, labels and base SHAs, `fact.api.benchmark_tasks`) or
  written by hand (`title`, `body`, `base_sha` for every repository of the project).
- `GET .../benchmarks` (as each read here, anyone's on a public project): the benchmark tasks not deleted, each with
  where it stands (`fact.api.benchmark_progress`) and its newest points;
  `GET .../benchmarks/tasks/{key}` one; `DELETE` deletes it (`project(write)`, audited `benchmark.delete`), its runs
  and points kept as history.
- `GET .../benchmarks/tasks/{key}/points`: its newest points, oldest first (`fact.api.benchmark_points`);
  `GET .../benchmarks/points` each task's latest point.
- `GET .../benchmarks/fill`: how far the project's fill going is, null without one.
- `POST .../benchmarks/run` (**Run**, audited `benchmark.run`): fill the current key's point of one task or every one;
  it answers the project's open fill (`fact.api.benchmark_fills`), 409 without a current key or a benchmark task, and
  fills the project's pool after the response.

A comparison of an experiment's variants on these tasks is a thing of its own (`fact.api.routers.comparisons`); the
tasks say which of those going now use them (`comparisons`).
"""

from dataclasses import replace
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.policy import project as project_policy
from fact.api.auth.resolvers import by_project, by_task
from fact.api.benchmark_fills import RUN, NoKeyError, fill
from fact.api.benchmark_points import MAX_POINTS, PointOut, recent_points, task_points
from fact.api.benchmark_progress import FillProgress, fill_progress, tasks_progress
from fact.api.benchmark_schemas import (
    BenchmarkAdd,
    BenchmarkRunAsk,
    BenchmarkTaskOut,
    BenchmarkTaskRow,
    FillOut,
)
from fact.api.benchmark_tasks import (
    TaskCopy,
    add_benchmark,
    benchmark_task,
    benchmark_tasks,
    check_bases,
    copy_task,
    delete_benchmark,
)
from fact.api.comparison_reads import using
from fact.api.deps import get_session
from fact.api.projects import registered
from fact.api.routers.projects import find_project
from fact.api.scheduler import start_ready
from fact.api.task_ref import TaskReadError, project_files
from fact.core.config_files import ConfigError
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.models import Project
from fact.core.project_config import ProjectConfig
from fact.core.settings import Settings
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
RECENT_POINTS = 12  # of each task of the list: its latest, and the line of each measure

Session = Annotated[AsyncSession, Depends(get_session)]
READ = [USER, project_policy("read", by_project(), anonymous=True)]
WRITE = [USER, project_policy("write", by_project())]
# a benchmark task's routes resolve its project from the key: one asked through another project's path is not found
TASK_READ = [USER, project_policy("read", by_task(), anonymous=True)]
TASK_WRITE = [USER, project_policy("write", by_task())]


async def benchmark_config(settings: Settings, session: AsyncSession, project: Project) -> ProjectConfig:
    """Return the project's config; refused with the reason when it cannot be read."""
    ref = next((r for r in await registered(session) if r.name == project.name), None)
    if ref is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project.name}")
    try:
        config, _ = await project_files(settings, ref)
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except TaskReadError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return config


async def _copy(request: Request, session: AsyncSession, project: Project, body: BenchmarkAdd) -> TaskCopy:
    settings: Settings = request.app.state.settings
    config = await benchmark_config(settings, session, project)
    if body.task_key is None:
        return TaskCopy(
            title=body.title or "",
            body=body.body,
            work_type=body.work_type,
            complexity=body.complexity,
            labels=list(body.labels),
            base_sha=check_bases(config, body.base_sha),
        )
    try:
        app = github_app.shared_app(settings)
        copy = await copy_task(settings, session, project, config=config, key=body.task_key, app=app)
    except (GitHubAppConfigError, GitHubError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"cannot read the task's base commits: {exc}") from exc
    bases = {**copy.base_sha, **body.base_sha}
    return replace(copy, base_sha=check_bases(config, bases))


@router.post("/projects/{project}/benchmarks", status_code=status.HTTP_201_CREATED, dependencies=WRITE)
async def add_benchmark_task(project: str, body: BenchmarkAdd, request: Request, session: Session) -> BenchmarkTaskOut:
    """Add a benchmark task: a copy of a task of the project, or written by hand."""
    row = await find_project(session, project)
    bench = await add_benchmark(session, row, await _copy(request, session, row, body))
    await audit.record(session, request, "benchmark.add", bench.task_key, project=row)
    await session.commit()
    return BenchmarkTaskOut.of(*await benchmark_task(session, row, bench.task_key))


@router.get("/projects/{project}/benchmarks", dependencies=READ)
async def list_benchmark_tasks(project: str, session: Session) -> list[BenchmarkTaskRow]:
    """Return the project's benchmark tasks, oldest first, each with where it stands and its newest points."""
    row = await find_project(session, project)
    tasks = await benchmark_tasks(session, row)
    keys = [bench.task_key for bench, _ in tasks]
    recent = await recent_points(session, row.id, keys, limit=RECENT_POINTS)
    progress = await tasks_progress(session, row.id, recent, keys)
    used = await using(session, keys)
    return [
        BenchmarkTaskRow.row_of(
            bench, task, progress[bench.task_key], recent.get(bench.task_key, []), used[bench.task_key]
        )
        for bench, task in tasks
    ]


@router.get("/projects/{project}/benchmarks/fill", dependencies=READ)
async def read_benchmark_fill(project: str, session: Session) -> FillProgress | None:
    """Return how far the project's fill still going is; null without one."""
    row = await find_project(session, project)
    return await fill_progress(session, row.id)


@router.get("/projects/{project}/benchmarks/points", dependencies=READ)
async def latest_benchmark_points(project: str, session: Session) -> list[PointOut]:
    """Return each benchmark task's latest point, in task order; a task with none is left out."""
    row = await find_project(session, project)
    keys = [bench.task_key for bench, _ in await benchmark_tasks(session, row)]
    recent = await recent_points(session, row.id, keys, limit=1)
    return [point for key in keys for point in recent.get(key, [])]


@router.get("/projects/{project}/benchmarks/tasks/{key:path}/points", dependencies=TASK_READ)
async def benchmark_task_points(
    project: str, key: str, session: Session, limit: Annotated[int, Query(ge=1, le=MAX_POINTS)] = MAX_POINTS
) -> list[PointOut]:
    """Return the benchmark task's `limit` newest points, oldest first: its timeline."""
    row = await find_project(session, project)
    await benchmark_task(session, row, key)
    return await task_points(session, row.id, key, limit=limit)


@router.get("/projects/{project}/benchmarks/tasks/{key:path}", dependencies=TASK_READ)
async def read_benchmark_task(project: str, key: str, session: Session) -> BenchmarkTaskOut:
    """Return the benchmark task with where it stands; 404 for none or a deleted one."""
    row = await find_project(session, project)
    bench, task = await benchmark_task(session, row, key)
    recent = await recent_points(session, row.id, [bench.task_key], limit=RECENT_POINTS)
    progress = await tasks_progress(session, row.id, recent, [bench.task_key])
    used = await using(session, [bench.task_key])
    return BenchmarkTaskOut.of(bench, task, progress[bench.task_key], used[bench.task_key])


@router.delete("/projects/{project}/benchmarks/tasks/{key:path}", dependencies=TASK_WRITE)
async def delete_benchmark_task(project: str, key: str, request: Request, session: Session) -> BenchmarkTaskOut:
    """Delete the benchmark task: it runs no more, and its runs and points stay as history."""
    row = await find_project(session, project)
    out = BenchmarkTaskOut.of(*await benchmark_task(session, row, key))
    await delete_benchmark(session, row, key)
    await audit.record(session, request, "benchmark.delete", key, project=row)
    await session.commit()
    return out


@router.post("/projects/{project}/benchmarks/run", dependencies=WRITE)
async def run_benchmarks(
    project: str, body: BenchmarkRunAsk, request: Request, session: Session, background: BackgroundTasks
) -> FillOut:
    """Fill the current key's point of one benchmark task, or of every one; a full point is never run again."""
    row = await find_project(session, project)
    if body.task_key is not None:
        await benchmark_task(session, row, body.task_key)
    config = await benchmark_config(request.app.state.settings, session, row)
    tasks = None if body.task_key is None else [body.task_key]
    try:
        filling = await fill(session, row, config.benchmarks, RUN, tasks=tasks)
    except NoKeyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if filling is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {row.name} has no benchmark task to run")
    background.add_task(start_ready, request.app.state, row.name)
    filled = FillOut(id=filling.id, points=filling.points, triggers=filling.triggers, started_at=filling.started_at)
    await audit.record(session, request, "benchmark.run", body.task_key or row.name, project=row)
    await session.commit()
    return filled
