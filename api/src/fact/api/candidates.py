"""
What `start_next` may start, read from the task mirror alone: no task source, no GitHub.

A pool's tasks are its project's ready rows (an open file task, or an open issue labelled `fact:ready`), each with why it
waits, if it does: PAUSED (its project is paused, `projects.paused`), INCOMPATIBLE (the project's `fact` range excludes
this version, from its `.fact/project.yaml` (checkout or home) or the newest worker generation's record), NEEDS_HUMAN (the label), PARENT (an
ancestor not ready), DEPENDENCY (the stored `waiting_on`). A ready parent without a work type is not offered: the task sync closes it. Run history then drops a task
with a run in progress (or, for a file task, one that ended any way but `failed`) and holds a failure-capped one
(`run_history_hold`), unless a person released it (`failure_cap.released`).

`candidates` is the pool's first `CANDIDATES` tasks nothing holds, in start order (`fact.core.scheduler.start_order`:
effective priority, depth, id). The mirror may be stale: `start_next` re-reads each before starting it.
"""

import asyncio
from dataclasses import dataclass

from fact.api.failure_cap import released
from fact.api.mirror.compute import Rows, has_label, is_ready, load, not_ready_ancestor
from fact.api.project_home import HomeError, project_settings
from fact.api.projects import paused_projects, registered
from fact.api.run_counts import active_by_project, run_histories
from fact.core.generations import refused_incompatible
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.models import MirroredTask
from fact.core.project_config import DEFAULT_MAX_CONCURRENT_RUNS, incompatible
from fact.core.scheduler import Hold, ProjectLoad, ReadyTask, ReadyTasks, RunRecord, run_history_hold, start_order
from fact.core.settings import ProjectRef, Settings
from fact.core.tasks import is_issue, parse_key
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

CANDIDATES = 10  # read from the mirror per `start_next`; each is re-read in turn until one starts


@dataclass(frozen=True)
class Pool:
    """A project's runner pool as the scheduler sees it: its cap, and why its project runs nothing, if it does not."""

    project: str
    max_concurrent_runs: int = DEFAULT_MAX_CONCURRENT_RUNS
    incompatible: str = ""
    paused: bool = False  # its project is paused: the scheduler starts none of its tasks


async def read_pool(settings: Settings, ref: ProjectRef, *, paused: bool = False) -> Pool:
    """Read the project's pool from its `.fact/project.yaml` (the default cap when it cannot be read or is invalid)."""
    try:
        config = await project_settings(settings, ref)
    except HomeError as exc:
        log.warning("scheduler_skipped_project", project=ref.name, error=str(exc))
        return Pool(ref.name, paused=paused)
    refused = incompatible(config) or refused_incompatible(settings.data_dir, ref.name)
    return Pool(ref.name, config.runner_pool.max_concurrent_runs, refused, paused)


def _own_hold(row: MirroredTask, gated_by: str | None) -> Hold | None:
    """Return what holds the task itself, whatever holds its project."""
    if has_label(row, NEEDS_HUMAN):
        return Hold.NEEDS_HUMAN
    if gated_by is not None:
        return Hold.PARENT
    return Hold.DEPENDENCY if row.waiting_on else None


def _project_hold(pool: Pool) -> Hold | None:
    if pool.paused:
        return Hold.PAUSED
    return Hold.INCOMPATIBLE if pool.incompatible else None


def _offered(row: MirroredTask, pool: Pool) -> bool:
    parent_without_work = is_issue(row.key) and bool(row.sub_issues) and row.work_type is None
    return row.project == pool.project and is_ready(row) and not parent_without_work


def _task(row: MirroredTask, rows: Rows, pool: Pool) -> ReadyTask:
    gated_by = not_ready_ancestor(row, rows) if is_issue(row.key) else None
    own = _own_hold(row, gated_by)
    return ReadyTask(
        project=pool.project,
        task_key=row.key,
        task_id=parse_key(row.key).id,
        priority=row.priority,  # type: ignore[arg-type]
        effective_priority=row.effective_priority,  # type: ignore[arg-type]
        depth=row.depth,
        waiting_on=list(row.waiting_on or []),
        gated_by=gated_by,
        hold=_project_hold(pool) or own,
        task_hold=own,
        incompatible=pool.incompatible,
    )


def apply_history(task: ReadyTask, history: list[RunRecord], max_failed: int) -> ReadyTask | None:
    """Return the task as the scheduler sees it after its runs; None when it is not offered."""
    offered, failed, hold = run_history_hold(history, max_failed, labelled=is_issue(task.task_key))
    if not offered:
        return None
    last = history[0].run_id if history else None
    update = {
        "failed_runs": failed,
        "last_run_id": last,
        "hold": task.hold or hold,
        "task_hold": task.task_hold or hold,
    }
    return task.model_copy(update=update)


async def pool_tasks(settings: Settings, session: AsyncSession, pool: Pool) -> list[ReadyTask]:
    """Every ready task of the pool in the mirror, in start order, each with its hold; none a run history drops."""
    rows = await load(session)
    tasks = [_task(r, rows, pool) for r in rows.values() if _offered(r, pool)]
    histories = await run_histories(session)
    max_failed = settings.concurrency.max_failed_runs
    kept = (apply_history(t, histories.get((t.project, t.task_key), []), max_failed) for t in tasks)
    return sorted(await released(session, [t for t in kept if t is not None]), key=start_order)


async def candidates(settings: Settings, session: AsyncSession, pool: Pool) -> list[ReadyTask]:
    """Return the pool's first `CANDIDATES` tasks nothing holds, in start order."""
    return [t for t in await pool_tasks(settings, session, pool) if t.hold is None][:CANDIDATES]


async def still_ready(settings: Settings, session: AsyncSession, pool: Pool, key: str) -> bool:
    """Whether task `key` is still one nothing holds, by the mirror as it is now (after a re-read)."""
    return any(t.task_key.lower() == key.lower() and t.hold is None for t in await pool_tasks(settings, session, pool))


async def ready_tasks(settings: Settings, session: AsyncSession) -> ReadyTasks:
    """Every project's ready tasks with their holds, and its active runs against its pool's cap: the preview's input."""
    active, paused = await active_by_project(session), await paused_projects(session)
    refs = await registered(session)
    pools = await asyncio.gather(*(read_pool(settings, ref, paused=ref.name in paused) for ref in refs))
    tasks = [t for pool in pools for t in await pool_tasks(settings, session, pool)]
    loads = [
        ProjectLoad(project=p.project, active=active.get(p.project, 0), max_concurrent_runs=p.max_concurrent_runs)
        for p in pools
    ]
    return ReadyTasks(tasks=tasks, projects=loads)
