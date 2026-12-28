"""
Whether the setups of one pool ran mostly on different machines (`docs/spec/benchmarks.md`, Results).

Their machine times may then show the machines. They are read from the runs that succeeded, as the times are, each on
the machine most of its steps' time went to.
"""

from collections import Counter
from collections.abc import Sequence

from fact.api.comparison_runs import CountedRun, Scope
from fact.api.comparison_schemas import SetupMachine
from fact.core.models import Step
from sqlalchemy import NotNullable, select
from sqlalchemy.ext.asyncio import AsyncSession


async def different_machines(session: AsyncSession, scope: Scope, counted: Sequence[CountedRun]) -> list[SetupMachine]:
    """Return the machine most runs of each setup were on, for the setups of a pool where it differs."""
    machine_of = await _machines(session, [run.run_id for run in counted if run.succeeded])
    by_pool: dict[str, list[SetupMachine]] = {}
    for setup in scope.named:
        used = [machine_of[run.run_id] for run in counted if run.arm == setup.name and run.run_id in machine_of]
        if (machine := _most(used)) is not None:
            by_pool.setdefault(setup.pool, []).append(SetupMachine(setup=setup.name, machine=machine))
    return [each for found in by_pool.values() if len({one.machine for one in found}) > 1 for each in found]


def _most(machines: Sequence[str]) -> str | None:
    """Return the machine more than half of `machines` name; None when none is."""
    found = Counter(machines).most_common(1)
    return found[0][0] if found and found[0][1] * 2 > len(machines) else None


async def _machines(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, str]:
    """Return the machine each run spent most of its steps' time on."""
    query = select(Step.run_id, NotNullable(Step.machine_id), Step.started_at, Step.ended_at).where(
        Step.run_id.in_(run_ids), Step.machine_id.is_not(None)
    )
    spent: dict[str, dict[str, float]] = {}
    for run_id, machine, started, ended in await session.execute(query):
        seconds = (ended - started).total_seconds() if started and ended else 0.0
        of_run = spent.setdefault(run_id, {})
        of_run[machine] = of_run.get(machine, 0.0) + seconds
    return {run_id: max(machines, key=lambda machine: machines[machine]) for run_id, machines in spent.items()}
