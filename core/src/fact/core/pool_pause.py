"""
A runner pool's pause: until when the scheduler starts no new task in it (`19-cloud.md`, A runner pool can be paused).

A pool is paused by its own pause (`pool_pauses`, written with `PUT /api/v1/pools/{project}/{pool}/pause`), or by the pause of
any pool whose `blocks` names it (pools on the same Claude subscription). `effective` gives the one that holds it: its
own or a blocking pool's, whichever lasts longest, and only while its `paused_until` is in the future. A person's
pause has no end (`paused_until` None): it holds until a person resumes the pool; only a runner's, from its usage
reserve, has a time. A pause that has ended holds nothing: the next `start_ready` starts tasks again. Runs going on
are never touched.
"""

from collections.abc import Iterable
from datetime import UTC, datetime

from fact.core.pools import RunnerPoolSettings
from pydantic import BaseModel, ConfigDict, field_validator

# where a pause without end puts `pool_pauses.paused_until`, which is NOT NULL: a reader predating `no_end` sees it hold
NO_END = datetime(9999, 1, 1, tzinfo=UTC)


class PoolPause(BaseModel):
    """A pool's stored pause, as `GET /api/v1/pools` and the scheduler preview show it."""

    model_config = ConfigDict(frozen=True)

    pool: str  # the pool whose pause this is: the pool itself, or one whose `blocks` names it
    paused_until: datetime | None  # None: no end, until a person resumes it (a person's pause)
    reason: str
    set_by: str  # `runner <machine id>`, or `person <who>`
    set_at: datetime

    @field_validator("paused_until", "set_at")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        """SQLite returns naive datetimes: they are UTC."""
        return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)

    def active(self, now: datetime) -> bool:
        return self.paused_until is None or self.paused_until > now

    def ends(self) -> datetime:
        """When it ends, for comparing: a pause without end ends after any other."""
        return NO_END if self.paused_until is None else self.paused_until

    def detail(self, pool: str) -> str:
        """`pool docker is paused until 2026-12-02 18:01 UTC by runner pc-1: five_hour at 91%`."""
        via = "" if self.pool == pool else f" (it blocks on pool {self.pool})"
        if self.paused_until is None:
            return f"pool {pool} is paused by {self.set_by} until resumed{via}: {self.reason}"
        until = f"{self.paused_until.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        return f"pool {pool} is paused until {until} by {self.set_by}{via}: {self.reason}"


def blockers(pool: str, pools: Iterable[RunnerPoolSettings]) -> list[str]:
    """Return the pools whose pause makes `pool` unavailable: itself, and every pool whose `blocks` names it."""
    return [pool, *(p.name for p in pools if pool in p.blocks)]


def blocked_by(pool: str, pools: Iterable[RunnerPoolSettings]) -> list[str]:
    """Return the pools a pause of `pool` makes unavailable: itself and those its `blocks` names."""
    found = next((p for p in pools if p.name == pool), None)
    return [pool, *(found.blocks if found else [])]


def effective(
    pool: str, pauses: Iterable[PoolPause], pools: Iterable[RunnerPoolSettings], now: datetime
) -> PoolPause | None:
    """Return the pause that holds `pool` at `now` (its own or a blocking pool's, the latest to end); None when none."""
    holding = set(blockers(pool, pools))
    active = [p for p in pauses if p.pool in holding and p.active(now)]
    return max(active, key=lambda p: (p.ends(), p.pool == pool)) if active else None
