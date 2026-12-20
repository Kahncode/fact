"""
Each scheduled task's Temporal Schedule, kept in step with its mirror row (`scheduled-tasks.md`, Scheduled tasks).

The file is the only source and the Temporal Schedule a derived copy: once the task sync, or a read outside it
(`fact.api.schedule_reads`), has upserted and deleted the scheduled tasks' rows (`fact.api.sync.schedules`), `sync_schedules` makes Temporal hold one Schedule per row,
`fact-schedule-<project>-<name>`, firing on the row's cron in UTC by starting `fire_schedule` with the task's key on the
factory queue. A missing one is created, one whose cron, key or format changed is updated (its note says all three, so a
Schedule already in step costs one describe; `SCHEDULE_FORMAT` goes up with any change to the action or spec built
here, so existing Schedules take it at the next pass), and every `fact-schedule-*` Schedule without a row is deleted: a file gone or
disabled, a renamed one, or one a failed pass left behind. Temporal out of reach changes nothing; the next pass catches
up. The API never fires anything itself (`docs/spec/scheduling.md`, No timers in the API).
"""

from dataclasses import dataclass, field

from fact.api.temporal import TemporalConnection, connect_temporal
from fact.core.activity_contract import FACTORY_QUEUE, FIRE_SCHEDULE
from fact.core.logging import get_logger
from fact.core.schedule_config import TEMPORAL_SCHEDULE_PREFIX, temporal_schedule_id
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.base import INTERNAL_PREFIX
from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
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

SCHEDULE_FORMAT = 1  # raise it with any change to what `Wanted.schedule` builds: every Schedule is then rewritten


@dataclass(frozen=True)
class Wanted:
    """The Temporal Schedule one scheduled task's row asks for."""

    schedule_id: str
    key: str
    cron: str

    @property
    def note(self) -> str:
        """What the Schedule says it is: compared to tell whether it is in step."""
        return f"{self.key} at {self.cron!r} (UTC), format {SCHEDULE_FORMAT}"

    def schedule(self) -> Schedule:
        return Schedule(
            action=ScheduleActionStartWorkflow(
                FIRE_SCHEDULE, self.key, id=f"fire-{self.schedule_id}", task_queue=FACTORY_QUEUE
            ),
            spec=ScheduleSpec(cron_expressions=[self.cron], time_zone_name="UTC"),
            state=ScheduleState(note=self.note),
        )


@dataclass
class ScheduleSync:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)


async def wanted_schedules(session: AsyncSession) -> dict[str, Wanted]:
    """Return the Schedule each scheduled task's row asks for, by Schedule id."""
    query = (
        select(MirroredTask)
        .where(
            MirroredTask.key.startswith(INTERNAL_PREFIX),
            MirroredTask.cron.is_not(None),
            MirroredTask.project.is_not(None),
            or_(MirroredTask.state.is_(None), MirroredTask.state != "closed"),  # a row kept closed has no Schedule
        )
        .order_by(MirroredTask.key)
    )  # a collision always keeps the same one
    wanted: dict[str, Wanted] = {}
    for row in await session.scalars(query):
        if row.project is None or row.cron is None:  # the query's: for the type checker
            continue
        name = row.key[len(INTERNAL_PREFIX) + len(row.project) + 1 :]
        schedule_id = temporal_schedule_id(row.project, name)
        if (other := wanted.get(schedule_id)) is not None:  # `a` + `b-c` and `a-b` + `c`: the id cannot tell them apart
            log.error("schedule_id_collision", schedule_id=schedule_id, kept=other.key, skipped=row.key)
            continue
        wanted[schedule_id] = Wanted(schedule_id, row.key, row.cron)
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
    if described.schedule.state.note == wanted.note:
        return

    def replace(_: ScheduleUpdateInput) -> ScheduleUpdate:
        return ScheduleUpdate(schedule=wanted.schedule())

    await handle.update(replace)
    done.updated.append(wanted.schedule_id)


async def _delete(client: Client, schedule_id: str, done: ScheduleSync) -> None:
    try:
        await client.get_schedule_handle(schedule_id).delete()
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:  # listed but gone since (the list lags behind)
            raise
        return
    done.deleted.append(schedule_id)


async def put_schedules(client: Client, wanted: dict[str, Wanted]) -> ScheduleSync:
    """Create or update each wanted Schedule and delete every other `fact-schedule-*` one; a failure skips that one."""
    done = ScheduleSync()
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
    return done


async def sync_schedules(session: AsyncSession, temporal: TemporalConnection) -> ScheduleSync | None:
    """Bring Temporal's Schedules in step with the scheduled tasks' rows; None when Temporal could not be reached."""
    wanted = await wanted_schedules(session)
    await session.commit()  # no transaction stays open while Temporal answers
    try:
        done = await put_schedules(await connect_temporal(temporal), wanted)
    except (HTTPException, RPCError) as exc:
        log.warning("schedule_sync_skipped", error=str(getattr(exc, "detail", exc)))
        return None
    if done.created or done.updated or done.deleted:
        log.info("schedules_synced", created=done.created, updated=done.updated, deleted=done.deleted)
    return done
