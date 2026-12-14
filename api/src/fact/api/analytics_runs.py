"""
The product events of runs (`fact.api.analytics`): a run started and ended, a gate answered, a change set merged.

Each is captured in the transaction that records the fact, wherever it is recorded (the API, or the task sync for a run
whose workflow closed or a change set merged after its run ended), with the run's project as its group. The person is
whoever started the run (`runs.started_by_user`), none for the scheduler's and the factory's runs; a gate's is the
person who answered it.
"""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from fact.api import analytics
from fact.api.analytics import AnalyticsEvent
from fact.core.enums import ChangeSetState, HumanNeed, OutputType, RunStatus, StepExecutor
from fact.core.gates import GateDecision
from fact.core.model_columns import utcnow
from fact.core.models import Run, RunOutputRow, Step
from fact.core.pools import RunnerPoolSettings
from fact.core.run_output_keys import MERGE_REVIEW_FIELD
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

RUNNERS_POOL = "runners"  # `pool_type` of a pool without `type`: the runners its project enrolled serve it


class CostBucket(StrEnum):
    """A run's known cost in USD, bucketed: what it cost, never the amount."""

    NONE = "none"  # nothing known: no cost reported, or 0
    UNDER_1 = "under_1"
    UNDER_5 = "1_to_5"
    UNDER_20 = "5_to_20"
    OVER_20 = "20_plus"


COST_BUCKETS = ((Decimal(1), CostBucket.UNDER_1), (Decimal(5), CostBucket.UNDER_5), (Decimal(20), CostBucket.UNDER_20))


def cost_bucket(cost: Decimal | None) -> CostBucket:
    """Return the bucket of a run's known cost."""
    if not cost:
        return CostBucket.NONE
    return next((bucket for limit, bucket in COST_BUCKETS if cost < limit), CostBucket.OVER_20)


def seconds_between(start: datetime | None, end: datetime | None) -> int | None:
    """Return the whole seconds from `start` to `end`; None when either is unknown."""
    if start is None or end is None:
        return None
    return max(0, round((end - start).total_seconds()))


def run_started(session: AsyncSession, run: Run, pool: RunnerPoolSettings) -> None:
    """Capture `run_started`: its trigger, workflow and pool type."""
    properties = {
        "run_id": run.id,
        "trigger": run.trigger,
        "workflow": run.workflow_type,
        "pool_type": pool.type or RUNNERS_POOL,
        "dry": run.dry,
    }
    analytics.capture(
        session, AnalyticsEvent.RUN_STARTED, person=run.started_by_user, project=run.project_id, properties=properties
    )


async def run_ended(session: AsyncSession, run: Run, was: str) -> None:
    """Capture `run_ended` once a run becomes finished: outcome, workflow, times, cost bucket, steps, attempts, merge."""
    if not analytics.enabled() or run.status != RunStatus.FINISHED or was == RunStatus.FINISHED:
        return
    steps, attempts = (
        await session.execute(
            select(func.count(Step.id), func.coalesce(func.max(Step.attempt), 0)).where(Step.run_id == run.id)
        )
    ).one()
    properties = {
        "run_id": run.id,
        "outcome": run.outcome,
        "workflow": run.workflow_type,
        "trigger": run.trigger,
        "machine_seconds": round(run.machine_seconds or 0),
        "wall_seconds": seconds_between(run.started_at or run.created_at, run.ended_at or utcnow()),
        "cost_bucket": cost_bucket(run.cost_usd),
        "steps": steps,
        "attempts": attempts,
        "merge_review": await _merge_review(session, run.id),
    }
    analytics.capture(
        session, AnalyticsEvent.RUN_ENDED, person=run.started_by_user, project=run.project_id, properties=properties
    )


async def _merge_review(session: AsyncSession, run_id: str) -> str | None:
    """Return how the run's change set merged (`MergeReview`), None when it has none merged."""
    query = select(RunOutputRow.data).where(
        RunOutputRow.run_id == run_id,
        RunOutputRow.output_type == OutputType.CHANGE_SET,
        RunOutputRow.state == ChangeSetState.MERGED,
    )
    data = await session.scalar(query.limit(1))
    found = (data or {}).get(MERGE_REVIEW_FIELD)
    return found if isinstance(found, str) else None


async def change_set_merged(session: AsyncSession, output: RunOutputRow, was: str | None) -> None:
    """Capture `change_set_merged` once a change set output becomes merged: how, and the time from its run's start."""
    merged = output.output_type == OutputType.CHANGE_SET and output.state == ChangeSetState.MERGED
    if not analytics.enabled() or not merged or was == ChangeSetState.MERGED:
        return
    run = await session.get(Run, output.run_id)
    if run is None:
        return
    found = (output.data or {}).get(MERGE_REVIEW_FIELD)
    properties = {
        "run_id": run.id,
        "workflow": run.workflow_type,
        "merge_review": found if isinstance(found, str) else None,
        "seconds_from_run_start": seconds_between(run.started_at or run.created_at, utcnow()),
    }
    analytics.capture(
        session,
        AnalyticsEvent.CHANGE_SET_MERGED,
        person=run.started_by_user,
        project=run.project_id,
        properties=properties,
    )


async def gate_answered(
    session: AsyncSession, run: Run, gate_id: str, decision: GateDecision, person: int | None
) -> None:
    """Capture `gate_answered`: the gate's need (None for a gate asking none), the answer and how long it was open."""
    if not analytics.enabled():
        return
    gate = await _gate_step(session, run.id, gate_id)
    details = (gate.outputs or {}).get("details") if gate is not None else None
    need = details.get("human_need") if isinstance(details, dict) else None
    properties = {
        "run_id": run.id,
        "need": need if need in set(HumanNeed) else None,
        "answer": decision,
        "seconds_open": seconds_between(gate.started_at if gate is not None else None, utcnow()),
    }
    analytics.capture(
        session, AnalyticsEvent.GATE_ANSWERED, person=person, project=run.project_id, properties=properties
    )


async def _gate_step(session: AsyncSession, run_id: str, gate_id: str) -> Step | None:
    """Return the run's gate step of `gate_id`, the latest when there are several."""
    query = select(Step).where(Step.run_id == run_id, Step.executor == StepExecutor.GATE).order_by(Step.started_at)
    found = [s for s in (await session.scalars(query)).all() if (s.outputs or {}).get("gate_id") == gate_id]
    return found[-1] if found else None
