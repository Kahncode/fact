"""
Resolve notifications once what they asked for no longer applies (`docs/spec/05-domain-model.md`).

The API resolves them where it records the event, whoever caused it, so a workflow never has to:

- `gate_waiting`: its gate step finished (answered in fact or on the task), or its run ended.
- `prs_ready`: the run's change set is `merged` or `closed`, recorded by its workflow or, once the run ended, by the
  task sync's pull requests phase (`fact.api.sync.pull_requests`).
- `usage_wait`: its run runs again (resumed), or ended `stopped`.
- `run_failed` and `usage_wait`: a later run of the same task was created.

Each only stamps `resolved_at` on notifications not resolved yet, so a repeat keeps the first time, and each fires on
the change (a run or gate step becoming finished), not on a state recorded again. A person may resolve or unresolve
one by hand (`POST /notifications/{id}/resolve|unresolve`); only a new event after an Undo resolves it again.
"""

from fact.api.events import ChangeType, changed
from fact.core.enums import ChangeSetState, NotificationKind, OutputKind, RunOutcome, RunStatus, StepKind, StepStatus
from fact.core.models import Notification, Run, Step, utcnow
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.ext.asyncio import AsyncSession

ENDED_CHANGE_SET = (ChangeSetState.MERGED, ChangeSetState.CLOSED)
TASK_RUN_KINDS = (NotificationKind.RUN_FAILED, NotificationKind.USAGE_WAIT)


async def _resolve(session: AsyncSession, *where: ColumnElement[bool]) -> None:
    query = update(Notification).where(Notification.resolved_at.is_(None), *where).values(resolved_at=utcnow())
    query = query.returning(Notification.id, Notification.project_id, Notification.run_id)
    rows = await session.execute(query.execution_options(synchronize_session=False))
    for notification_id, project_id, run_id in rows:
        changed(session, ChangeType.NOTIFICATION, [notification_id], project_id, run_id)


async def gate_step_changed(session: AsyncSession, step: Step, was: str) -> None:
    """Resolve the `gate_waiting` (key `<run id>:gate:<gate id>`) of a gate step that just finished."""
    gate_id = (step.outputs or {}).get("gate_id")
    if step.kind != StepKind.GATE or step.status != StepStatus.FINISHED or was == StepStatus.FINISHED or not gate_id:
        return
    await _resolve(
        session,
        Notification.kind == NotificationKind.GATE_WAITING,
        Notification.dedupe_key == f"{step.run_id}:gate:{gate_id}",
    )


async def run_changed(session: AsyncSession, run: Run, was: str) -> None:
    """Resolve a resumed run's `usage_wait`; an ended run's gates; a stopped run's waits and failures."""
    if run.status == RunStatus.RUNNING and was == RunStatus.WAITING:
        await _resolve(session, Notification.run_id == run.id, Notification.kind == NotificationKind.USAGE_WAIT)
    if run.status != RunStatus.FINISHED or was == RunStatus.FINISHED:  # recorded again: nothing new happened
        return
    kinds: tuple[str, ...] = (NotificationKind.GATE_WAITING,)
    if run.outcome == RunOutcome.STOPPED:
        kinds += TASK_RUN_KINDS
    await _resolve(session, Notification.run_id == run.id, Notification.kind.in_(kinds))


async def run_created(session: AsyncSession, run: Run) -> None:
    """Resolve the failures and usage waits of the task's earlier runs: a later run started."""
    earlier = select(Run.id).where(Run.project_id == run.project_id, Run.task_key == run.task_key, Run.id != run.id)
    await _resolve(session, Notification.run_id.in_(earlier), Notification.kind.in_(TASK_RUN_KINDS))


async def output_recorded(session: AsyncSession, run_id: str, kind: str, state: str | None) -> None:
    """Resolve the run's `prs_ready` once its change set's PRs all merged or closed."""
    if kind == OutputKind.CHANGE_SET and state in ENDED_CHANGE_SET:
        await _resolve(session, Notification.run_id == run_id, Notification.kind == NotificationKind.PRS_READY)
