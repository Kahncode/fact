"""
A paused harness of a runner pool (`docs/spec/runner-pools.md`, A usage limit pauses a harness, not the pool).

What is paused is a harness as it signs in, by its key (`fact.core.harness_needs.harness_key`), until a time a runner of
the pool gives (`harness_pauses`, `fact.api.harness_pauses`). The pool goes on with its other harnesses.

`HarnessesPaused` is what such pauses are for one run: the pool is paused for it while one of its sessions has no harness
left there (`fact.core.pool_choice.pause_for`). It reads as the pool's own pause everywhere one holds a run.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Self

from fact.core.pool_pause import PoolPause
from pydantic import BaseModel, ConfigDict


def until_text(at: datetime) -> str:
    """Write a pause's end for a person: `2026-12-02 18:01 UTC`."""
    return f"{at.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


class HarnessPause(BaseModel):
    """A harness's stored pause in one pool, as `GET /api/v1/pools` and the scheduler preview show it."""

    model_config = ConfigDict(frozen=True)

    pool: str  # keyed `<project>/<pool>`
    harness: str  # its key (`harness_key`)
    label: str  # how a person sees it: "Claude Code (ANTHROPIC_API_KEY)"
    paused_until: datetime
    reason: str
    set_by: str  # `runner <machine id>`
    set_at: datetime
    since: datetime  # when it became paused, kept while the pause is moved later

    def active(self, now: datetime) -> bool:
        return self.paused_until > now


class HarnessesPaused(PoolPause):
    """
    A pool paused for one run by its harnesses alone.

    It lasts from when a first session of the run had no harness left there (`since`, which says whom it spares) to the
    earliest time that gives each session one.
    """

    paused_until: datetime  # its harnesses' pauses always end
    harnesses: tuple[HarnessPause, ...]  # every one that holds a session, once each

    @classmethod
    def of(cls, sessions: Sequence[Sequence[HarnessPause]]) -> Self:
        """Return the pause of the `sessions` that have no harness left, each with the pauses of all it can use."""
        last = max((min(session, key=_end) for session in sessions), key=_end)
        return cls(
            pool=last.pool,
            paused_until=last.paused_until,
            reason=last.reason,
            set_by=last.set_by,
            set_at=last.set_at,
            since=min(max(pause.since for pause in session) for session in sessions),
            harnesses=tuple({pause.harness: pause for session in sessions for pause in session}.values()),
        )

    @property
    def labels(self) -> list[str]:
        return list(dict.fromkeys(pause.label for pause in self.harnesses))

    def detail(self) -> str:
        """`Claude Code is paused in pool docker until 2026-12-02 18:01 UTC (by runner pc-1: five_hour at 91%)`."""
        names, verb = " and ".join(self.labels), "is" if len(self.labels) == 1 else "are"
        whys = "; ".join(dict.fromkeys(f"by {pause.set_by}: {pause.reason}" for pause in self.harnesses))
        return f"{names} {verb} paused in pool {self.pool} until {until_text(self.paused_until)} ({whys})"


def _end(pause: HarnessPause) -> datetime:
    return pause.paused_until
