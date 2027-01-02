"""
Record a run whose workflow Temporal no longer has as `stopped`, reason `lost`, and start its task again once.

The factory database is the record and Temporal is derived from it (`docs/spec/operations.md`, Backup and recovery): a
run still open in the database whose workflow Temporal answers *not found* for (Temporal lost or restored older, or a
workflow past retention) will never end by itself. `fact.api.foreman.closed_runs` calls `record_lost` for it, once it is
over `GRACE` old: the run is recorded `stopped` at the pass's time (its slot freed, its running steps closed), and a
`LostRun` row says so. Its task is not held, and is started again as an upgrade restarts one (`fact.cli.restarts`): a
restart (`start_task` with `restart_of`), the factory's start, held by a pause and the budget, with its dependencies
overridden. The failure cap counts nothing (a `stopped` run is no failure, and ends the count). Before the start, the lost run gets a handoff note naming it and saying
its work is on the task branch (the older stopped run's note, if any, below it): the new run's agent sessions read it
in their task block (`latest_handoff`).

Not started again:

- a planning run: it ends as an idle stop does, its draft kept (`latest_draft`) in Chats, where a message resumes it;
- a dry run (a benchmark's, a scoring run): a restart is a live run, which may push and open a PR. A benchmark's fill
  runs what its point still misses (a lost run is none of its repetitions, `fact.api.benchmark_points`), and the runs
  a scoring run was given keep waiting;
- a task the start refuses: closed or dropped meanwhile (the refusal is the row's `note`);
- a run that was itself a lost run's restart (`LostRun.restart_run_id`): its task is held as a stopped run's is
  (`hold_stopped`), so nothing loops.

The caller fires `run_ended` afterwards, so the scheduler never takes the task before its restart does.
"""

from datetime import datetime

from fact.api.run_start import latest_handoff
from fact.api.run_totals import lock_run
from fact.api.start_task import RunStart, start_task
from fact.api.stopped_run import hold_stopped, record_stopped
from fact.core.db import roll_back
from fact.core.enums import RunStatus, RunTrigger
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.recovery_models import LostRun
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

LOST = "lost"
LOST_HEADING = "## Handoff from a lost run"
PLANNING = "a planning run: the draft is kept, and a message resumes it"
DRY = "a dry run: never started again, as a restart is a live run"


async def record_lost(state: State, session: AsyncSession, run: Run, now: datetime) -> bool:
    """
    Record the open `run` `stopped` (reason `lost`) at `now`, then start its task again unless it may not be.

    False when the run ended meanwhile (its own end got through): nothing is recorded.
    """
    restart_of = await session.scalar(select(LostRun.run_id).where(LostRun.restart_run_id == run.id))
    hold_error = ""
    if restart_of is not None:  # before its end frees the task, and before the lock: it calls GitHub
        reason = f"{LOST}: Temporal no longer has the run's workflow, and it was the restart of lost run {restart_of}"
        hold_error = await hold_stopped(state.settings, session, run, reason)
    await lock_run(session, run.id)
    await session.refresh(run)
    if run.status == RunStatus.FINISHED:
        await session.commit()
        return False
    planning = run.trigger == RunTrigger.PLAN
    kept = PLANNING if planning else DRY if run.dry else None  # why this run is never restarted
    restarts = kept is None and restart_of is None
    # before the stop: the lost run is still open, so this is the note of a stopped run before it
    older = await latest_handoff(session, run.project_id, run.task_key) if restarts else None
    await record_stopped(session, run, now)
    if restarts:
        before = await session.scalar(select(Run.handoff_note).where(Run.id == older)) if older else None
        run.handoff_note = _note(run, before)
    lost = LostRun(run_id=run.id, lost_at=now, note=kept)
    session.add(lost)
    await session.commit()  # recorded before the start, which may roll its own writes back
    if restart_of is not None:
        lost.note = f"the restart of lost run {restart_of}: the task is held"
    elif restarts:
        lost.restart_run_id, lost.note = await _restart(state, session, run, lost)
    await session.commit()
    log.info(
        "run_lost",
        run_id=run.id,
        workflow_id=run.workflow_id,
        task_key=run.task_key,
        restart_run_id=lost.restart_run_id,
        note=lost.note,
        hold_error=hold_error,
    )
    return True


async def _restart(state: State, session: AsyncSession, run: Run, lost: LostRun) -> tuple[str | None, str | None]:
    """Restart the run's task; return the new run's id, or None and why the start refused it."""
    project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
    body = RunStart(task_key=run.task_key, project=project, override_deps=True, restart_of=run.id)
    try:
        started = await start_task(state, body, session)  # routed again, trigger `restart`
    except HTTPException as exc:
        await roll_back(session, run, lost)
        detail = exc.detail.get("message", str(exc.detail)) if isinstance(exc.detail, dict) else str(exc.detail)
        return None, f"not started again: {detail}"
    await session.refresh(run)  # a start rolls back too, when another takes its workflow id first
    return started.run_id, None


def _note(run: Run, older: str | None) -> str:
    """Write the note the lost run leaves its restart: what happened, where its work is, and the note before it."""
    lines = [
        LOST_HEADING,
        "",
        (
            f"A previous run of {run.task_key} (`{run.id}`) was lost: Temporal no longer had its workflow (its"
            " database was restored or lost), so fact recorded it stopped and started this run in its place."
        ),
        (
            "Its work is on the task branch: your workspace starts from it, with every commit that run pushed (each"
            " step that writes pushes the branch at its end), unfinished or broken ones included; what it had not"
            " pushed is gone. Check `git log` before you start, build on the work that is good rather than rewriting"
            " it, and finish the task."
        ),
    ]
    if older is not None:
        lines.extend(["", "The stopped run before it left this note:", "", older])
    return "\n".join(lines).rstrip() + "\n"
