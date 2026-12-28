"""
What the Tasks page shows of a project's scheduled tasks: each one's cron, next fire and file (`TaskSchedule`).

The cron and the file come from the task's mirror row, its truth. The next fire is read from its Temporal Schedule
(`fact.api.schedule_firing` keeps one per row, in the project's namespace), the time Temporal will actually fire it; when Temporal cannot be read
(down, slow, or the Schedule not made yet) it is computed from the cron instead, so the page always says one. The file
links to the home repository's default branch on GitHub (`blob/HEAD`, which GitHub resolves to it).
"""

import asyncio
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from fact.api.mirror.store import find
from fact.api.project_home import HomeError
from fact.api.project_schedules import read_prompt
from fact.api.projects import registered_ref
from fact.api.task_schemas import TaskSchedule
from fact.api.temporal import TemporalConnection, connect_temporal
from fact.api.tracker_links import GITHUB
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.project_config import FACT_DIR
from fact.core.schedule_config import SCHEDULE_SUFFIX, SCHEDULES_DIR, next_fire, temporal_schedule_id
from fact.core.settings import Settings, project_path
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal, parse_key
from fact.core.temporal_namespaces import project_namespace
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client
from temporalio.service import RPCError

log = get_logger(__name__)

TEMPORAL_WAIT = timedelta(seconds=3)  # the page does not wait longer for Temporal: past it, the cron says


async def _temporal(connection: TemporalConnection, project: str) -> Client | None:
    try:
        async with asyncio.timeout(TEMPORAL_WAIT.total_seconds()):
            return await connect_temporal(connection, project_namespace(project))
    except (HTTPException, TimeoutError) as exc:
        log.info("schedule_next_fire_from_cron", reason=str(getattr(exc, "detail", exc)) or "timeout")
        return None


async def _temporal_fire(client: Client | None, schedule_id: str) -> datetime | None:
    """Return the next time the Temporal Schedule fires; None when it cannot be read or has none."""
    if client is None:
        return None
    try:
        described = await client.get_schedule_handle(schedule_id).describe(rpc_timeout=TEMPORAL_WAIT)
    except (RPCError, TimeoutError) as exc:
        log.info("schedule_describe_failed", schedule_id=schedule_id, error=str(exc))
        return None
    times = described.info.next_action_times
    return min(times).astimezone(UTC) if times else None


def _file(row: MirroredTask, name: str) -> str:
    return row.source_path or f"{FACT_DIR}/{SCHEDULES_DIR}/{name}{SCHEDULE_SUFFIX}"


async def schedules_of(
    connection: TemporalConnection, home: str, project: str, rows: Iterable[MirroredTask]
) -> dict[str, TaskSchedule]:
    """Return the schedule of each scheduled task among `rows`, by lower-cased key."""
    scheduled = [r for r in rows if r.cron is not None and is_internal(r.key)]
    if not scheduled:
        return {}
    client = await _temporal(connection, project)
    names = [parse_key(r.key).id for r in scheduled]
    fires = await asyncio.gather(*(_temporal_fire(client, temporal_schedule_id(project, n)) for n in names))
    now = utcnow()
    found: dict[str, TaskSchedule] = {}
    for row, name, fire in zip(scheduled, names, fires, strict=True):
        cron = row.cron or ""
        path = _file(row, name)
        found[row.key.lower()] = TaskSchedule(
            cron=cron,
            next_fire=fire or next_fire(cron, now),
            next_fire_from="temporal" if fire else "cron",
            file=path,
            file_url=f"{GITHUB}/{home}/blob/HEAD/{path}",
        )
    return found


async def project_schedules(
    connection: TemporalConnection, session: AsyncSession, project: str, key: str | None = None
) -> dict[str, TaskSchedule]:
    """Return the schedule of each of the project's scheduled tasks (or of task `key` alone), by lower-cased key."""
    if key is not None and not is_internal(key):
        return {}
    ref = await registered_ref(session, project)
    if ref is None:
        return {}
    query = select(MirroredTask).where(MirroredTask.project == project, MirroredTask.cron.is_not(None))
    if key is not None:
        query = query.where(func.lower(MirroredTask.key) == key.lower())
    rows = list(await session.scalars(query))
    await session.commit()  # no transaction stays open while Temporal answers
    return await schedules_of(connection, ref.home, project, rows)


async def with_prompt_text(settings: Settings, session: AsyncSession, project: str, key: str, body: str) -> str:
    """
    Return the text a scheduled task's page shows as its description.

    A task whose file names a prompt (`.fact/prompts/<name>.md`) has no inline body: the prompt's text is read now, from
    the checkout or the home, the same text a run gets. Any other task, or a prompt that cannot be read, keeps `body`.
    """
    row = await find(session, key) if is_internal(key) else None
    if row is None or row.prompt is None:
        return body
    ref = await registered_ref(session, project)
    if ref is None:
        return body
    try:
        app = None if project_path(ref) is not None else github_app.shared_app(settings)
        return await read_prompt(ref, app, row.prompt)
    except (HomeError, GitHubAppConfigError) as exc:
        log.warning("task_prompt_unreadable", task_key=key, prompt=row.prompt, error=str(exc))
        return body
