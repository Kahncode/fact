"""
Record the end of each run the database still shows open whose Temporal workflow already closed.

`Run.record` is best effort: a run whose `record_run_finished` failed ends in Temporal but stays `queued`, `running`
or `waiting` in the database, holding its pool's slot. Once per pass of its project, before its pools are filled, each such run started
more than `GRACE` ago is described in Temporal, in its project's namespace; a closed workflow is recorded:

- completed: `finished` with the outcome, `end` and outputs of its `RunResult`, `ended_at` its close time;
- failed, terminated, timed out or canceled: `stopped`, its task held, as a forced stop records a workflow gone from
  Temporal (`fact.api.stopped_run`);
- not found (Temporal lost or restored older, or past retention): `stopped`, reason `lost`, and its task started again
  once (`fact.api.foreman.lost_runs`).

Any other error describing it (Temporal unreachable, a refusal, a timeout) leaves the run as it is.

Each recorded end fires `run_ended`, which holds a failure-capped issue and fills the slot. What the run missed on its
way out (task write-backs) is not retried.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fact.api import analytics_runs
from fact.api.foreman.lost_runs import record_lost
from fact.api.notification_resolve import run_changed
from fact.api.planning_sessions import session_run_ended
from fact.api.run_outputs import outside_repositories, save_output
from fact.api.run_schemas import OutputIn
from fact.api.run_totals import close_running_steps, lock_run
from fact.api.scheduler import run_ended
from fact.api.slots import clear
from fact.api.stopped_run import hold_and_stop
from fact.api.temporal import connect_temporal, run_client
from fact.core.enums import OPEN_RUN_STATUSES, RunStatus
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.types import RunResult
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.client import WorkflowExecutionDescription, WorkflowExecutionStatus, WorkflowHandle
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)

GRACE = timedelta(minutes=5)  # a run younger than this may not have reached Temporal (or recorded its end) yet
ENDED_BADLY = frozenset(
    {
        WorkflowExecutionStatus.FAILED,
        WorkflowExecutionStatus.TERMINATED,
        WorkflowExecutionStatus.TIMED_OUT,
        WorkflowExecutionStatus.CANCELED,
    }
)


async def record_closed_runs(state: State, project: str) -> list[str]:
    """Record every open run of `project` whose workflow closed (module docstring); return their workflow ids."""
    async with state.sessions() as session:
        now = datetime.now(UTC)
        cutoff = now - GRACE
        query = (
            select(Run.id)
            .join(Project, Project.id == Run.project_id)
            .where(Project.name == project)
            .where(Run.status.in_(OPEN_RUN_STATUSES), Run.created_at < cutoff)
            .where(Run.waiting_start.is_(None))  # not started yet: Temporal has no workflow of it
            .order_by(Run.created_at)
        )
        run_ids = list((await session.scalars(query)).all())
    if not run_ids:
        return []
    try:
        await connect_temporal(state.temporal)  # reachable at all: else nothing is known of any run
    except HTTPException as exc:
        log.warning("closed_runs_skipped", error=exc.detail)
        return []
    recorded: list[str] = []
    for run_id in run_ids:
        try:
            ended = await _reconcile(state, run_id, now)
        except Exception:  # one run's failure must not stop the others, nor the pass
            log.exception("run_reconcile_failed", run_id=run_id)
            continue
        if ended is not None:
            recorded.append(ended.workflow_id)
            if ended.project is not None:
                await run_ended(state, ended.project, ended.task_key)
    return recorded


@dataclass(frozen=True)
class _Ended:
    workflow_id: str
    task_key: str
    project: str | None  # None: its project is no longer registered, so there is no pool to fill


async def _reconcile(state: State, run_id: str, now: datetime) -> _Ended | None:
    """Record the run's end if its workflow closed or is gone; what ended, or None when it is still open (or unknown)."""
    async with state.sessions() as session:
        run = await session.get(Run, run_id)
        if run is None or run.status not in OPEN_RUN_STATUSES:
            return None
        client = await run_client(state.temporal, session, run)  # its project's namespace
        handle = client.get_workflow_handle(run.workflow_id, result_type=RunResult)
        try:
            described = await handle.describe()
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:  # unreachable, refused, timed out: nothing is known
                log.warning("run_reconcile_describe_failed", run_id=run.id, workflow_id=run.workflow_id, error=str(exc))
                return None
            if not await record_lost(state, session, run, now):
                return None
        else:
            if not await _record_closed(state, session, handle, run, described):
                return None
        project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
        return _Ended(run.workflow_id, run.task_key, project)


async def _record_closed(
    state: State, session: AsyncSession, handle: WorkflowHandle, run: Run, described: WorkflowExecutionDescription
) -> bool:
    """Record the end of a run whose workflow closed; False while it is still open, or if it ended meanwhile."""
    status = described.status
    if status == WorkflowExecutionStatus.COMPLETED:
        result = await handle.result()
        if not await _record_finished(session, run, result, _closed_at(described)):
            return False
        log.info(
            "run_reconciled",
            run_id=run.id,
            workflow_id=run.workflow_id,
            temporal_status=status.name,
            outcome=str(result.outcome),
            outputs=[o.key for o in result.outputs],
            ended_at=run.ended_at.isoformat() if run.ended_at else None,
        )
        return True
    if status not in ENDED_BADLY:
        return False
    note = f"workflow {status.name.lower()} in Temporal"
    hold_error = await hold_and_stop(state.settings, session, run, _closed_at(described), note)
    log.info(
        "run_reconciled",
        run_id=run.id,
        workflow_id=run.workflow_id,
        temporal_status=status.name,
        outcome=str(run.outcome),
        hold_error=hold_error,
    )
    return True


async def _record_finished(session: AsyncSession, run: Run, result: RunResult, ended_at: datetime) -> bool:
    """Record the outputs, then the run `finished` with the result's outcome; False if it ended meanwhile."""
    for output in result.outputs:
        body = OutputIn(**output.model_dump(exclude={"key"}))
        if outside := await outside_repositories(session, run, body):  # refused, as the run's own record of it is
            log.warning("change_set_outside_project", run_id=run.id, repos=outside)
            continue
        await save_output(session, run.id, output.key, body)
        await session.refresh(run)  # the same output recorded at the same moment rolls back
    await lock_run(session, run.id)
    await session.refresh(run)
    if run.status not in OPEN_RUN_STATUSES:  # its own `record_run_finished` got through meanwhile
        await session.commit()
        return False
    was = run.status
    run.status = RunStatus.FINISHED
    run.outcome = result.outcome
    run.end = result.end.model_dump(mode="json") if result.end else None
    run.ended_at = ended_at
    clear(run)  # its slot goes to the pool's next start
    await close_running_steps(session, run)
    await run_changed(session, run, was)
    await session_run_ended(session, run, was)
    await analytics_runs.run_ended(session, run, was)
    await session.commit()
    return True


def _closed_at(described: WorkflowExecutionDescription) -> datetime:
    return described.close_time or datetime.now(UTC)
