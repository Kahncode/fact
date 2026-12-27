"""
Run totals computed from the run's steps.

`recompute_totals` is one `UPDATE` whose values are subqueries over the run's finished steps. That alone is not enough
on Postgres: under READ COMMITTED, an `UPDATE` that waited on another writer's lock on the run row keeps the snapshot
its subqueries took before that writer committed. So every writer of a run's steps first takes the run row
(`lock_run`, `SELECT ... FOR UPDATE`), before it reads or writes a step: the second of two writers finishing steps of
one run at once then sees the first one's step, and never stores a sum that misses it. On SQLite, which has one
writer at a time, the lock is a no-op.
"""

from datetime import UTC, datetime
from typing import Any

from fact.api.events import ChangeType, changed
from fact.core.enums import StepOutcome, StepStatus
from fact.core.models import Run, Step
from sqlalchemy import ColumnElement, Float, Integer, SQLColumnExpression, case, cast, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


def _aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they were stored as UTC.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def step_machine_seconds(step: Step) -> float:
    """Wall time of a step minus the human wait inside it (a gate's wait is not machine time)."""
    if step.started_at is None or step.ended_at is None:
        return 0.0
    elapsed = (_aware(step.ended_at) - _aware(step.started_at)).total_seconds()
    return max(elapsed - step.wait_seconds, 0.0)


class _SecondsBetween(FunctionElement[float]):
    """`end - start` in seconds, to the microsecond, as `step_machine_seconds` computes it; NULL if either is."""

    type = Float()
    inherit_cache = True


@compiles(_SecondsBetween, "postgresql")
def _seconds_between_postgres(element: _SecondsBetween, compiler: Any, **kw: Any) -> str:  # noqa: ANN401
    start, end = (compiler.process(c, **kw) for c in element.clauses)
    return f"CAST(EXTRACT(EPOCH FROM {end} - {start}) AS DOUBLE PRECISION)"


@compiles(_SecondsBetween, "sqlite")
def _seconds_between_sqlite(element: _SecondsBetween, compiler: Any, **kw: Any) -> str:  # noqa: ANN401
    # SQLAlchemy stores a SQLite datetime as `YYYY-MM-DD HH:MM:SS.ffffff`: whole seconds from `unixepoch`, then the
    # microseconds apart, so the sum stays exact (`julianday` is a float of days, off by tens of microseconds)
    start, end = (compiler.process(c, **kw) for c in element.clauses)
    whole = f"(unixepoch({end}) - unixepoch({start}))"
    micros = f"(CAST(substr({end}, 21) AS INTEGER) - CAST(substr({start}, 21) AS INTEGER))"
    return f"({whole} + {micros} / 1000000.0)"


def seconds_between(start: SQLColumnExpression[Any], end: SQLColumnExpression[Any]) -> ColumnElement[float]:
    """`end - start` in seconds, NULL if either is."""
    return _SecondsBetween(start, end)


def _total(value: SQLColumnExpression[Any], *where: ColumnElement[bool]) -> Any:  # noqa: ANN401
    """Sum `value` over the run's finished steps (and `where`), 0 when there are none."""
    finished = select(func.coalesce(func.sum(value), 0)).where(
        Step.run_id == Run.id, Step.status == StepStatus.FINISHED
    )
    return finished.where(*where).scalar_subquery()


async def lock_run(session: AsyncSession, run_id: str) -> bool:
    """Lock the run's row until the transaction ends (Postgres); False when there is no such run."""
    locked = await session.scalar(select(Run.id).where(Run.id == run_id).with_for_update())
    return locked is not None


async def recompute_totals(session: AsyncSession, run: Run) -> None:
    """Store the run's totals over its finished steps, in one statement; `run` holds the new values after it."""
    machine = _SecondsBetween(Step.started_at, Step.ended_at) - Step.wait_seconds
    await session.execute(
        update(Run)
        .where(Run.id == run.id)
        .values(
            machine_seconds=_total(case((machine > 0, machine), else_=0.0)),
            human_wait_seconds=_total(Step.wait_seconds),
            tokens_in=_total(Step.tokens_in),
            tokens_out=_total(Step.tokens_out),
            cache_read_tokens=_total(Step.cache_read_tokens),
            cache_write_tokens=_total(Step.cache_write_tokens),
            # only costs a harness reported; a step that ran an agent without one is counted, never guessed
            cost_usd=_total(Step.cost_usd),
            cost_unknown_steps=_total(cast(1, Integer), Step.harness.is_not(None), Step.cost_usd.is_(None)),
        )
        .execution_options(synchronize_session=False)
    )
    await session.refresh(run)
    changed(session, ChangeType.RUN, [run.id], run.project_id)


async def close_running_steps(session: AsyncSession, run: Run) -> None:
    """End the steps a finished run left `running` as `failed_error`: they lost their worker."""
    await lock_run(session, run.id)
    stuck = (await session.scalars(select(Step).where(Step.run_id == run.id, Step.status == StepStatus.RUNNING))).all()
    for step in stuck:
        step.status = StepStatus.FINISHED
        step.outcome = StepOutcome.FAILED_ERROR
        step.ended_at = run.ended_at
    if stuck:
        await session.flush()
        await recompute_totals(session, run)
