"""
Record a run whose workflow no worker will end as `stopped`, and hold its task as a stopped run's `report_end` does.

A forced stop (`fact.api.routers.human`) does it after terminating the workflow; the task sync does it for a run whose
workflow closed in Temporal without recording its end (`fact.api.sync.closed_runs`).
"""

from datetime import datetime

from fact.api.drafts import draft_run_ended
from fact.api.failure_cap import held_key
from fact.api.notification_resolve import run_changed
from fact.api.projects import ref_of
from fact.api.run_start import temporal_link
from fact.api.run_totals import close_running_steps
from fact.api.slots import clear
from fact.api.task_ref import TaskReadError
from fact.api.task_sources import key_source
from fact.core.activity_contract import ReportStatusInput
from fact.core.enums import DEFAULT_SEVERITY, NotificationType, RunOutcome, RunStatus
from fact.core.holds import HELD_ENDS, held_text, held_title
from fact.core.logging import get_logger
from fact.core.models import Notification, Project, Run
from fact.core.project_config import ConfigError
from fact.core.settings import Settings
from fact.core.tasks.events import report
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

FORCED = "forced"


async def record_stopped(settings: Settings, session: AsyncSession, run: Run, ended_at: datetime) -> None:
    """
    Record the run `stopped` at `ended_at`, give its slot back and add its `task_held`, then commit.

    As `PATCH /runs/{id}` does for a finished run, the steps left `running` end `failed_error`: no worker will.
    """
    was = run.status
    run.status = RunStatus.FINISHED
    run.outcome = RunOutcome.STOPPED
    run.ended_at = ended_at
    clear(run)  # its slot goes to the pool's next start
    await close_running_steps(session, run)
    await run_changed(session, run, was)
    await draft_run_ended(session, run, was)
    await _notify_held(session, run, temporal_link(settings, run.workflow_id))
    await session.commit()


async def _notify_held(session: AsyncSession, run: Run, link: str) -> None:
    """Add the one `task_held` notification a stopped run's `report_end` sends, unless the workflow already did."""
    reason = HELD_ENDS["stopped"]
    key = held_key(run.id)
    if await session.scalar(select(Notification.id).where(Notification.dedupe_key == key)) is not None:
        return
    session.add(
        Notification(
            run_id=run.id,
            project_id=run.project_id,
            task_key=run.task_key,
            notification_type=NotificationType.TASK_HELD,
            severity=DEFAULT_SEVERITY[NotificationType.TASK_HELD],
            title=held_title(run.task_key, reason)[:300],
            body=held_text(run.task_key, reason),
            link=link,
            dedupe_key=key,
        )
    )


async def hold_stopped(settings: Settings, session: AsyncSession, run: Run, note: str) -> str:
    """Report the `stopped` end to the task's source, as the workflow's `report_status` would; the error, or ""."""
    project = await session.get(Project, run.project_id)
    if project is None:
        return f"project of run {run.workflow_id} is not registered"
    ref = ref_of(project)
    detail = f"{FORCED}: {note}" if note else FORCED
    spec = ReportStatusInput(
        run_id=run.id,
        project=ref.name,
        task_key=run.task_key,
        event="stopped",
        run_url=temporal_link(settings, run.workflow_id),
        detail=detail,
    )
    try:
        async with key_source(settings, session, ref, run.task_key) as source:
            if source is None:
                return f"project {ref.name} names no task source: there is no tracker to hold the task in"
            await report(source, spec)
        await session.commit()  # an internal task's label is written on its mirror row
    except (ConfigError, TaskReadError) as exc:
        log.warning("run_force_stop_hold_failed", run_id=run.id, error=str(exc))
        return str(exc)
    return ""
