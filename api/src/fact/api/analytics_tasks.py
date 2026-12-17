"""
The product events of people's work (`fact.api.analytics`): projects, the Inbox, tasks and chats.

Each is captured in the transaction that records the fact, the person who acted as its person (none for what resolved
by itself) and the project as its group.
"""

from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum
from typing import Any

from fact.api import analytics
from fact.api.analytics import AnalyticsEvent
from fact.api.analytics_runs import seconds_between
from fact.core.audit_models import AuditEntry
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, RunOutputRow
from fact.core.onboarding import OnboardingChoices
from fact.core.run_output_keys import PROPOSAL_KEY
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

MESSAGE_ACTION = "session.message"  # the audit action of a person's message in a chat (`routers.interactive`)


class Resolution(StrEnum):
    """How an Inbox item left the Inbox (`inbox_item_resolved`'s `how`)."""

    ANSWERED = "answered"  # what it asked was answered: its gate, or the review its PRs waited for
    READ = "read"  # it only informed, and a person read it
    BY_ITSELF = "by_itself"  # what it asked about no longer applies: a run ended or started, a hold released, ...


def project_registered(session: AsyncSession, project: Project, person: int | None, choices: OnboardingChoices) -> None:
    """Capture `project_registered`: New project's choices."""
    properties = {"task_source": choices.task_source, "runner_pool": choices.runner_pool}
    analytics.capture(
        session, AnalyticsEvent.PROJECT_REGISTERED, person=person, project=project.id, properties=properties
    )


async def project_activated(session: AsyncSession, project: Project, choices: dict[str, Any] | None) -> None:
    """Capture `project_activated`: the choices it was registered with, and the time since; its registrant as person."""
    if not analytics.enabled():
        return
    registrant = await session.scalar(
        select(AuditEntry.actor)
        .where(AuditEntry.action == "project.create", AuditEntry.project_id == project.id)
        .order_by(AuditEntry.id)
        .limit(1)
    )
    choices = choices or {}
    properties = {
        "task_source": choices.get("task_source"),
        "runner_pool": choices.get("runner_pool"),
        "seconds_since_registered": seconds_between(project.created_at, utcnow()),
    }
    analytics.capture(
        session, AnalyticsEvent.PROJECT_ACTIVATED, person=registrant, project=project.id, properties=properties
    )


def inbox_items_resolved(
    session: AsyncSession,
    items: Iterable[tuple[int | None, str, datetime | None]],
    how: Resolution,
    person: int | None = None,
) -> None:
    """Capture one `inbox_item_resolved` per item resolved, each `(project id, notification type, created at)`."""
    now = utcnow()
    for project_id, notification_type, created_at in items:
        properties = {
            "notification_type": notification_type,
            "how": how,
            "seconds_open": seconds_between(created_at, now),
        }
        analytics.capture(
            session, AnalyticsEvent.INBOX_ITEM_RESOLVED, person=person, project=project_id, properties=properties
        )


async def task_event(
    session: AsyncSession, analytics_event: AnalyticsEvent, project: str, key: str, person: int | None
) -> None:
    """Capture a task's `task_marked_ready`, `task_dropped` or `task_released`: the time since it was created."""
    if not analytics.enabled():
        return
    project_id = await session.scalar(select(Project.id).where(Project.name == project))
    created = await session.scalar(select(MirroredTask.created_at).where(func.lower(MirroredTask.key) == key.lower()))
    properties = {"seconds_since_created": seconds_between(created, utcnow())}
    analytics.capture(session, analytics_event, person=person, project=project_id, properties=properties)


async def _turns(session: AsyncSession, run_id: str) -> int:
    """Count the messages people sent to the run's chat (`POST /runs/{id}/session/messages`), from the audit log."""
    query = select(func.count(AuditEntry.id)).where(AuditEntry.action == MESSAGE_ACTION, AuditEntry.subject == run_id)
    return await session.scalar(query) or 0


async def chat_message_sent(session: AsyncSession, run: Run, person: int | None, *, first: bool = False) -> None:
    """Capture `chat_message_sent`: the message's turn in the chat (1 for New task's first message)."""
    if not analytics.enabled():
        return
    await session.flush()  # the audit row of this message counts
    properties = {
        "run_id": run.id,
        "workflow": run.workflow_type,
        "turns": 1 if first else await _turns(session, run.id),
    }
    analytics.capture(
        session, AnalyticsEvent.CHAT_MESSAGE_SENT, person=person, project=run.project_id, properties=properties
    )


async def plan_committed(session: AsyncSession, run: Run, person: int | None) -> None:
    """Capture `plan_committed`: the chat's turns and how many tasks the plan creates."""
    if not analytics.enabled():
        return
    proposal = await session.scalar(
        select(RunOutputRow.data).where(RunOutputRow.run_id == run.id, RunOutputRow.key == PROPOSAL_KEY)
    )
    created = (proposal or {}).get("create")
    properties = {
        "run_id": run.id,
        "workflow": run.workflow_type,
        "turns": await _turns(session, run.id),
        "tasks_created": len(created) if isinstance(created, list) else 0,
    }
    analytics.capture(
        session, AnalyticsEvent.PLAN_COMMITTED, person=person, project=run.project_id, properties=properties
    )
