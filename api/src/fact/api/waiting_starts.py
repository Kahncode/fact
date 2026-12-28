"""
A person's start waiting for a runner to serve its project, quiet (`fact.api.quiet`) or not served again since.

A quiet project's runners do not serve it, and a task that names no workflow needs one to run the project's `route`
hook. So the run is reserved at once (`wait`), `queued`, with what its start asked in `runs.waiting_start`: it is
open, so the project is no longer quiet and its runners pick it up again. It has no workflow in Temporal yet and holds
no slot. `start_next` completes it once the project is served (`fact.api.start_waiting`): the start finds the task
again, routes it and fills this same row (`fill`), which waits again when Temporal refuses it (`put_back`). Its instructions are the task's pending ones until then.
"""

from typing import TYPE_CHECKING, Any

from fact.api.events import ChangeType, changed
from fact.api.notification_resolve import fell_quiet
from fact.api.pool_loads import record_grant
from fact.api.run_start import FoundTask, run_experiments
from fact.api.run_start_checks import refuse_start
from fact.api.run_start_rows import _reserve
from fact.api.slots import clear
from fact.core.db import changed_rows
from fact.core.enums import NotificationSeverity, NotificationType, RunOutcome, RunStatus
from fact.core.experiments import dump
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import MirroredTask, Notification, Project, Run
from fact.core.notification_titles import task_name
from fact.core.settings import Settings
from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, null, select, update
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from fact.api.start_placement import Placement

log = get_logger(__name__)


class WaitingStart(BaseModel):
    """What the start asked, as `runs.waiting_start` keeps it; who started it, its variant and its kept pool are on the row."""

    override_deps: bool = False
    handoff: bool = True

    def stored(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


async def waiting_runs(session: AsyncSession, project: str) -> list[Run]:
    """Return the project's runs waiting to start, the oldest first."""
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.status == RunStatus.QUEUED, Run.waiting_start.is_not(None))
        .order_by(Run.created_at, Run.id)
    )
    return list(await session.scalars(query))


async def wait(  # noqa: PLR0913 - the start's facts
    settings: Settings,
    session: AsyncSession,
    found: FoundTask,
    asked: WaitingStart,
    *,
    user: int | None,
    author: str,
    instructions: str,
) -> Run:
    """Reserve the run of a person's start in a quiet project; 409 for a task with an active run."""
    await refuse_start(settings, session, found, scheduled=False)
    await session.commit()  # the reads end here: `_reserve` takes the task's lock first
    run = await _reserve(
        session,
        found,
        "",
        scheduled=False,
        plan=False,
        restart=False,
        user=user,
        waiting_start=asked.stored(),
        author=author,
        instructions=instructions,
    )
    log.info("start_waits_for_runner", run_id=run.id, workflow_id=run.workflow_id, project=found.ref.name)
    return run


async def fill(session: AsyncSession, run_id: str, found: FoundTask, wf_type: str, placed: Placement) -> Run:
    """
    Make the waiting run the one its start begins now, where it is `placed`, and commit; 409 when it no longer waits (stopped).

    One `placed` to wait asks for a slot: no pool has its harnesses, or the one pool it keeps to takes none now.

    `created_at` becomes the start's: the foreman leaves a run alone while it may not have reached Temporal yet
    (`fact.api.foreman.closed_runs.GRACE`).
    """
    now = utcnow()
    filled = await changed_rows(
        session,
        update(Run)
        .where(Run.id == run_id, Run.status == RunStatus.QUEUED, Run.waiting_start.is_not(None))
        .values(
            workflow_type=wf_type,
            complexity=found.check.task.complexity,
            experiments=dump(run_experiments(found, run_id)),
            created_at=now,
            pool=None if placed.waits else placed.pool.name,
            holds_slot=not placed.waits,
            wants_slot_at=now if placed.waits else None,
            waiting_start=null(),
        )
        .execution_options(synchronize_session=False),
    )
    if not filled:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, f"{found.check.task.key} no longer waits to start")
    if not placed.waits:
        await record_grant(session, placed.pool.name, now)
    run = await session.get_one(Run, run_id, populate_existing=True)
    changed(session, ChangeType.RUN, [run.id], run.project_id)
    await session.commit()
    return run


async def was_asked(session: AsyncSession, run_id: str) -> bool:
    """Whether Temporal was asked to start the waiting run before (`put_back`): its workflow may exist already."""
    return bool(await session.scalar(select(Run.workflow_type).where(Run.id == run_id)))


async def put_back(session: AsyncSession, run: Run, asked: WaitingStart) -> None:
    """Have the run wait again, holding no slot: Temporal did not take its start, so the next `start_next` tries it."""
    clear(run)
    run.waiting_start = asked.stored()
    await session.commit()


def reached(run: Run) -> None:
    """Have a run its workflow reports on wait no more: the start `put_back` took for refused did reach Temporal."""
    if run.waiting_start is not None:
        run.waiting_start, run.holds_slot = None, run.wants_slot_at is None


async def give_up(session: AsyncSession, run_id: str, why: str) -> None:
    """
    End a waiting run its start refused for good (its task closed since, its `route` failing), and tell its person.

    It never ran, so as any start that never reached Temporal it has no end time and counts toward no failure cap.
    """
    run = await session.get(Run, run_id, populate_existing=True)
    if run is None or run.status != RunStatus.QUEUED or run.waiting_start is None:
        return
    run.status, run.outcome = RunStatus.FINISHED, RunOutcome.FAILED
    await fell_quiet(session, run.project_id)
    same_task = func.lower(MirroredTask.key) == func.lower(run.task_key)
    title = await session.scalar(select(MirroredTask.title).where(same_task).limit(1))
    session.add(
        Notification(
            run_id=run.id,
            project_id=run.project_id,
            task_key=run.task_key,
            notification_type=NotificationType.RUN_FAILED,
            severity=NotificationSeverity.ERROR,
            title=f"{task_name(run.task_key, title)} did not start",
            body=why,
            dedupe_key=f"{NotificationType.RUN_FAILED}:{run.id}",
        )
    )
    await session.commit()
