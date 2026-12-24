"""
Each scheduled task's Temporal Schedule, kept in step with its mirror row (`scheduled-tasks.md`, Scheduled tasks).

The file is the only source and the Temporal Schedule a derived copy: once the task sync, or a read outside it
(`fact.api.schedule_reads`), has upserted and deleted the scheduled tasks' rows (`fact.api.sync.schedules`),
`sync_schedules` makes each active project's Temporal namespace hold one Schedule per row of it,
`fact-schedule-<project>-<name>`, firing on the row's cron in UTC by starting the built-in workflow `fire_schedule` with
the task's key, which the project's runner serves (`fact.core.builtin_workflows.builtin_queue`). A missing one is created, one whose cron, key or format changed is updated (its note says all three, so a
Schedule already in step costs one describe, which also says whether it is paused; `SCHEDULE_FORMAT` goes up with any change to the action or spec built
here, so existing Schedules take it at the next pass), and every `fact-schedule-*` Schedule without a row is deleted: a file gone or
disabled, a renamed one, or one a failed pass left behind.

A paused project's Schedules are kept, paused: pausing and resuming a project brings its own in step after the response
(`follow_pause`), and every later sync keeps them so. The fires missed meanwhile are the resume's to make up
(`fact.api.missed_fires`).

Temporal out of reach changes nothing, and one project's
namespace that fails leaves the others' alone; the next pass catches up. A deleted project's go with its namespace. The API never fires anything itself (`docs/spec/scheduling.md`, No timers in the API).
"""

from collections.abc import Collection
from dataclasses import dataclass, field, replace

from fact.api.projects import paused_projects
from fact.api.temporal import TemporalConnection, connect_temporal
from fact.core.activity_contract import FIRE_SCHEDULE
from fact.core.builtin_workflows import builtin_queue
from fact.core.enums import ProjectStatus
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.schedule_config import TEMPORAL_SCHEDULE_PREFIX, temporal_schedule_id
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.base import INTERNAL_PREFIX
from fact.core.temporal_namespaces import project_namespace
from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleSpec,
    ScheduleState,
    ScheduleUpdate,
    ScheduleUpdateInput,
)
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)

SCHEDULE_FORMAT = 2  # raise it with any change to what `Wanted.schedule` builds: every Schedule is then rewritten


@dataclass(frozen=True)
class Wanted:
    """The Temporal Schedule one scheduled task's row asks for."""

    project: str
    schedule_id: str
    key: str
    cron: str
    paused: bool = False  # its project is: it fires nothing

    @property
    def note(self) -> str:
        """What the Schedule says it is: compared to tell whether it is in step."""
        return f"{self.key} at {self.cron!r} (UTC), format {SCHEDULE_FORMAT}"

    def schedule(self) -> Schedule:
        return Schedule(
            action=ScheduleActionStartWorkflow(
                FIRE_SCHEDULE, self.key, id=f"fire-{self.schedule_id}", task_queue=builtin_queue(self.project)
            ),
            spec=ScheduleSpec(cron_expressions=[self.cron], time_zone_name="UTC"),
            state=ScheduleState(note=self.note, paused=self.paused),
        )


@dataclass
class ScheduleSync:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)


async def wanted_schedules(session: AsyncSession, project: str | None = None) -> dict[str, dict[str, Wanted]]:
    """Return, by active project (or of `project` alone), the Schedule each scheduled task's row asks for, by its id."""
    projects = select(Project.name, Project.paused).where(Project.status == ProjectStatus.ACTIVE).order_by(Project.name)
    rows = select(MirroredTask).where(
        MirroredTask.key.startswith(INTERNAL_PREFIX),
        MirroredTask.cron.is_not(None),
        or_(MirroredTask.state.is_(None), MirroredTask.state != "closed"),  # a row kept closed has no Schedule
    )
    if project is not None:
        projects, rows = projects.where(Project.name == project), rows.where(MirroredTask.project == project)
    paused = dict((await session.execute(projects)).all())
    wanted: dict[str, dict[str, Wanted]] = {name: {} for name in paused}
    for row in await session.scalars(rows):
        if row.project not in wanted or row.cron is None:
            continue
        name = row.key[len(INTERNAL_PREFIX) + len(row.project) + 1 :]
        schedule_id = temporal_schedule_id(row.project, name)
        wanted[row.project][schedule_id] = Wanted(row.project, schedule_id, row.key, row.cron, paused[row.project])
    return wanted


async def _put(client: Client, wanted: Wanted, done: ScheduleSync) -> None:
    handle = client.get_schedule_handle(wanted.schedule_id)
    try:
        described = await handle.describe()
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        await client.create_schedule(wanted.schedule_id, wanted.schedule())
        done.created.append(wanted.schedule_id)
        return
    state = described.schedule.state
    if (state.note, state.paused) == (wanted.note, wanted.paused):
        return

    def rewrite(_: ScheduleUpdateInput) -> ScheduleUpdate:
        return ScheduleUpdate(schedule=wanted.schedule())

    await handle.update(rewrite)
    done.updated.append(wanted.schedule_id)


async def _delete(client: Client, schedule_id: str, done: ScheduleSync) -> None:
    try:
        await client.get_schedule_handle(schedule_id).delete()
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:  # listed but gone since (the list lags behind)
            raise
        return
    done.deleted.append(schedule_id)


async def put_schedules(client: Client, wanted: dict[str, Wanted], done: ScheduleSync) -> None:
    """Make one namespace's `fact-schedule-*` Schedules the wanted ones; a failure skips that one."""
    for item in wanted.values():
        try:
            await _put(client, item, done)
        except RPCError as exc:
            log.warning("schedule_put_failed", schedule_id=item.schedule_id, error=str(exc))
    async for listed in await client.list_schedules():
        if listed.id.startswith(TEMPORAL_SCHEDULE_PREFIX) and listed.id not in wanted:
            try:
                await _delete(client, listed.id, done)
            except RPCError as exc:
                log.warning("schedule_delete_failed", schedule_id=listed.id, error=str(exc))


def _switched(put: dict[str, dict[str, Wanted]], paused: Collection[str]) -> dict[str, dict[str, Wanted]]:
    """Return what the projects paused or resumed since `put` was read ask for now."""
    return {
        name: {key: replace(each, paused=name in paused) for key, each in schedules.items()}
        for name, schedules in put.items()
        if any(each.paused != (name in paused) for each in schedules.values())
    }


async def sync_schedules(
    session: AsyncSession, temporal: TemporalConnection, project: str | None = None, *, skip: Collection[str] = ()
) -> ScheduleSync | None:
    """
    Bring each active project's Schedules (or `project`'s alone, never those of `skip`) in step with its scheduled tasks' rows.

    None when Temporal could not be reached; a namespace that fails is logged and left. A project paused or resumed
    while Temporal answered is put again, so of two syncs at once the last to write never leaves the older state.
    """
    wanted = await wanted_schedules(session, project)
    wanted = {name: schedules for name, schedules in wanted.items() if name not in skip}
    await session.commit()  # no transaction stays open while Temporal answers
    done = ScheduleSync()
    while wanted:
        for name, schedules in wanted.items():
            try:
                await put_schedules(await connect_temporal(temporal, project_namespace(name)), schedules, done)
            except HTTPException as exc:
                log.warning("schedule_sync_skipped", error=str(exc.detail))
                return None
            except RPCError as exc:
                log.warning("schedule_sync_project_skipped", project=name, error=str(exc))
        wanted = _switched(wanted, await paused_projects(session))
        await session.commit()
    if done.created or done.updated or done.deleted:
        log.info("schedules_synced", created=done.created, updated=done.updated, deleted=done.deleted)
    return done


async def follow_pause(state: State, project: str) -> None:
    """Pause or unpause the project's Schedules as it now is, after a pause or a resume (a background task)."""
    async with state.sessions() as session:
        await sync_schedules(session, state.temporal, project)
