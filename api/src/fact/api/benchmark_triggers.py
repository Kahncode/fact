"""
What starts a benchmark fill on its own (`fact.api.benchmark_fills`): a version made current, and the `drift` cron.

- `version_current`: a project's runner made a version current (`POST .../route-holds/release`, its build id and fact
  version). The key it records (`record_current`) changed: a comparison of a variant the project no longer declares
  ends (`drop_undeclared`), and with `benchmarks.on_change` (default true), every
  benchmark task's new point is filled.
- `drift_due`: at each task sync pass, a project with benchmark tasks whose `drift` cron fired since its last drift
  fill (or since its key was made current, the first time) gets a drift fill: every full point of the current key gets
  a new one. Read from state each pass, as nothing in the API ticks. A paused project gets none: one whose cron fired
  meanwhile drifts at the first pass after its resume.

Each fills the project's pool after, so a benchmark run starts once nothing else waits.
"""

from datetime import datetime

from fact.api.benchmark_fills import (
    CONFIG,
    DRIFT,
    FACT,
    NoKeyError,
    config_of,
    drop_undeclared,
    fill,
    record_current,
    state_of,
)
from fact.api.projects import registered
from fact.api.scheduler import start_ready
from fact.api.task_ref import TaskReadError, project_files
from fact.core.benchmarks import BenchmarkState, BenchmarkTask
from fact.core.config_files import ConfigError
from fact.core.cron import last_fire
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.project_config import ProjectConfig
from fact.core.settings import Settings
from fact.core.version import VERSION
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


async def config_now(settings: Settings, session: AsyncSession, name: str) -> ProjectConfig | None:
    """Return the project's config; None when it cannot be read (logged)."""
    ref = next((r for r in await registered(session) if r.name == name), None)
    if ref is None:
        return None
    try:
        config, _ = await project_files(settings, ref)
    except (ConfigError, TaskReadError) as exc:
        log.warning("benchmark_config_unread", project=name, error=str(exc))
        return None
    return config


async def _has_tasks(session: AsyncSession, project_id: int) -> bool:
    query = select(BenchmarkTask.id).where(BenchmarkTask.project_id == project_id, BenchmarkTask.deleted_at.is_(None))
    return await session.scalar(query.limit(1)) is not None


async def version_current(state: State, project: str, build_id: str, fact_version: str | None) -> None:
    """Record the key a version made current; fill its new points when it changed and `on_change` asks. Never raises."""
    config_version = config_of(build_id)
    if config_version is None:
        return
    try:
        async with state.sessions() as session:
            row = await session.scalar(select(Project).where(Project.name == project))
            if row is None:
                return
            changed = await record_current(session, row, config_version, fact_version or VERSION)
            if not changed or not await _has_tasks(session, row.id):
                return
            config = await config_now(state.settings, session, project)
            if config is None:
                return
            await drop_undeclared(session, row.id, config)
            if not config.benchmarks.on_change:
                return
            await fill(session, row, config.benchmarks, CONFIG if CONFIG in changed else FACT)
    except Exception:
        log.exception("benchmark_fill_failed", project=project)
        return
    await start_ready(state, project)


async def drift_due(state: State, now: datetime) -> list[str]:
    """Start a drift fill for each project not paused whose `drift` cron fired since its last one; return those projects."""
    drifted: list[str] = []
    async with state.sessions() as session:
        query = select(Project).join(BenchmarkState, BenchmarkState.project_id == Project.id)
        query = query.where(Project.paused.is_(False)).order_by(Project.name)
        projects = list(await session.scalars(query))
    for project in projects:
        try:
            if await _drift(state, project, now):
                drifted.append(project.name)
        except Exception:
            log.exception("benchmark_drift_failed", project=project.name)
    for name in drifted:
        await start_ready(state, name)
    return drifted


async def _drift(state: State, project: Project, now: datetime) -> bool:
    async with state.sessions() as session:
        if not await _has_tasks(session, project.id):
            return False
        config = await config_now(state.settings, session, project.name)
        bench = await state_of(session, project.id)
        since = bench.drift_at or bench.current_at
        drift = config.benchmarks.drift if config is not None else None
        if config is None or drift is None or since is None or last_fire(drift, now) <= since:
            return False
        bench.drift_at = now
        try:
            await fill(session, project, config.benchmarks, DRIFT)
        except NoKeyError:
            return False
        await session.commit()
        return True
