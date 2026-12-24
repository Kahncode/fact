"""
What a run is told of a slot: the pool that gives it one, chosen at each grant (`fact.core.pool_choice`).

The `slot_granted` signal carries a `GrantedPool`; the `record_run_slot` activity, and `POST /runs/{id}/slot` behind it,
answer a `RunSlotAnswer`. The run's next `prepare_workspace` goes to that pool's queue (`fact.sdk.slots`).
"""

from datetime import timedelta

from fact.core.pools import JOB_DEADLINE_MARGIN, RunnerPoolSettings
from pydantic import BaseModel, ConfigDict


class GrantedPool(BaseModel):
    """The pool giving a run its slot, with what a run on a `github` pool needs of it."""

    model_config = ConfigDict(frozen=True)

    pool: str  # its key, `<project>/<pool>`
    runner_workflow: str | None = None  # a `github` pool's: the run dispatches it, and its job alone serves the run
    job_deadline_margin: timedelta = JOB_DEADLINE_MARGIN

    @classmethod
    def of(cls, pool: RunnerPoolSettings) -> GrantedPool:
        """Return the grant of a keyed `pool`."""
        return cls(pool=pool.name, runner_workflow=pool.runner_workflow, job_deadline_margin=pool.job_deadline_margin)


class RunSlotAnswer(BaseModel):
    """Whether the run holds a slot now, and the pool it holds it in (None: it holds none)."""

    model_config = ConfigDict(frozen=True)

    holds_slot: bool
    granted: GrantedPool | None = None
