"""
Record a run whose workflow Temporal no longer has as `stopped`, reason `lost`, and start its task again once.

The factory database is the record and Temporal is derived from it (`docs/spec/19-cloud.md`, Backup and recovery): a
run still open in the database whose workflow Temporal answers *not found* for (Temporal lost or restored older, or a
workflow past retention) will never end by itself. `fact.api.sync.closed_runs` calls `record_lost` for it, once it is
over `GRACE` old: the run is recorded `stopped` at the pass's time (its slot freed, its running steps closed), and a
`LostRun` row says so. Its task is not held, and is started again as an upgrade restarts one (`fact.cli.restarts`): a
manual start (`start_task`) with its dependencies overridden, so the failure cap counts nothing (a `stopped` run is no
failure, and a person's start ends the count). Before the start, the lost run gets a handoff note naming it and saying
its work is on the task branch (the older stopped run's note, if any, below it): the new run's agent sessions read it
in their task block (`latest_handoff`).

Not started again:

- a planning run: it ends as an idle stop does, its draft kept for Resume planning (`latest_draft`), with one
  `draft_saved`;
- a task the start refuses: closed or dropped meanwhile (the refusal is the row's `note`);
- a run that was itself a lost run's restart (`LostRun.restart_run_id`): its task is held as a stopped run's is
  (`hold_stopped`), so nothing loops.

The caller fires `run_ended` afterwards, so the scheduler never takes the task before its restart does.
"""

import asyncio
from datetime import datetime

from fact.api.routers.run_start import RunStart, start_task
from fact.api.run_start import latest_handoff
from fact.api.run_totals import lock_run
from fact.api.stopped_run import hold_stopped, record_stopped
from fact.core.artifacts import ArtifactStore, handoff_key
from fact.core.enums import DEFAULT_SEVERITY, NotificationType, RunStatus, RunTrigger
from fact.core.logging import get_logger
from fact.core.models import Notification, Project, Run
from fact.core.recovery_models import LostRun
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

LOST = "lost"
LOST_HEADING = "## Handoff from a lost run"
DRAFT_SAVED_TITLE = "Draft plan saved"  # as an idle stop titles it (`fact.sdk.interactive_drafts`)
PLANNING = "a planning run: its draft is kept for Resume planning"
DRAFT_TEXT = (
    "Temporal no longer had this planning run's workflow, so it stopped. The draft is saved: Resume planning picks it"
    " up where it stopped, and Discard draft deletes it."
)


async def record_lost(state: State, session: AsyncSession, run: Run, now: datetime) -> bool:
    """
    Record the open `run` `stopped` (reason `lost`) at `now`, then start its task again unless it may not be.

    False when the run ended meanwhile (its own end got through): nothing is recorded.
    """
    await lock_run(session, run.id)
    await session.refresh(run)
    if run.status == RunStatus.FINISHED:
        await session.commit()
        return False
    restart_of = await session.scalar(select(LostRun.run_id).where(LostRun.restart_run_id == run.id))
    planning = run.trigger == RunTrigger.PLAN
    restarts = not planning and restart_of is None
    store: ArtifactStore = state.artifacts
    # before the stop: the lost run is still open, so this is the note of a stopped run before it
    older = await latest_handoff(session, store, run.project_id, run.task_key) if restarts else None
    await record_stopped(session, run, now)
    lost = LostRun(run_id=run.id, lost_at=now, note=PLANNING if planning else None)
    session.add(lost)
    if planning:
        await _draft_saved(session, run)
    await session.commit()  # recorded before the start, which may roll its own writes back
    hold_error = ""
    if restart_of is not None:
        reason = f"{LOST}: Temporal no longer has its workflow, and it was the restart of lost run {restart_of}"
        hold_error = await hold_stopped(state.settings, session, run, reason)
        lost.note = f"the restart of lost run {restart_of}: its task is held"
    elif restarts:
        await asyncio.to_thread(store.put_bytes, handoff_key(run.id), _note(store, run, older).encode())
        lost.restart_run_id, lost.note = await _restart(state, session, run)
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


async def _restart(state: State, session: AsyncSession, run: Run) -> tuple[str | None, str | None]:
    """Start the run's task again as a manual start; return the new run's id, or None and why the start refused it."""
    project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
    body = RunStart(task_key=run.task_key, project=project, override_deps=True)
    try:
        started = await start_task(state, body, session, restart=True)  # routed again, trigger `restart`
    except HTTPException as exc:
        await session.rollback()
        detail = exc.detail.get("message", str(exc.detail)) if isinstance(exc.detail, dict) else str(exc.detail)
        return None, f"not started again: {detail}"
    return started.run_id, None


def _note(store: ArtifactStore, run: Run, older: str | None) -> str:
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
        with store.open(older) as f:
            lines.extend(["", "The stopped run before it left this note:", "", f.read().decode(errors="replace")])
    return "\n".join(lines).rstrip() + "\n"


async def _draft_saved(session: AsyncSession, run: Run) -> None:
    """Add the planning run's one `draft_saved`, as an idle stop sends it (the same key: never a second one)."""
    key = f"{run.id}:{NotificationType.DRAFT_SAVED}"
    if await session.scalar(select(Notification.id).where(Notification.dedupe_key == key)) is not None:
        return
    session.add(
        Notification(
            run_id=run.id,
            project_id=run.project_id,
            task_key=run.task_key,
            notification_type=NotificationType.DRAFT_SAVED,
            severity=DEFAULT_SEVERITY[NotificationType.DRAFT_SAVED],
            title=f"{DRAFT_SAVED_TITLE}: {run.task_key}"[:300],
            body=DRAFT_TEXT,
            dedupe_key=key,
        )
    )
