"""
A harness account's reserve: the share of each subscription usage window left to the person, and until when it pauses.

A window is full when its utilization is at or above `1 - reserve` (`claude.reserve.five_hour` for a five-hour window,
`claude.reserve.weekly` for a weekly one, Claude's and Codex's alike), or when it is rejecting. A plan has the windows
its provider gives it, and only those are looked at: one with weekly windows alone is held to them. The runner
holding the account (`fact.worker.usage_watch`) pauses every pool it serves once a window is full, until `paused_until`, the last full
window's reset plus `RESET_MARGIN`, with `full_reason` as the pause's reason (`docs/spec/runner-pools.md`, A runner pool
can be paused). The factory stores no window: the reserve is the runner's business.
"""

from datetime import datetime, timedelta

from fact.core.claude_usage import ClaudeUsage
from fact.core.settings_sections import ClaudeSettings
from pydantic import BaseModel, ConfigDict

WEEKLY_WINDOWS = ("seven_day", "seven_day_opus", "seven_day_sonnet")
# Codex's windows start with its name, so they never replace Claude's of the same length: the plan's own two, and those
# of a limit Codex keeps apart, `codex_<limit>_five_hour` and `codex_<limit>_weekly`
CODEX = "codex"
CODEX_FIVE_HOUR, CODEX_WEEKLY = f"{CODEX}_five_hour", f"{CODEX}_weekly"
RESET_MARGIN = timedelta(seconds=90)  # a window is read as reset this long after its `resets_at`


class ReserveWindow(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    utilization: float
    reserve: float
    resets_at: datetime
    full: bool = False


def is_codex(window: str) -> bool:
    """Whether a window is a Codex account's; every other is Claude's."""
    return window.startswith(f"{CODEX}_")


def reserve_of(window: str, claude: ClaudeSettings) -> float:
    """Return a window's reserve, by its length; 0 for one that is neither five-hour nor weekly."""
    if window == "five_hour" or (is_codex(window) and window.endswith("_five_hour")):
        return claude.reserve.five_hour
    if window in WEEKLY_WINDOWS or (is_codex(window) and window.endswith("_weekly")):
        return claude.reserve.weekly
    return 0.0


def reserve_windows(usage: ClaudeUsage, claude: ClaudeSettings) -> list[ReserveWindow]:
    held = {w.name: reserve_of(w.name, claude) for w in usage.windows}
    full = {w.name for w in usage.full({name: 1 - reserve for name, reserve in held.items()})}
    return [
        ReserveWindow(
            name=w.name,
            utilization=w.utilization,
            reserve=held[w.name],
            resets_at=w.resets_at,
            full=w.name in full,
        )
        for w in usage.windows
    ]


def full_reason(windows: list[ReserveWindow]) -> str:
    """`five_hour 93% (reserve 10%)`, for each full window: the pause's `paused_until` says when it ends."""
    return "; ".join(f"{w.name} {w.utilization:.0%} (reserve {w.reserve:.0%})" for w in windows if w.full)


def paused_until(usage: ClaudeUsage, claude: ClaudeSettings, now: datetime) -> datetime | None:
    """When the account's last full window has reset (plus `RESET_MARGIN`); None when none is full at `now`."""
    full = [w for w in reserve_windows(usage, claude) if w.full and w.resets_at + RESET_MARGIN > now]
    return max(w.resets_at for w in full) + RESET_MARGIN if full else None
