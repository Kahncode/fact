"""
A Codex subscription's usage windows, from the session's file, for the runner's usage watch.

Codex reads its windows from each answer's headers and records them in the session's file, as the `rate_limits` of its
`token_count` records (seen with codex-cli 0.180.0, a refused request's included); its `--json` events carry none. A
snapshot is of one limit (`limit_id`: `codex`, the plan's, or a model's own) and holds up to two windows, `primary` and
`secondary`, each with its length: a plan with weekly windows alone gives that one as `primary`, so a window is named
by its length, never by its place.

Only a session signed in with the subscription (`auth.json` in its home) reports windows: an API key bills per call.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fact.core.claude_usage import ClaudeUsage, UsageWindow
from fact.core.usage_reserve import CODEX, CODEX_FIVE_HOUR, CODEX_WEEKLY
from fact.harness.codex.sessions import Earlier, lines_since

AUTH_FILE = "auth.json"  # in the Codex home: the subscription's login
LENGTHS = {CODEX_FIVE_HOUR: 5 * 60, CODEX_WEEKLY: 7 * 24 * 60}  # in minutes, by the plan's window names
LENGTH_TOLERANCE = 0.05  # Codex rounds a window's length (299 minutes is the five-hour one)


def subscription_windows(home: Path, path: Path | None, earlier: Earlier | None = None) -> ClaudeUsage:
    """Return the windows this invocation saw in the session's file `path`; none when an API key signed it in."""
    if path is None or not (home / AUTH_FILE).is_file():
        return ClaudeUsage()
    return rollout_windows(path, earlier)


def rollout_windows(path: Path, earlier: Earlier | None = None) -> ClaudeUsage:
    """Return each window's last state in a session's file, after the lines `earlier` counted."""
    usage = ClaudeUsage()
    for line in lines_since(path, earlier):
        usage = usage.merge(_snapshot(line))
    return usage


def limit_reset(usage: ClaudeUsage) -> datetime | None:
    """When the last of the used up windows resets; None when none is."""
    return max((w.resets_at for w in usage.blocked(1.0)), default=None)


def _snapshot(line: str) -> ClaudeUsage:
    try:
        record = json.loads(line)
    except ValueError:
        return ClaudeUsage()
    payload = record.get("payload") if isinstance(record, dict) else None
    limits = payload.get("rate_limits") if isinstance(payload, dict) and payload.get("type") == "token_count" else None
    if not isinstance(limits, dict):
        return ClaudeUsage()
    limit = str(limits.get("limit_id") or CODEX)
    windows = (_window(limit, limits.get(place)) for place in ("primary", "secondary"))
    return ClaudeUsage(windows=tuple(w for w in windows if w is not None))


def _window(limit: str, entry: Any) -> UsageWindow | None:  # noqa: ANN401 - any JSON
    """One window; None when Codex gave none, or one without its length or its reset."""
    if not isinstance(entry, dict):
        return None
    try:
        return UsageWindow(
            name=_name(limit, int(entry["window_minutes"])),
            utilization=float(entry["used_percent"]) / 100,
            resets_at=datetime.fromtimestamp(float(entry["resets_at"]), tz=UTC),
        )
    except KeyError, TypeError, ValueError, OverflowError, OSError:
        return None


def _name(limit: str, minutes: int) -> str:
    """`codex_five_hour`, `codex_weekly`, else `codex_<n>m`; another limit's have its id between: `codex_<id>_weekly`."""
    name = f"{CODEX}_{minutes}m"
    for known, length in LENGTHS.items():
        if abs(minutes - length) <= length * LENGTH_TOLERANCE:
            name = known
    own = limit.removeprefix(CODEX).strip("_")
    return f"{CODEX}_{own}{name.removeprefix(CODEX)}" if own else name
