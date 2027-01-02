"""
A runner pool's pause: until when the scheduler starts no new task in it (`runner-pools.md`, A runner pool can be paused).

A pool is paused only by its own pause (`pool_pauses`, written with `PUT /api/v1/pools/{project}/{pool}/pause`), and
only while its `paused_until` is in the future (`active`). A person's pause has no end (`paused_until` None): it holds
until a person resumes the pool, and so does fact's own (`SET_BY_FACT`) for a runner configuration error a step raised, or an error of a workflow's code;
only a runner's, from its usage reserve or a refused session, has a time. A pause that
has ended holds nothing: the next `start_ready` grants the runs it held, then starts tasks again.

A harness of a pool is paused apart, for its account's usage (`fact.core.harness_pauses`); for a run it leaves without a
harness, that reads as a pause of the pool.

A run going on is held at its next step that needs the runner (`holds`, `RunHold`), unless a person started it while
the pool was already paused (`since`, the start of the pause as it goes on, kept when it is moved later or replaced).
"""

import re
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

# where a pause without end puts `pool_pauses.paused_until`, which is NOT NULL: a reader predating `no_end` sees it hold
NO_END = datetime(9999, 1, 1, tzinfo=UTC)

SET_BY_FACT = "fact"  # `set_by` of the pause for a runner configuration error (`fact.sdk.runner_configuration`)
RUNNER_PREFIX = "runner "  # what `set_by` starts with for a runner's pause
_MACHINE_REASON = re.compile(r"runner `([^`]+)`: ")


def machine_reason(machine: str, reason: str) -> str:
    """Name the machine that is not set up before what it lacks: the reason of fact's own pause."""
    return f"runner `{machine}`: {reason}"


def split_machine_reason(reason: str) -> tuple[str | None, str]:
    """Return the machine and what it lacks of a `machine_reason`; no machine and the whole reason for any other."""
    found = _MACHINE_REASON.match(reason)
    return (found[1], reason[found.end() :]) if found else (None, reason)


class PoolPause(BaseModel):
    """A pool's stored pause, as `GET /api/v1/pools` and the scheduler preview show it."""

    model_config = ConfigDict(frozen=True)

    pool: str  # the pool whose pause this is (keyed `<project>/<pool>`)
    paused_until: datetime | None  # None: no end, until a person resumes it (a person's pause, or fact's)
    reason: str
    set_by: str  # `runner <machine id>`, `person <who>`, or `fact` (`SET_BY_FACT`)
    set_at: datetime
    # when the pool became paused, kept while one pause follows another; None for a row stored before it was kept
    since: datetime | None = None
    # fact's own for an error a workflow's code raised: where; None for every other pause
    file: str | None = None
    line: int | None = None
    home_sha: str | None = None  # the home's commit holding `file`; None when the file is not the home's own

    @property
    def misconfigured(self) -> bool:
        """Whether fact set it: a machine of the pool is not set up for its work, or a workflow's code failed (`file`)."""
        return self.set_by == SET_BY_FACT

    @property
    def labels(self) -> list[str]:
        """The paused harnesses it is made of, as a person sees them; none: the whole pool is paused."""
        return []

    def active(self, now: datetime) -> bool:
        return self.paused_until is None or self.paused_until > now

    def holds(self, *, by_person: bool, created_at: datetime) -> bool:
        """
        Whether the pause holds a run going on: every run but one a person started while the pool was already paused.

        A planning or onboarding session is not held either: its workflow never asks (`fact.sdk.pool_holds`).
        """
        if not by_person:
            return True
        return created_at < (self.since or self.set_at)

    def detail(self) -> str:
        """`pool docker is paused until 2026-12-02 18:01 UTC by runner pc-1: five_hour at 91%`."""
        if self.paused_until is None:
            return f"pool {self.pool} is paused by {self.set_by} until resumed: {self.reason}"
        until = f"{self.paused_until.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        return f"pool {self.pool} is paused until {until} by {self.set_by}: {self.reason}"


class RunHoldCause(StrEnum):
    """What holds a run going on (`RunHold.held_by`)."""

    POOL_PAUSE = "pool_pause"  # its pool's pause
    DAILY_BUDGET = "daily_budget"  # its project spent the daily budget (`fact.core.budget`), until 00:00 UTC


class RunHold(BaseModel):
    """
    What holds a run going on, until when (None: until resumed) and why.

    Its pool's pause, or its project's budget.
    """

    model_config = ConfigDict(frozen=True)

    pool: str
    paused_until: datetime | None
    detail: str  # `PoolPause.detail` (who paused the pool, until when and why), or `DaySpend.detail`
    held_by: RunHoldCause = RunHoldCause.POOL_PAUSE

    @classmethod
    def of(cls, pause: PoolPause) -> RunHold:
        return cls(pool=pause.pool, paused_until=pause.paused_until, detail=pause.detail())


class PauseCause(StrEnum):
    """What paused a run (`RunPause.cause`): each has its words in the UI (`ui-runs.md`, Runs)."""

    # its pool, by a runner: its usage reserve, or a limit reached; of its `harnesses` alone when it names some
    USAGE_RESERVE = "usage_reserve"
    PERSON = "person"  # its pool, by a person
    MISCONFIGURED = "misconfigured"  # its pool, by fact: a machine not set up, or an error of a workflow's code
    DAILY_BUDGET = "daily_budget"  # its project's daily budget is spent
    NO_RUNNER = "no_runner"  # no pool it may take has a runner connected, and none is paused
    RUNNER_DISCONNECTED = "runner_disconnected"  # the machine holding its workspace is gone


class RunPause(BaseModel):
    """
    What paused a run, and until when: it stopped, and only capacity coming back makes it go on.

    Worked out at each read (`fact.api.run_holds.paused_runs`), never stored.
    """

    model_config = ConfigDict(frozen=True)

    cause: PauseCause
    until: datetime | None = None  # None: no known end
    pool: str | None = None  # the key of the pool that is paused, or whose machine is gone
    harnesses: list[str] | None = (
        None  # USAGE_RESERVE: those paused in `pool`, as a person sees them; None: the pool is
    )
    machine_id: str | None = None  # RUNNER_DISCONNECTED: the machine

    @classmethod
    def of(cls, pause: PoolPause) -> RunPause:
        cause = PauseCause.PERSON
        if pause.misconfigured:
            cause = PauseCause.MISCONFIGURED
        elif pause.set_by.startswith(RUNNER_PREFIX):
            cause = PauseCause.USAGE_RESERVE
        return cls(cause=cause, until=pause.paused_until, pool=pause.pool, harnesses=pause.labels or None)


class PoolHoldAnswer(BaseModel):
    """`GET /api/v1/runs/{id}/pool-hold`, and the `read_pool_hold` activity's result: the run's hold, None: none."""

    model_config = ConfigDict(frozen=True)

    hold: RunHold | None = None
