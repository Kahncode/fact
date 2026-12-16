"""
A runner pool's pause: until when the scheduler starts no new task in it (`runner-pools.md`, A runner pool can be paused).

A pool is paused only by its own pause (`pool_pauses`, written with `PUT /api/v1/pools/{project}/{pool}/pause`), and
only while its `paused_until` is in the future (`active`). A person's pause has no end (`paused_until` None): it holds
until a person resumes the pool; only a runner's, from its usage reserve, has a time. A pause that has ended holds nothing: the next `start_ready` starts tasks again. Runs going on
are never touched.
"""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, field_validator

# where a pause without end puts `pool_pauses.paused_until`, which is NOT NULL: a reader predating `no_end` sees it hold
NO_END = datetime(9999, 1, 1, tzinfo=UTC)


class PoolPause(BaseModel):
    """A pool's stored pause, as `GET /api/v1/pools` and the scheduler preview show it."""

    model_config = ConfigDict(frozen=True)

    pool: str  # the pool whose pause this is (keyed `<project>/<pool>`)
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

    def detail(self) -> str:
        """`pool docker is paused until 2026-12-02 18:01 UTC by runner pc-1: five_hour at 91%`."""
        if self.paused_until is None:
            return f"pool {self.pool} is paused by {self.set_by} until resumed: {self.reason}"
        until = f"{self.paused_until.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        return f"pool {self.pool} is paused until {until} by {self.set_by}: {self.reason}"
