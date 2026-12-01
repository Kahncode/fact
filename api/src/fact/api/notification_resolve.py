"""
Resolve notifications once what they asked for no longer applies (`docs/spec/05-domain-model.md`).

The API resolves them where it records the event, whoever caused it, so a workflow never has to:

- `gate_waiting`: its gate step finished (answered in fact or on the task), or its run ended.
- `prs_ready`: the run's change set is `merged` or `closed`, recorded by its workflow or, once the run ended, by the
  task sync's pull requests phase (`fact.api.sync.pull_requests`); or a review answered it: a `wait_for_review` gate
  step of the run finished (approved, changes requested, a PR merged or closed). A round asking for review again sends
  its own (`fact.sdk.change_set_flow`, one ask per review round).
- `usage_wait`: its run runs again (resumed), or ended `stopped`.
- `run_failed`, `usage_wait` and `task_held`: a later run of the same task was created (Run now releases a hold).
- `task_held` (its runs', and the run-less one of a task held outside fact, `fact.api.held_notifications`): the task
  lost its hold in the task mirror (`fact:needs-human` removed, or the issue closed), as a hydrate or the task sync
  wrote it (`fact.api.mirror.store.upsert`); a run-less one also once one of the task's runs sends its own.
- `run_finished`, `step_notice`, `run_failed` and `usage_wait` (`INFORMATIONAL_KINDS`): read
  (`POST /notifications/{id}/read`), as they ask nothing; the rules above clear one never read.
- `error` (a version the worker refused, keyed `version_refused:<project>:...`): the worker resolves the project's
  once a version of it loads (`fact.worker.refusals`, those without a project included), and a newer refusal of the
  project resolves its older ones as it is created (`notification_created`). A factory problem
  (`machine_refused:...`, `factory_refused:...`, no project; `fact.core.refusals`) is resolved by the worker that sent
  it once the same cause passes (a runner through `POST /runner/notifications/resolve`), and sent again later it is
  back in the inbox (`fact.api.routers.notifications`).

The task sync's sweep (`fact.api.notification_sweep`) catches, from state alone, what an event missed.

Each only stamps `resolved_at` on notifications not resolved yet, so a repeat keeps the first time, and each fires on
the change (a run or gate step becoming finished), not on a state recorded again. The UI never resolves one by hand:
what asks for a person leaves the inbox only once it is done. `POST /notifications/{id}/resolve|unresolve` stay for
API clients and the worker.
"""

from fact.api.events import ChangeType, changed
from fact.core.activity_contract import WAIT_FOR_REVIEW
from fact.core.enums import (
    INFORMATIONAL_KINDS,
    ChangeSetState,
    NotificationKind,
    OutputKind,
    RunOutcome,
    RunStatus,
    StepKind,
    StepStatus,
)
from fact.core.models import Notification, Run, Step, utcnow
from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

ENDED_CHANGE_SET = (ChangeSetState.MERGED, ChangeSetState.CLOSED)
TASK_RUN_KINDS = (NotificationKind.RUN_FAILED, NotificationKind.USAGE_WAIT)
RELEASED_BY_A_NEW_RUN = (*TASK_RUN_KINDS, NotificationKind.TASK_HELD)
REFUSAL_PREFIX = "version_refused:"


async def resolve(session: AsyncSession, *where: ColumnElement[bool]) -> int:
    """Stamp `resolved_at` on the unresolved notifications matching `where`; return how many."""
    query = update(Notification).where(Notification.resolved_at.is_(None), *where).values(resolved_at=utcnow())
    query = query.returning(Notification.id, Notification.project_id, Notification.run_id)
    found = (await session.execute(query.execution_options(synchronize_session=False))).all()
    for notification_id, project_id, run_id in found:
        changed(session, ChangeType.NOTIFICATION, [notification_id], project_id, run_id)
    return len(found)


def of_task(task_key: str) -> ColumnElement[bool]:
    """Notifications about the task: its own key, or one of its runs'."""
    runs = select(Run.id).where(func.lower(Run.task_key) == task_key.lower())
    return or_(func.lower(Notification.task_key) == task_key.lower(), Notification.run_id.in_(runs))


def _key_prefix(prefix: str) -> ColumnElement[bool]:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return Notification.dedupe_key.like(f"{escaped}%", escape="\\")


async def notification_created(session: AsyncSession, notification: Notification) -> None:
    """
    Resolve what a new notification makes moot.

    A project's newer refusal resolves its older ones (`version_refused:<project>:`); a run's `task_held` resolves its
    task's run-less one.
    """
    key, kind = notification.dedupe_key, notification.kind
    if kind == NotificationKind.ERROR and key.startswith(REFUSAL_PREFIX):
        project = key.removeprefix(REFUSAL_PREFIX).split(":", 1)[0]
        older = _key_prefix(f"{REFUSAL_PREFIX}{project}:")
        await resolve(session, Notification.kind == NotificationKind.ERROR, older, Notification.dedupe_key != key)
    elif kind == NotificationKind.TASK_HELD and notification.run_id is not None and notification.task_key:
        await resolve(
            session,
            Notification.kind == NotificationKind.TASK_HELD,
            Notification.run_id.is_(None),
            func.lower(Notification.task_key) == notification.task_key.lower(),
        )


async def gate_step_changed(session: AsyncSession, step: Step, was: str) -> None:
    """
    Resolve what a gate step that just finished answered.

    Its `gate_waiting` (key `<run id>:gate:<gate id>`), and for a `wait_for_review` step the run's `prs_ready`.
    """
    if step.kind != StepKind.GATE or step.status != StepStatus.FINISHED or was == StepStatus.FINISHED:
        return
    if step.stage_id == WAIT_FOR_REVIEW:
        await resolve(session, Notification.run_id == step.run_id, Notification.kind == NotificationKind.PRS_READY)
    gate_id = (step.outputs or {}).get("gate_id")
    if not gate_id:
        return
    await resolve(
        session,
        Notification.kind == NotificationKind.GATE_WAITING,
        Notification.dedupe_key == f"{step.run_id}:gate:{gate_id}",
    )


async def run_changed(session: AsyncSession, run: Run, was: str) -> None:
    """Resolve a resumed run's `usage_wait`; an ended run's gates; a stopped run's waits and failures."""
    if run.status == RunStatus.RUNNING and was == RunStatus.WAITING:
        await resolve(session, Notification.run_id == run.id, Notification.kind == NotificationKind.USAGE_WAIT)
    if run.status != RunStatus.FINISHED or was == RunStatus.FINISHED:  # recorded again: nothing new happened
        return
    kinds: tuple[str, ...] = (NotificationKind.GATE_WAITING,)
    if run.outcome == RunOutcome.STOPPED:
        kinds += TASK_RUN_KINDS
    await resolve(session, Notification.run_id == run.id, Notification.kind.in_(kinds))


async def run_created(session: AsyncSession, run: Run) -> None:
    """Resolve the failures, usage waits and holds of the task's earlier runs, and its run-less hold: a run started."""
    earlier = select(Run.id).where(Run.project_id == run.project_id, Run.task_key == run.task_key, Run.id != run.id)
    run_less = and_(Notification.run_id.is_(None), func.lower(Notification.task_key) == run.task_key.lower())
    about = or_(Notification.run_id.in_(earlier), run_less)
    await resolve(session, about, Notification.kind.in_(RELEASED_BY_A_NEW_RUN))


async def task_released(session: AsyncSession, task_key: str) -> None:
    """Resolve the task's `task_held`, its runs' and its own: the hold was released on the task."""
    await resolve(session, of_task(task_key), Notification.kind == NotificationKind.TASK_HELD)


def read_resolves(notification: Notification) -> bool:
    """Whether reading the notification resolves it: it only informs (`INFORMATIONAL_KINDS`)."""
    return notification.kind in INFORMATIONAL_KINDS


async def output_recorded(session: AsyncSession, run_id: str, kind: str, state: str | None) -> None:
    """Resolve the run's `prs_ready` once its change set's PRs all merged or closed."""
    if kind == OutputKind.CHANGE_SET and state in ENDED_CHANGE_SET:
        await resolve(session, Notification.run_id == run_id, Notification.kind == NotificationKind.PRS_READY)
