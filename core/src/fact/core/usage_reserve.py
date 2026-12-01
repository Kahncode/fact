"""
A harness account's reserve: the share of each Claude usage window left to the person, and when it pauses a runner.

A window is full when its utilization is at or above `1 - reserve` (`claude.reserve.five_hour` for `five_hour`,
`claude.reserve.weekly` for the three weekly windows), or when it is rejecting. The runner holding the account
(`fact.worker.capacity`, from the windows the factory stores for the account) takes no new run while one of its windows is full: it advertises no free slot until
`paused_until`, the last full window's reset plus `RESET_MARGIN` (`docs/spec/19-cloud.md`, Usage limits belong to the
harness account). The factory has no usage gate of its own.
"""

from datetime import UTC, datetime, timedelta

from fact.core.claude_usage import ClaudeUsage
from fact.core.settings import ClaudeSettings
from pydantic import BaseModel, ConfigDict

WEEKLY_WINDOWS = ("seven_day", "seven_day_opus", "seven_day_sonnet")
CLAUDE_ACCOUNT = "claude"  # where an agent step outside a runner (no `Account`, tests) reports its windows
RESET_MARGIN = timedelta(seconds=90)  # a window is read as reset this long after its `resets_at`


class ReserveWindow(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    utilization: float
    reserve: float
    resets_at: datetime
    full: bool = False


def reserves(claude: ClaudeSettings) -> dict[str, float]:
    """Return the reserve of each known window."""
    return {"five_hour": claude.reserve.five_hour, **dict.fromkeys(WEEKLY_WINDOWS, claude.reserve.weekly)}


def thresholds(claude: ClaudeSettings) -> dict[str, float]:
    """Utilization at which each window is full: `1 - reserve`."""
    return {name: 1 - reserve for name, reserve in reserves(claude).items()}


def reserve_windows(usage: ClaudeUsage, claude: ClaudeSettings) -> list[ReserveWindow]:
    full = {w.name for w in usage.full(thresholds(claude))}
    held = reserves(claude)
    return [
        ReserveWindow(
            name=w.name,
            utilization=w.utilization,
            reserve=held.get(w.name, 0.0),
            resets_at=w.resets_at,
            full=w.name in full,
        )
        for w in usage.windows
    ]


def full_reason(windows: list[ReserveWindow]) -> str:
    """`five_hour 93% (reserve 10%) resets 2026-11-26 18:00 UTC`, for each full window."""
    return "; ".join(
        f"{w.name} {w.utilization:.0%} (reserve {w.reserve:.0%}) resets {w.resets_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        for w in windows
        if w.full
    )


def paused_until(usage: ClaudeUsage, claude: ClaudeSettings, now: datetime) -> datetime | None:
    """When the account's last full window has reset (plus `RESET_MARGIN`); None when none is full at `now`."""
    full = [w for w in reserve_windows(usage, claude) if w.full and w.resets_at + RESET_MARGIN > now]
    return max(w.resets_at for w in full) + RESET_MARGIN if full else None
