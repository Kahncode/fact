"""
A project's scheduled tasks in the mirror: its `.fact/schedules/` read whole, one row per enabled file.

Each sync pass reads every active project's folder; a project going live and a push touching its `.fact/` read its own at
once (`fact.api.schedule_reads`).

Each enabled schedule file is the internal task `fact:<project>/<name>`, its row the task's truth
(`docs/spec/scheduled-tasks.md`, Scheduled tasks): the file gives its title, priority, type, complexity, cron, workflow,
body or prompt and path; its labels and whether it is due are fact's own and left as they are. A file gone or set
`enabled: false` removes the row through `store.remove` (kept, closed, when a run references it) and resolves its `task_held`. A file
that does not parse leaves its row as it was; one whose name makes no valid key, or whose key a task fact created
already holds, is skipped. A folder that cannot be
read changes nothing, nor does a home without a checkout while the pass has no App or the home's rate budget seen last
is under `task_sync.rate_floor`.
"""

from datetime import UTC, datetime

from fact.api.mirror.derived import refresh
from fact.api.mirror.store import link_runs, remove
from fact.api.notification_resolve import task_released
from fact.api.project_home import HomeError
from fact.api.project_schedules import ScheduleFile, read_schedules
from fact.api.sync.budget import Budgets
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.schedule_config import ScheduleConfig
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fact.core.tasks import internal_key
from fact.core.tasks.base import INTERNAL_PREFIX, parse_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


def _fill(row: MirroredTask, file: ScheduleFile, config: ScheduleConfig, project: str, now: datetime) -> None:
    row.project, row.repo, row.minimal = project, None, False
    row.reopen()  # every pass: a row already open is unchanged
    row.title = config.title
    row.priority, row.work_type, row.complexity = config.priority, config.type, config.complexity
    row.cron, row.workflow, row.body, row.prompt = config.cron, config.workflow, config.body, config.prompt
    row.source_path = file.path
    row.synced_at = row.relations_synced_at = now


def _new(key: str) -> MirroredTask:
    return MirroredTask(key=key, labels=[], links=[], waiting_on=[])


async def _scheduled_rows(session: AsyncSession, project: str) -> dict[str, MirroredTask]:
    """Return the project's scheduled task rows (those with a cron), by lower-cased key."""
    query = select(MirroredTask).where(
        MirroredTask.project == project, MirroredTask.cron.is_not(None), MirroredTask.key.startswith(INTERNAL_PREFIX)
    )
    return {r.key.lower(): r for r in await session.scalars(query)}


async def _created_keys(session: AsyncSession, project: str) -> set[str]:
    """Return the lower-cased keys of the project's created internal tasks (those without a cron)."""
    query = select(MirroredTask.key).where(
        MirroredTask.project == project, MirroredTask.cron.is_(None), MirroredTask.key.startswith(INTERNAL_PREFIX)
    )
    return {k.lower() for k in await session.scalars(query)}


def _valid_key(key: str) -> bool:
    try:
        parse_key(key)
    except ValueError:
        return False
    return True


async def _remote_skipped(session: AsyncSession, settings: Settings, ref: ProjectRef, app: GitHubApp | None) -> bool:
    """Whether the home must not be read this pass: no checkout, and no App or its rate budget under the floor."""
    if project_path(ref) is not None:
        return False
    if app is None:
        return True
    budgets = Budgets(settings.task_sync.rate_floor)
    cursor = await session.get(TaskCursor, ref.home)
    budgets.load(ref.home, cursor.budgets if cursor is not None else None)
    if budgets.low(ref.home, "core"):
        log.info("task_sync_rate_floor", repo=ref.home, budgets=budgets.of(ref.home))
        return True
    return False


async def read_schedules_into_mirror(
    session: AsyncSession, settings: Settings, ref: ProjectRef, app: GitHubApp | None = None
) -> set[str]:
    """Mirror the project's enabled scheduled tasks and settle them; return the keys of the rows written or removed."""
    if await _remote_skipped(session, settings, ref, app):
        return set()
    try:
        files = await read_schedules(ref, app)
    except HomeError as exc:
        log.warning("task_sync_schedules_skipped", project=ref.name, error=str(exc))
        return set()
    existing = await _scheduled_rows(session, ref.name)
    created = await _created_keys(session, ref.name)
    now, changed, written = datetime.now(UTC), set[str](), list[MirroredTask]()
    for file in files:
        key = internal_key(ref.name, file.name)
        if not _valid_key(key):
            log.warning("task_sync_schedule_bad_name", project=ref.name, path=file.path)
            continue
        if file.config is None:  # invalid: keep the row as it was until the file is fixed
            existing.pop(key.lower(), None)
            log.warning("task_sync_schedule_invalid", project=ref.name, path=file.path, error=file.error)
            continue
        if not file.config.enabled:
            continue
        if key.lower() in created:  # a created task holds the name: the schedule waits for it to be renamed
            log.warning("task_sync_schedule_name_taken", project=ref.name, path=file.path, task_key=key)
            continue
        row = existing.pop(key.lower(), None)
        if row is None:
            row = _new(key)
            session.add(row)
        _fill(row, file, file.config, ref.name, now)
        written.append(row)
        changed.add(key)
    for gone in existing.values():  # deleted, renamed or disabled: its hold goes with it
        changed.add(gone.key)
        await task_released(session, gone.key)
        await remove(session, gone)
    await link_runs(session, written)
    await refresh(session, changed)
    return changed
