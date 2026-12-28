"""
Record a run whose workflow no worker will end as `stopped`, and hold its task as a stopped run's `report_end` does.

The hold comes first (`hold_and_stop`), as in the workflow's own end (`LifecycleSteps.end_run`): recording the end frees
the task, and a scheduler pass must find it held already.

A forced stop (`force_stop`) does it after terminating the workflow; the foreman does it for a run whose
workflow closed in Temporal without recording its end (`fact.api.foreman.closed_runs`). No workflow code runs at such an
end, so the run leaves no handoff note, and the task's next run gets none (`fact.api.run_start.latest_handoff`).
A planning run's stop holds nothing: its draft stays and its task hears nothing, as the workflow's own lifecycle does
(`LifecycleSteps._planning_stop`, `docs/spec/planning-sessions.md` Drafts). Nor does a dry run's, which tells its task
nothing however it ends (`LifecycleSteps.end_run`): it is never restarted, so nothing would release the hold.
"""

from datetime import UTC, datetime

from fact.api import analytics_runs
from fact.api.human_touches import Touched, touch
from fact.api.notification_resolve import run_changed
from fact.api.planning_sessions import session_run_ended
from fact.api.projects import ref_of
from fact.api.run_totals import close_running_steps
from fact.api.slots import clear
from fact.api.task_ref import TaskReadError
from fact.api.task_sources import key_source
from fact.api.temporal import rpc_error
from fact.core.activity_inputs import ReportStatusInput
from fact.core.config_files import ConfigError
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.run_links import run_link
from fact.core.settings import Settings
from fact.core.tasks.events import report
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowHandle
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)

FORCED = "forced"


class Stopped(Touched):
    hold_error: str = ""  # a forced stop: why the task's hold could not be applied; empty once it is


async def force_stop(settings: Settings, session: AsyncSession, run: Run, handle: WorkflowHandle, note: str) -> Stopped:
    """Terminate the workflow, hold its task as a stopped run does, then record the run `stopped` (reason `forced`)."""
    try:
        await handle.terminate(reason=note or FORCED)
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:  # already gone from Temporal (ended, terminated by hand): record it
            raise rpc_error(run, exc) from exc
        log.info("run_force_stop_not_in_temporal", run_id=run.id, error=str(exc))
    hold_error = await hold_and_stop(settings, session, run, datetime.now(UTC), note)
    log.info("run_stopped", run_id=run.id, reason=FORCED, note=note)
    touched = await touch(session, run)
    return Stopped(**touched.model_dump(), hold_error=hold_error)


async def hold_and_stop(settings: Settings, session: AsyncSession, run: Run, ended_at: datetime, note: str) -> str:
    """Hold the run's task (`hold_stopped`), then record the run `stopped` even if that failed; the hold's error, or ""."""
    hold_error = await hold_stopped(settings, session, run, note)
    await record_stopped(session, run, ended_at)
    return hold_error


async def record_stopped(session: AsyncSession, run: Run, ended_at: datetime) -> None:
    """
    Record the run `stopped` at `ended_at` and give its slot back, then commit. It sends no `task_held`: a person ended it.

    As `PATCH /runs/{id}` does for a finished run, the steps left `running` end `failed_error`: no worker will.
    """
    was = run.status
    run.status = RunStatus.FINISHED
    run.outcome = RunOutcome.STOPPED
    run.ended_at = ended_at
    clear(run)  # its slot goes to the pool's next start
    await close_running_steps(session, run)
    await run_changed(session, run, was)
    await session_run_ended(session, run, was)
    await analytics_runs.run_ended(session, run, was)
    await session.commit()


async def hold_stopped(settings: Settings, session: AsyncSession, run: Run, note: str) -> str:
    """
    Report the `stopped` end to the task's source, as the workflow's `report_status` would; the error, or "".

    A planning run and a dry run report nothing (module docstring).
    """
    if run.trigger == RunTrigger.PLAN or run.dry:
        return ""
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
        run_url=run_link(settings, ref.name, run.id),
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
