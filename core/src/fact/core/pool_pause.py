"""
A runner pool's pause: until when the scheduler starts no new task in it (`runner-pools.md`, A runner pool can be paused).

A pool is paused only by its own pause (`pool_pauses`, written with `PUT /api/v1/pools/{project}/{pool}/pause`), and
only while its `paused_until` is in the future (`active`). A person's pause has no end (`paused_until` None): it holds
until a person resumes the pool, and so does fact's own (`SET_BY_FACT`) for a runner configuration error a step raised, or an error of a workflow's code;
only a runner's, from its usage reserve or a refused session, has a time. A pause that
has ended holds nothing: the next `start_ready` grants the runs it held, then starts tasks again.

A run going on is held at its next step that needs the runner (`holds`, `RunHold`), unless a person started it while
the pool was already paused (`since`, the start of the pause as it goes on, kept when it is moved later or replaced).
"""

import re
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator

# where a pause without end puts `pool_pauses.paused_until`, which is NOT NULL: a reader predating `no_end` sees it hold
NO_END = datetime(9999, 1, 1, tzinfo=UTC)

SET_BY_FACT = "fact"  # `set_by` of the pause for a runner configuration error (`fact.sdk.runner_configuration`)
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

    @field_validator("paused_until", "set_at", "since")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        """SQLite returns naive datetimes: they are UTC."""
        return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)

    @property
    def misconfigured(self) -> bool:
        """Whether fact set it: a machine of the pool is not set up for its work, or a workflow's code failed (`file`)."""
        return self.set_by == SET_BY_FACT

    def active(self, now: datetime) -> bool:
        return self.paused_until is None or self.paused_until > now

    def holds(self, *, by_person: bool, created_at: datetime) -> bool:
        """
        Whether the pause holds a run going on: every run but one a person started while the pool was already paused.

        A planning or onboarding session is not held either: its workflow never asks (`fact.sdk.pool_holds`).
        """
        if not by_person:
            return True
        started = created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)
        return started < (self.since or self.set_at)

    def detail(self) -> str:
        """`pool docker is paused until 2026-12-02 18:01 UTC by runner pc-1: five_hour at 91%`."""
        if self.paused_until is None:
            return f"pool {self.pool} is paused by {self.set_by} until resumed: {self.reason}"
        until = f"{self.paused_until.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        return f"pool {self.pool} is paused until {until} by {self.set_by}: {self.reason}"


class RunHoldCause(StrEnum):
    """What holds a run going on (`RunHold.held_by`)."""

    POOL_PAUSE = "pool_pause"  # its pool's pause
    DAILY_BUDGET = "daily_budget"  # its project spent its daily budget (`fact.core.budget`), until 00:00 UTC


class RunHold(BaseModel):
    """What holds a run going on: its pool's pause or its project's budget, until when (None: until resumed) and why."""

    model_config = ConfigDict(frozen=True)

    pool: str
    paused_until: datetime | None
    detail: str  # `PoolPause.detail` (who paused the pool, until when and why), or `DaySpend.detail`
    held_by: RunHoldCause = RunHoldCause.POOL_PAUSE

    @classmethod
    def of(cls, pause: PoolPause) -> RunHold:
        return cls(pool=pause.pool, paused_until=pause.paused_until, detail=pause.detail())


class PoolHoldAnswer(BaseModel):
    """`GET /api/v1/runs/{id}/pool-hold`, and the `read_pool_hold` activity's result: the run's hold, None: none."""

    model_config = ConfigDict(frozen=True)

    hold: RunHold | None = None
