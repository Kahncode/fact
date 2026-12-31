"""
The question of a run that failed while it asked (`docs/spec/asking-a-person.md`, A run that fails while it asks).

A run that ends `failed` with a gate open leaves its `gate_waiting` unresolved: that row is the open question, and the
task's one item. It resolves once answered (`fact.api.routers.failed_gates`) or with what resolves a `task_held`
(`fact.api.notification_resolve`). The gate's step stays `waiting`, answered or not, as its run never took an answer:
that is how a run is known to have failed asking, whose task its question held (`failed_asking`).
"""

from collections.abc import Collection

from fact.core.activity_contract import WAIT_FOR_REVIEW
from fact.core.enums import NotificationType, RunOutcome, RunStatus, StepExecutor, StepStatus
from fact.core.models import Notification, Run, Step
from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.ext.asyncio import AsyncSession


def of_failed_run() -> ColumnElement[bool]:
    """Notifications that are the question of a run that failed, resolved or not."""
    failed = select(Run.id).where(
        Run.id == Notification.run_id, Run.status == RunStatus.FINISHED, Run.outcome == RunOutcome.FAILED
    )
    return and_(
        Notification.notification_type == NotificationType.GATE_WAITING, failed.correlate(Notification).exists()
    )


def of_gate(run_id: str, gate_id: str) -> ColumnElement[bool]:
    """Match the `gate_waiting` of the run's gate, by its key."""
    return and_(
        Notification.notification_type == NotificationType.GATE_WAITING,
        Notification.dedupe_key == f"{run_id}:gate:{gate_id}",
    )


async def still_asks(session: AsyncSession, run_id: str, gate_id: str) -> bool:
    """Whether the run failed and the question of its gate still waits for its answer."""
    query = select(Notification.id).where(of_gate(run_id, gate_id), of_failed_run(), Notification.resolved_at.is_(None))
    return await session.scalar(query.limit(1)) is not None


async def failed_asking(session: AsyncSession, run_ids: Collection[str]) -> set[str]:
    """Return those of `run_ids` that failed with a gate open (a wait for a review asks no question)."""
    if not run_ids:
        return set()
    query = (
        select(Step.run_id)
        .join(Run, Run.id == Step.run_id)
        .where(
            Step.run_id.in_(run_ids),
            Step.executor == StepExecutor.GATE,
            Step.stage_id != WAIT_FOR_REVIEW,
            Step.status != StepStatus.FINISHED,
            Run.status == RunStatus.FINISHED,
            Run.outcome == RunOutcome.FAILED,
        )
    )
    return set(await session.scalars(query))
