"""
Notifications: what a person should look at, such as a run waiting at a gate.

Creating one is idempotent on `dedupe_key`: a repeat for the same run state (an activity retry, a replayed step)
returns the notification that already exists, unchanged, with 200 instead of 201. Its severity is its notification type's default
(`DEFAULT_SEVERITY`) unless the sender gives one; it is addressed to its run's project, else to the `project` named, and
is about its run's task unless the sender names another (`task_key`: the task a `task_filed` says was filed).

The inbox is one list filtered by scope (project, resolved, notification type, severity, unread), paginated, carrying the count of
every notification matching its filters, for its badge. Read and resolved are separate: the API resolves a
notification once what it asked for no longer applies (`fact.api.notification_resolve`), never because someone asked
it to. The one resolution a caller asks for is a runner's of a refusal it sent, once what refused it passes
(`fact.api.routers.runner_refusals`).
"""

from datetime import datetime
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import refuse_pool_token, require_run_notification
from fact.api.deps import get_session
from fact.api.human_needs import ItemNeed, gate_id_of, human_needs
from fact.api.lookups import project_id_or_404, run_or_404
from fact.api.notification_resolve import notification_created
from fact.core.chat_questions import ChatQuestionOption
from fact.core.enums import (
    DEFAULT_SEVERITY,
    INFORMATIONAL_NOTIFICATION_TYPES,
    HumanNeed,
    NotificationSeverity,
    NotificationType,
)
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Run
from fact.core.notices import NotificationChat, NotificationIcon
from fact.core.refusals import Refusal, RefusalClass, is_factory_problem
from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


class NotificationCreate(BaseModel):
    run_id: str | None = None
    notification_type: NotificationType
    severity: NotificationSeverity | None = None  # None: the notification type's default
    project: str | None = None  # the project it is about when it has no run; a run's is its run's project
    title: str = Field(min_length=1, max_length=300)
    body: str = ""
    link: str | None = None
    dedupe_key: str = Field(min_length=1, max_length=300)
    refusal: Refusal | None = None  # a refused version's: whose problem it is (`fact.core.refusals`)
    task_key: str | None = None  # the task it is about when not its run's (a task the run filed, `task_filed`)
    held_reason: str | None = None  # a `task_held`'s: why its task is held
    review_reasons: list[str] | None = None  # a `prs_ready`'s: why its PRs need a review
    step_id: str | None = Field(default=None, max_length=32)  # a `secret_scrubbed`'s: the step that posted or pushed
    icon: NotificationIcon | None = None  # a `step_notice`'s: the icon its workflow chose
    chat: NotificationChat | None = None  # a `step_notice`'s: the chat it offers to start

    @model_validator(mode="after")
    def _only_a_notice_chooses(self) -> NotificationCreate:
        if self.notification_type != NotificationType.STEP_NOTICE and (self.icon or self.chat):
            msg = "only a `step_notice` takes an `icon` or a `chat`"
            raise ValueError(msg)
        return self


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: str | None
    project_id: int | None
    notification_type: str
    severity: str
    title: str
    body: str
    link: str | None
    created_at: datetime
    read_at: datetime | None
    resolved_at: datetime | None
    dedupe_key: str
    task_key: str | None = None  # the task it is about, which the inbox groups by: its own, else its run's
    gate_id: str | None = None  # a `gate_waiting`'s gate
    held_reason: str | None = None  # a `task_held`'s: why its task is held; None when its sender gave none
    review_reasons: list[str] | None = None  # a `prs_ready`'s: why its PRs need a review; None when none was given
    step_id: str | None = None  # a `secret_scrubbed`'s: the step its run link opens; None: the latest
    icon: str | None = None  # a `step_notice`'s: the icon its workflow chose; None: its severity's
    chat: NotificationChat | None = None  # a `step_notice`'s: the planning chat its button starts
    refusal: Refusal | None = None  # a refused version's class, worker, machine, pool, home SHA, sandbox, file, line
    # what it needs from a person: an action (Done) or an instruction (an answer, a reschedule) (`fact.api.human_needs`)
    human_need: HumanNeed | None = None
    approve_label: str | None = None  # a gate's own names for its two buttons, where its workflow gave them
    decline_label: str | None = None
    options: list[ChatQuestionOption] | None = None  # the answers a gate's question offers; None when it is open

    @computed_field
    @property
    def informs(self) -> bool:
        """Whether it only informs (`INFORMATIONAL_NOTIFICATION_TYPES`): it asks nothing, and reading it resolves it."""
        return self.notification_type in INFORMATIONAL_NOTIFICATION_TYPES


async def _out(session: AsyncSession, *items: Notification) -> list[NotificationOut]:
    """Show the notifications as the API does, each with its task key (its own, else its run's)."""
    run_ids = {n.run_id for n in items if n.run_id and not n.task_key}
    rows = await session.execute(select(Run.id, Run.task_key).where(Run.id.in_(run_ids)))
    keys = dict(rows.all())
    needs = await human_needs(session, items)
    return [
        NotificationOut.model_validate(n).model_copy(
            update={
                "task_key": n.task_key or keys.get(n.run_id or ""),
                "gate_id": gate_id_of(n),
                **needs.get(n.id, ItemNeed())._asdict(),
            }
        )
        for n in items
    ]


async def _by_key(session: AsyncSession, key: str) -> Notification | None:
    return await session.scalar(select(Notification).where(Notification.dedupe_key == key))


async def _addressed(session: AsyncSession, body: NotificationCreate) -> tuple[int | None, str | None]:
    """Return the project and task the notification is about: its run's, else the `project` named and no task."""
    if body.run_id is not None:
        run = await run_or_404(session, body.run_id)
        return run.project_id, run.task_key
    if body.project is None:
        return None, None
    return await project_id_or_404(session, body.project), None


async def _reopened(session: AsyncSession, existing: Notification, body: NotificationCreate) -> Notification:
    """
    Put a factory problem (or an `access` refusal) sent again after it was resolved back in the inbox, as sent now.

    Its key is where and why (`fact.core.refusals`), so the same cause coming back reuses it. Any other repeat changes
    nothing.
    """
    access = body.refusal is not None and body.refusal.refusal_class == RefusalClass.ACCESS
    if existing.resolved_at is None or not (is_factory_problem(existing.dedupe_key) or access):
        return existing
    existing.title, existing.body, existing.resolved_at, existing.read_at = body.title, body.body, None, None
    existing.refusal = body.refusal.model_dump(mode="json") if body.refusal is not None else None
    existing.created_at = utcnow()
    await session.commit()
    return existing


@router.post(
    "/notifications",
    dependencies=[RUNNER, runner(run=True), Depends(refuse_pool_token)],
    status_code=status.HTTP_201_CREATED,
)
async def create_notification(
    body: NotificationCreate, request: Request, response: Response, session: Session
) -> NotificationOut:
    """
    Record a notification, once per `dedupe_key`.

    A repeat returns the one recorded (200), a factory problem's reopened when it was resolved. A run token records
    only its own run's, and a pool token none (`require_run_notification`).
    """
    require_run_notification(request, body.run_id)
    return await record_notification(body, response, session, request)


async def record_notification(
    body: NotificationCreate, response: Response, session: AsyncSession, request: Request | None = None
) -> NotificationOut:
    """Record a notification once per key; `request`: whose run token may only see its own run's under a key."""
    if (existing := await _by_key(session, body.dedupe_key)) is not None:
        if request is not None:
            require_run_notification(request, existing.run_id)
        response.status_code = status.HTTP_200_OK
        return (await _out(session, await _reopened(session, existing, body)))[0]
    project_id, task_key = await _addressed(session, body)
    notification = Notification(
        **body.model_dump(exclude={"severity", "project", "refusal", "task_key"}),
        refusal=body.refusal.model_dump(mode="json") if body.refusal is not None else None,
        severity=body.severity or DEFAULT_SEVERITY[body.notification_type],
        project_id=project_id,
        task_key=body.task_key or task_key,
    )
    session.add(notification)
    try:
        await session.flush()  # before any other query; no savepoint: its release would publish the hints early
    except IntegrityError:  # another request with the same key got there first
        await session.rollback()
        existing = await _by_key(session, body.dedupe_key)
        if existing is None:
            raise
        if request is not None:
            require_run_notification(request, existing.run_id)
        response.status_code = status.HTTP_200_OK
        return (await _out(session, existing))[0]
    await notification_created(session, notification)
    await session.commit()
    return (await _out(session, notification))[0]
