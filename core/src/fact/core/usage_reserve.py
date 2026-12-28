"""
A harness account's reserve: the share of each subscription usage window left to the person, and until when it pauses.

A window is full when its utilization is at or above `1 - reserve`, or when it is rejecting. Each account has its own
(`Reserves`): `claude.reserve` holds Claude's windows and `codex.reserve` Codex's, each window by the `reserve_field` its
provider's model gives it (`fact.core.claude_usage`, `fact.core.codex_usage`). A window fact does not know has no
reserve: it is full once used up. A plan has the windows its provider gives it, and only those are looked at. The runner
holding the account (`fact.worker.usage_watch`) pauses every pool it serves once a window is full, until `paused_until`, the last full
window's reset plus `RESET_MARGIN`, with `full_reason` as the pause's reason (`docs/spec/runner-pools.md`, A runner pool
can be paused). The factory stores no window: the reserve is the runner's business.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from fact.core.claude_usage import ClaudeWindow
from fact.core.codex_usage import CodexWindow
from fact.core.settings_sections import ClaudeReserve, CodexReserve
from fact.core.subscription_usage import SubscriptionUsage
from pydantic import BaseModel, ConfigDict

RESET_MARGIN = timedelta(seconds=90)  # a window is read as reset this long after its `resets_at`


@dataclass(frozen=True)
class Reserves:
    """The reserve of each account a runner signs in with."""

    claude: ClaudeReserve
    codex: CodexReserve


class ReserveWindow(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str  # after its provider's: `Codex monthly`
    utilization: float
    reserve: float
    resets_at: datetime
    full: bool = False


def _threshold(reserve: float) -> float:
    return round(1 - reserve, 6)  # 1 - 0.7 is a little over 0.3, which a window used at 30% would not reach


def _claude_window(window: ClaudeWindow, reserve: ClaudeReserve) -> ReserveWindow:
    share = getattr(reserve, window.reserve_field) if window.reserve_field else 0.0
    return ReserveWindow(
        name=f"Claude {window.name}",
        utilization=window.utilization,
        reserve=share,
        resets_at=window.resets_at,
        full=window.is_blocked(_threshold(share)),
    )


def _codex_window(window: CodexWindow, reserve: CodexReserve) -> ReserveWindow:
    share = getattr(reserve, window.reserve_field) if window.reserve_field else 0.0
    return ReserveWindow(
        name=f"Codex {window.name}",
        utilization=window.utilization,
        reserve=share,
        resets_at=window.resets_at,
        full=window.utilization >= _threshold(share),
    )


def reserve_windows(usage: SubscriptionUsage, reserves: Reserves) -> list[ReserveWindow]:
    """Return every window of both accounts, each held to its own account's reserve."""
    claude = [_claude_window(w, reserves.claude) for w in usage.claude.windows]
    return [*claude, *(_codex_window(w, reserves.codex) for w in usage.codex.windows)]


def full_reason(windows: list[ReserveWindow]) -> str:
    """`Claude five_hour 93% (reserve 10%)`, for each full window: the pause's `paused_until` says when it ends."""
    return "; ".join(f"{w.name} {w.utilization:.0%} (reserve {w.reserve:.0%})" for w in windows if w.full)


def paused_until(usage: SubscriptionUsage, reserves: Reserves, now: datetime) -> datetime | None:
    """When the last full window has reset (plus `RESET_MARGIN`); None when none is full at `now`."""
    full = [w for w in reserve_windows(usage, reserves) if w.full and w.resets_at + RESET_MARGIN > now]
    return max(w.resets_at for w in full) + RESET_MARGIN if full else None
