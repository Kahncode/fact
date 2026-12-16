"""
Notifications: what a person should look at, such as a run waiting at a gate.

Creating one is idempotent on `dedupe_key`: a repeat for the same run state (an activity retry, a replayed step)
returns the notification that already exists, unchanged, with 200 instead of 201. Its severity is its notification type's default
(`DEFAULT_SEVERITY`) unless the sender gives one; it is addressed to its run's project, else to the `project` named, and
is about its run's task unless the sender names another (`task_key`: the task a `task_filed` says was filed).

The inbox is one list filtered by scope (project, resolved, notification type, severity, unread), paginated, carrying the count of
every notification matching its filters, for its badge. Read and resolved are separate: the API resolves a
notification once what it asked for no longer applies (`fact.api.notification_resolve`), never because someone asked
it to. The one resolution a caller asks for is the control worker's of a refusal it sent, once what refused it passes:
`POST /refusals/resolve`, the service's only, for `error` notifications keyed as refusals and nothing else.
"""

from datetime import datetime
from typing import Annotated

from fact.api.auth import RUNNER, SERVICE
from fact.api.auth.policy import runner, service
from fact.api.auth.scope import refuse_pool_token, require_run_notification
from fact.api.deps import get_session
from fact.api.human_needs import ItemNeed, human_needs
from fact.api.notification_resolve import key_prefix, notification_created, resolve
from fact.core.enums import DEFAULT_SEVERITY, GateCard, HumanNeed, NotificationSeverity, NotificationType
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project, Run
from fact.core.refusals import REFUSAL_PREFIXES, VERSION_REFUSED, Refusal, RefusalClass, is_factory_problem
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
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
    refusal: Refusal | None = None  # a refused version's class, worker, machine, pool, home SHA, sandbox, file, line
    # what it needs from a person: an action (Done) or an instruction (an answer, a reschedule) (`fact.api.human_needs`)
    human_need: HumanNeed | None = None
    approve_label: str | None = None  # a gate's own names for its two buttons, where its workflow gave them
    decline_label: str | None = None
    card: GateCard | None = None  # an onboarding gate's own card (`review`, `connect`); None for any other
    subject: str | None = None  # the project an onboarding gate is about: its onboarding view


async def _out(session: AsyncSession, *items: Notification) -> list[NotificationOut]:
    """Show the notifications as the API does, each with its task key (its own, else its run's)."""
    run_ids = {n.run_id for n in items if n.run_id and not n.task_key}
    rows = await session.execute(select(Run.id, Run.task_key).where(Run.id.in_(run_ids)))
    keys = dict(rows.all())
    needs = await human_needs(session, items)
    return [
        NotificationOut.model_validate(n).model_copy(
            update={"task_key": n.task_key or keys.get(n.run_id or ""), **needs.get(n.id, ItemNeed())._asdict()}
        )
        for n in items
    ]


async def _by_key(session: AsyncSession, key: str) -> Notification | None:
    return await session.scalar(select(Notification).where(Notification.dedupe_key == key))


async def _addressed(session: AsyncSession, body: NotificationCreate) -> tuple[int | None, str | None]:
    """Return the project and task the notification is about: its run's, else the `project` named and no task."""
    if body.run_id is not None:
        if (run := await session.get(Run, body.run_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {body.run_id}")
        return run.project_id, run.task_key
    if body.project is None:
        return None, None
    if (project_id := await session.scalar(select(Project.id).where(Project.name == body.project))) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {body.project}")
    return project_id, None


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
    await notification_created(session, notification)
    try:
        await session.commit()
    except IntegrityError:  # another request with the same key got there first
        await session.rollback()
        existing = await _by_key(session, body.dedupe_key)
        if existing is None:
            raise
        if request is not None:
            require_run_notification(request, existing.run_id)
        response.status_code = status.HTTP_200_OK
        return (await _out(session, existing))[0]
    return (await _out(session, notification))[0]


class RefusalResolve(BaseModel):
    """The refusals to resolve: the one keyed `dedupe_key`, or every one of `project` (`version_refused:<project>:`)."""

    dedupe_key: str | None = Field(default=None, min_length=1, max_length=300)
    project: str | None = Field(default=None, min_length=1, pattern=r"^[^:]+$")

    @model_validator(mode="after")
    def _one(self) -> RefusalResolve:
        if (self.dedupe_key is None) == (self.project is None):
            msg = "give exactly one of dedupe_key and project"
            raise ValueError(msg)
        return self


@router.post("/refusals/resolve", dependencies=[SERVICE, service()], status_code=status.HTTP_204_NO_CONTENT)
async def resolve_refusals(body: RefusalResolve, session: Session) -> Response:
    """
    Resolve the control worker's refusals once what refused them passes: by key, or every one of a project's versions.

    Only `error` notifications keyed as refusals (`version_refused:`, `machine_refused:`, `factory_refused:`); any other
    key is 400, and a notification of another type under such a key stays as it is.
    """
    if body.project is not None:
        match = key_prefix(f"{VERSION_REFUSED}{body.project}:")
    else:
        key = body.dedupe_key or ""
        if not key.startswith(REFUSAL_PREFIXES):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"only a refusal resolves here: {', '.join(REFUSAL_PREFIXES)}"
            )
        match = Notification.dedupe_key == key
    await resolve(session, Notification.notification_type == NotificationType.ERROR, match)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
