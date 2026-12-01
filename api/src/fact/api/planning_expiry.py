"""
The task sync's expiry of planning runs (`08-planning.md`, The planner): one no person talks to is stopped.

A planning run (trigger `plan`: New task, Plan, Continue) still open with no message from a person for
`interactive.expire_after` (14 days), counted from its last one in the task's conversation (`task_messages`) or, with
none, from its creation, is stopped: its workflow is cancelled, as Stop does, and its end (outcome `stopped`, through
`PATCH /runs/{id}`) drops its draft (`fact.api.drafts`). A workflow Temporal no longer has is left to the sync's record
of closed runs (`fact.api.sync.closed_runs`).
"""

from datetime import UTC, datetime, timedelta

from fact.api.run_start import ACTIVE_STATUSES
from fact.api.temporal import TemporalConnection, connect_temporal
from fact.core.conversation import AuthorKind
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunTrigger
from fact.core.logging import get_logger
from fact.core.models import Run
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError

log = get_logger(__name__)


def expiry_reason(expire_after: timedelta) -> str:
    return f"expired: no message from a person for {expire_after}"


def _aware(at: datetime) -> datetime:
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at


async def stale_planning_runs(session: AsyncSession, expire_after: timedelta, now: datetime) -> list[Run]:
    """Return the open planning runs with no message from a person (else since creation) for `expire_after`."""
    spoken = (
        select(TaskMessage.run_id, func.max(TaskMessage.at).label("at"))
        .where(TaskMessage.author_kind == AuthorKind.PERSON)
        .group_by(TaskMessage.run_id)
        .subquery()
    )
    query = (
        select(Run, spoken.c.at)
        .outerjoin(spoken, spoken.c.run_id == Run.id)
        .where(Run.trigger == RunTrigger.PLAN, Run.status.in_(ACTIVE_STATUSES))
        .order_by(Run.created_at, Run.id)
    )
    rows = (await session.execute(query)).all()
    return [run for run, at in rows if now - _aware(at or run.created_at) >= expire_after]


async def expire_planning_runs(
    session: AsyncSession, temporal: TemporalConnection, expire_after: timedelta, now: datetime
) -> list[str]:
    """Stop each stale planning run (cancel its workflow); return the workflow ids stopped."""
    stale = await stale_planning_runs(session, expire_after, now)
    if not stale:
        return []
    try:
        client = await connect_temporal(temporal)
    except HTTPException as exc:
        log.warning("planning_expiry_skipped", error=exc.detail)
        return []
    stopped = []
    for run in stale:
        try:
            await client.get_workflow_handle(run.workflow_id).cancel(reason=expiry_reason(expire_after))
        except RPCError as exc:
            log.warning("planning_run_expiry_failed", run_id=run.id, error=str(exc))
            continue
        log.info("planning_run_expired", run_id=run.id, task_key=run.task_key)
        stopped.append(run.workflow_id)
    return stopped
