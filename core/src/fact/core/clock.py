"""
The API's now, frozen in the demo (`docs/spec/20-site.md`, The demo: a frozen clock).

`now()` is the current UTC time, except while the demo's server has frozen it at its snapshot's moment (`freeze`,
`fact.api.demo`): then every relative time, open duration and "last N days" range the API computes reads as it did at
that moment, however long the snapshot has been served. Nothing else freezes it, so outside the demo it is the system
clock. The UI keeps its own clock in one place too (`web/src/lib/clock.ts`), which learns the moment from
`GET /api/v1/version`'s `demo`.
"""

from datetime import UTC, datetime

_frozen: datetime | None = None


def now() -> datetime:
    """Return the current UTC time, or the moment the clock is frozen at."""
    return _frozen or datetime.now(UTC)


def frozen_at() -> datetime | None:
    """Return the moment the clock is frozen at; None while it runs."""
    return _frozen


def freeze(at: datetime | None) -> None:
    """Freeze the clock at `at` (an aware time), or let it run again with None."""
    global _frozen  # noqa: PLW0603 - the process's one clock
    if at is not None and at.tzinfo is None:
        msg = "the clock freezes at an aware time"
        raise ValueError(msg)
    _frozen = None if at is None else at.astimezone(UTC)
