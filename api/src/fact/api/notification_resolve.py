"""
Resolve notifications once what they asked for no longer applies (`docs/spec/glossary.md`).

The API resolves them where it records the event, whoever caused it, so a workflow never has to:

- `gate_waiting`: its gate step finished (answered in fact or on the task), or its run ended other than `failed`. A failed
  run's is the task's open question (`fact.api.failed_questions`): it resolves once answered, or as a `task_held` does.
- `prs_ready`: the run's change set is `merged` or `closed`, recorded by its workflow or, once the run ended, by the
  task sync's pull requests phase (`fact.api.sync.pull_requests`); or a review answered it: a `wait_for_review` gate
  step of the run finished on an approval, a change request, a PR merged or closed (`answers_review`, from the
  step's `details.review_event_types`). A Comment review's reply-only round leaves it open: the PRs still wait for a
  review. A round asking for review again sends its own (`fact.sdk.change_set_flow`, one ask per review round).
- `deployment_approval`: `fact.api.deployment_resolve`, and its run ended or its change set merged or closed.
- `run_failed`: its run ended `stopped`.
- `run_failed`, `task_held` and a failed run's `gate_waiting`: a later run of the same task was created, but for a
  planning run: a chat never releases a hold (`docs/spec/planning-sessions.md`, Starting), so its start resolves
  neither, only its `task_filed` and `chat_open`.
- `chat_open` (`fact.api.chat_open_notifications`): a message recorded in a run of the task (`message_recorded`), a
  run of it created, its planning run committed (`run_changed`) or its draft discarded (`draft_resolved`); the task no
  longer ready, or its chat no longer open, by the sweep (`fact.api.chat_open_notifications.resolve_settled`).
- `task_held` (its runs', and the run-less one of a task held outside fact, `fact.api.held_notifications`): the task
  lost its hold in the task mirror (`fact:needs-human` removed, or the issue closed), as a hydrate or the task sync
  wrote it (`fact.api.mirror_writes.save`); a run-less one also once one of the task's runs sends its own.
- `task_filed` (a task a run nobody watches filed, `notifications.task_key` the new task's; `fact.api.filed_notifications`):
  the task was triaged: its mirror row turned `fact:ready`, or closed, or a run of it was created.
- `step_notice`, `run_failed`, `secret_scrubbed`, `task_filed` and `budget_warning`
  (`INFORMATIONAL_NOTIFICATION_TYPES`): read
  (`POST /notifications/{id}/read`), as they ask nothing; the rules above clear one never read.
- `error` (a version the worker refused, keyed `version_refused:<project>:...`): the worker resolves the project's
  once a version of it loads (`fact.worker.refusals` through `POST /runner/refusals/resolve`), and a newer refusal of the
  project resolves its older ones as it is created (`notification_created`). A factory problem
  (`machine_refused:...`, `factory_refused:...`, no project; `fact.core.refusals`) is resolved by the worker that sent
  it once the same cause passes (`POST /runner/refusals/resolve`, `POST /runner/notifications/resolve`), and sent again later it is back in the inbox
  (`fact.api.routers.notifications`). A runner's `machine` refusal addressed to a project of its pool is a
  `runner_problem` keyed `machine_refused:<project>:<machine id>:<cause>`, resolved with the runner's own key.
- a project's problems kept from state (`fact.api.project_problem_items.KEPT_PREFIXES`), by
  `fact.api.project_problem_inbox`, resolved once their cause passes (a task sync pass, or the event that clears it: a
  runner connecting, a resume, a default branch's checks passing). Those of its runners also once the project falls
  quiet with its last run's end (`fell_quiet`): no pass comes, and its runners rightly stop serving it.

The task sync's sweep (`fact.api.notification_sweep`) catches, from state alone, what an event missed.

Each only stamps `resolved_at` on notifications not resolved yet, so a repeat keeps the first time, and each fires on
the change (a run or gate step becoming finished), not on a state recorded again. Nothing resolves one by hand, the
UI or any other client: what asks for a person leaves the inbox only once it is done. The only resolutions a caller
asks for are a runner's of the refusals it sent (`POST /runner/refusals/resolve`, its projects' versions;
`POST /runner/notifications/resolve`, its own machine's).
"""

from fact.api.analytics_tasks import Resolution, inbox_items_resolved
from fact.api.deployment_resolve import ended_by, moved_past, older_of
from fact.api.events import ChangeType, changed
from fact.api.failed_questions import of_failed_run, of_gate
from fact.api.project_problem_items import RUNNER_HELD
from fact.api.push_checks import check_now
from fact.api.quiet import is_quiet
from fact.core.activity_contract import WAIT_FOR_REVIEW
from fact.core.enums import (
    INFORMATIONAL_NOTIFICATION_TYPES,
    ChangeSetState,
    NotificationType,
    OutputType,
    RunOutcome,
    RunStatus,
    RunTrigger,
    StepExecutor,
    StepStatus,
)
from fact.core.gate_details import gate_details
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project, Run, Step
from fact.core.review_inputs import ANSWERING_REVIEW_EVENTS
from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

ENDED_CHANGE_SET = (ChangeSetState.MERGED, ChangeSetState.CLOSED)
OPEN_PRS_TYPES = (NotificationType.PRS_READY, NotificationType.DEPLOYMENT_APPROVAL)  # they ask about open PRs
RELEASED_BY_A_NEW_RUN = (NotificationType.RUN_FAILED, NotificationType.TASK_HELD)
REFUSAL_PREFIX = "version_refused:"


async def resolve(session: AsyncSession, *where: ColumnElement[bool], how: Resolution = Resolution.BY_ITSELF) -> int:
    """
    Stamp `resolved_at` on the unresolved notifications matching `where`; return how many.

    Each is an `inbox_item_resolved` resolved `how` (`fact.api.analytics_tasks`), with no person: what resolves one is
    an event, not a person's click.
    """
    query = update(Notification).where(Notification.resolved_at.is_(None), *where).values(resolved_at=utcnow())
    query = query.returning(
        Notification.id,
        Notification.project_id,
        Notification.run_id,
        Notification.notification_type,
        Notification.created_at,
    )
    found = (await session.execute(query.execution_options(synchronize_session=False))).all()
    for notification_id, project_id, run_id, _, _ in found:
        changed(session, ChangeType.NOTIFICATION, [notification_id], project_id, run_id)
    check_now(session, {project_id for _, project_id, _, _, _ in found})  # its people's devices count one less
    inbox_items_resolved(session, ((p, t, at) for _, p, _, t, at in found), how)
    return len(found)


def of_task(task_key: str) -> ColumnElement[bool]:
    """Notifications about the task: its own key, or one of its runs'."""
    runs = select(Run.id).where(func.lower(Run.task_key) == task_key.lower())
    return or_(func.lower(Notification.task_key) == task_key.lower(), Notification.run_id.in_(runs))


def key_prefix(prefix: str) -> ColumnElement[bool]:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return Notification.dedupe_key.like(f"{escaped}%", escape="\\")


async def notification_created(session: AsyncSession, notification: Notification) -> None:
    """
    Resolve what a new notification makes moot.

    A project's newer refusal resolves its older ones (`version_refused:<project>:`); a run's `task_held` resolves its
    task's run-less one.

    A run's newer `deployment_approval` for a PR resolves that PR's older ones.
    """
    key, notification_type = notification.dedupe_key, notification.notification_type
    if notification_type == NotificationType.DEPLOYMENT_APPROVAL and (older := older_of(notification)):
        await resolve(session, *older)
        return
    if notification_type == NotificationType.ERROR and key.startswith(REFUSAL_PREFIX):
        project = key.removeprefix(REFUSAL_PREFIX).split(":", 1)[0]
        older = key_prefix(f"{REFUSAL_PREFIX}{project}:")
        await resolve(
            session, Notification.notification_type == NotificationType.ERROR, older, Notification.dedupe_key != key
        )
    elif notification_type == NotificationType.TASK_HELD and notification.run_id is not None and notification.task_key:
        await resolve(
            session,
            Notification.notification_type == NotificationType.TASK_HELD,
            Notification.run_id.is_(None),
            func.lower(Notification.task_key) == notification.task_key.lower(),
        )


def answers_review(step: Step) -> bool:
    """Whether a finished `wait_for_review` step answered the run's review request: not a Comment review alone."""
    return any(event in ANSWERING_REVIEW_EVENTS for event in gate_details(step.outputs).review_event_types)


async def gate_step_changed(session: AsyncSession, step: Step, was: str) -> None:
    """
    Resolve what a gate step that just finished answered.

    Its `gate_waiting` (key `<run id>:gate:<gate id>`), and for a `wait_for_review` step a review answered
    (`answers_review`) the run's `prs_ready`. A `wait_for_review` step opened or finished resolves the deployment
    approvals it moved past or ended.
    """
    if step.executor != StepExecutor.GATE:
        return
    if step.stage_id == WAIT_FOR_REVIEW and step.status != was:
        moved = moved_past(step) if step.status == StepStatus.WAITING else None
        ended = ended_by(step) if step.status == StepStatus.FINISHED else None
        if where := moved or ended:
            await resolve(session, *where)
    if step.status != StepStatus.FINISHED or was == StepStatus.FINISHED:
        return
    if step.stage_id == WAIT_FOR_REVIEW and answers_review(step):
        await resolve(
            session,
            Notification.run_id == step.run_id,
            Notification.notification_type == NotificationType.PRS_READY,
            how=Resolution.ANSWERED,
        )
    gate_id = (step.outputs or {}).get("gate_id")
    if not gate_id:
        return
    await resolve(
        session,
        of_gate(step.run_id, gate_id),
        how=Resolution.ANSWERED,
    )


async def run_changed(session: AsyncSession, run: Run, was: str) -> None:
    """
    Resolve an ended run's gates, but a failed one's (its question outlives it); a stopped run's failure; a committed planning run's `chat_open`.

    And the problems of its project's runners when it was the last one open of a paused project (`fell_quiet`).
    """
    if run.status != RunStatus.FINISHED or was == RunStatus.FINISHED:  # recorded again: nothing new happened
        return
    notification_types: tuple[str, ...] = (NotificationType.DEPLOYMENT_APPROVAL,)
    if run.outcome != RunOutcome.FAILED:
        notification_types += (NotificationType.GATE_WAITING,)
    if run.outcome == RunOutcome.STOPPED:
        notification_types += (NotificationType.RUN_FAILED,)
    await resolve(session, Notification.run_id == run.id, Notification.notification_type.in_(notification_types))
    if run.trigger == RunTrigger.PLAN and run.outcome == RunOutcome.SUCCEEDED:  # the chat committed: it is settled
        await resolve(
            session,
            Notification.notification_type == NotificationType.CHAT_OPEN,
            func.lower(Notification.task_key) == run.task_key.lower(),
        )
    await fell_quiet(session, run.project_id)


async def fell_quiet(session: AsyncSession, project_id: int) -> None:
    """Resolve the problems of the project's runners if it is quiet (`fact.api.quiet`), as it is once its last run ended."""
    if await session.scalar(select(Project.id).where(Project.id == project_id, is_quiet())) is None:
        return
    held = Notification.dedupe_key.startswith(RUNNER_HELD, autoescape=True)
    of_pools = Notification.notification_type.in_((NotificationType.NO_RUNNER, NotificationType.SIGN_INS_DIFFER))
    of_runners = or_(of_pools, held)
    await resolve(session, Notification.project_id == project_id, of_runners)


async def run_created(session: AsyncSession, run: Run) -> None:
    """
    Resolve what a run starting answers.

    The failures, holds and open questions of the task's earlier runs and its run-less hold, but for a planning run, which releases
    no hold; the `task_filed` about it (a task a run filed was triaged once it runs, Plan included), and its
    `chat_open` (a message resumed the chat, or the task started).
    """
    earlier = select(Run.id).where(Run.project_id == run.project_id, Run.task_key == run.task_key, Run.id != run.id)
    run_less = and_(Notification.run_id.is_(None), func.lower(Notification.task_key) == run.task_key.lower())
    about = or_(Notification.run_id.in_(earlier), run_less)
    if run.trigger != RunTrigger.PLAN:
        await resolve(session, about, or_(Notification.notification_type.in_(RELEASED_BY_A_NEW_RUN), of_failed_run()))
    await resolve(
        session,
        Notification.notification_type.in_((NotificationType.TASK_FILED, NotificationType.CHAT_OPEN)),
        func.lower(Notification.task_key) == run.task_key.lower(),
    )


async def draft_resolved(session: AsyncSession, task_key: str) -> None:
    """Resolve the task's `chat_open`: its draft was discarded."""
    await resolve(session, of_task(task_key), Notification.notification_type == NotificationType.CHAT_OPEN)


async def message_recorded(session: AsyncSession, task_key: str) -> None:
    """Resolve the task's `chat_open`: someone wrote in its chat."""
    await resolve(
        session,
        Notification.notification_type == NotificationType.CHAT_OPEN,
        func.lower(Notification.task_key) == task_key.lower(),
    )


async def task_released(session: AsyncSession, task_key: str) -> None:
    """Resolve the task's `task_held`, its runs' and its own, and its failed run's question: its hold was released."""
    held = Notification.notification_type == NotificationType.TASK_HELD
    await resolve(session, of_task(task_key), or_(held, of_failed_run()))


def read_resolves(notification: Notification) -> bool:
    """Whether reading the notification resolves it: it only informs (`INFORMATIONAL_NOTIFICATION_TYPES`)."""
    return notification.notification_type in INFORMATIONAL_NOTIFICATION_TYPES


async def output_recorded(session: AsyncSession, run_id: str, output_type: str, state: str | None) -> None:
    """Resolve the run's `prs_ready` and `deployment_approval` once its change set's PRs all merged or closed."""
    if output_type == OutputType.CHANGE_SET and state in ENDED_CHANGE_SET:
        await resolve(session, Notification.run_id == run_id, Notification.notification_type.in_(OPEN_PRS_TYPES))
