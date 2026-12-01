"""
Claude Code subscription usage: the 5-hour and weekly windows, and when they reset.

Two sources feed the same `ClaudeUsage` model:

- `fetch_claude_usage(token)` calls the account's usage endpoint with an OAuth token (the runner's, once the factory
  granted it the account's read: `fact.worker.capacity`). The endpoint is undocumented and may change.
- `parse_rate_limit_info(info)` reads the `rate_limit_event` that `claude -p --output-format stream-json` emits, which
  needs no token and costs nothing extra when a run is already in progress.

`ClaudeUsage.resume_at()` says when everything is below a threshold again, so a caller can sleep (or a workflow
can start a durable timer) until exactly then.

`ClaudeUsage.full(thresholds)` applies one threshold per window (the scheduler's reserves).

A refused read (`UsageRefusedError`) carries its status and the `Retry-After` it asked for, so the factory can stop
every runner of the account from reading until then (`fact.api.usage_reads`).

`read_cli_token()` reads the token Claude Code itself stored (a `claude setup-token` token is refused by the endpoint).
"""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
OAUTH_BETA = "oauth-2025-04-20"
OAUTH_WINDOWS = ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet")
MILLIS_THRESHOLD = 1e11  # an epoch above this (year 5138 in seconds) is in milliseconds
# an error result whose text matches this hit a usage or rate limit (also an API 429): wait, then resume
LIMIT_TEXT_RE = re.compile(r"usage limit|rate limit|limit reached|hit your limit", re.IGNORECASE)
LIMIT_FALLBACK = timedelta(minutes=30)  # how long to wait for a limit whose reset is unknown or already past


class UsageUnavailableError(Exception):
    """Usage could not be read (no or expired token, network error, unexpected response)."""


class UsageRefusedError(UsageUnavailableError):
    """
    The endpoint answered with an error status: 429 (read too often; `retry_after` in seconds when it said), 403.

    A 403 is what a `claude setup-token` token gets: it carries only the inference scope, not `user:profile`.
    """

    def __init__(self, message: str, status: int, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.status, self.retry_after = status, retry_after


def retry_after_s(value: str | None, now: datetime | None = None) -> float | None:
    """Seconds a `Retry-After` header asks to wait (a number of seconds or an HTTP date); None when absent or bad."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return max(0.0, (when - (now or datetime.now(UTC))).total_seconds())


def oauth_get(url: str, token: str, *, timeout: float = 15) -> Any:  # noqa: ANN401 - any JSON
    """
    GET one of the OAuth endpoints with the token; return its JSON (blocking).

    Raises `UsageRefusedError` for an error status, else `UsageUnavailableError` for any other failure.
    """
    request = urllib.request.Request(  # noqa: S310 - our https URLs only
        url, headers={"Authorization": f"Bearer {token}", "anthropic-beta": OAUTH_BETA, "User-Agent": "fact"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:  # before OSError: it is one
        msg = f"{url} answered {exc.code} {exc.reason}"
        raise UsageRefusedError(msg, exc.code, retry_after_s(exc.headers.get("Retry-After"))) from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:  # OSError covers URLError and timeouts
        msg = f"could not read {url}: {exc!r}"
        raise UsageUnavailableError(msg) from exc


class UsageWindow(BaseModel):
    """One usage window. `utilization` is 0..1; `rejected` means the account is already being refused."""

    model_config = ConfigDict(frozen=True)

    name: str
    utilization: float
    resets_at: datetime
    rejected: bool = False

    @field_validator("resets_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        """Take a reset time without an offset as UTC, so windows always compare."""
        return value if value.tzinfo else value.replace(tzinfo=UTC)

    def is_blocked(self, threshold: float) -> bool:
        return self.rejected or self.utilization >= threshold


class ClaudeUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    windows: tuple[UsageWindow, ...] = ()

    def blocked(self, threshold: float) -> tuple[UsageWindow, ...]:
        """Windows at or over the threshold (0..1), or already rejecting."""
        return tuple(w for w in self.windows if w.is_blocked(threshold))

    def full(self, thresholds: Mapping[str, float]) -> tuple[UsageWindow, ...]:
        """Windows at or over their own threshold (0..1; 1.0 for a window not listed), or already rejecting."""
        return tuple(w for w in self.windows if w.is_blocked(thresholds.get(w.name, 1.0)))

    def resume_at(self, threshold: float, margin: timedelta = timedelta(seconds=90)) -> datetime | None:
        """When every blocked window has reset (plus a margin); None when nothing is blocked."""
        blocked = self.blocked(threshold)
        return max(w.resets_at for w in blocked) + margin if blocked else None

    def merge(self, newer: ClaudeUsage) -> ClaudeUsage:
        """Windows by name, the newer one winning; windows only in `self` are kept."""
        by_name = {w.name: w for w in (*self.windows, *newer.windows)}
        return ClaudeUsage(windows=tuple(by_name.values()))

    def summary(self) -> str:
        return ", ".join(f"{w.name} {w.utilization:.0%}" for w in self.windows) or "unknown"


def _oauth_window(name: str, entry: dict[str, Any]) -> UsageWindow | None:
    """One endpoint window. None for a window without a reset time that is not full (nothing to wait for)."""
    percent = float(entry["utilization"])  # 0..100 here, unlike the stream's 0..1
    if entry.get("resets_at") is None:
        if percent >= 100:  # noqa: PLR2004
            msg = f"{name} is full but has no reset time"
            raise ValueError(msg)
        return None
    return UsageWindow(name=name, utilization=percent / 100, resets_at=datetime.fromisoformat(entry["resets_at"]))


def parse_oauth_usage(payload: dict[str, Any]) -> ClaudeUsage:
    """Parse the usage endpoint response (utilization is a percent there)."""
    windows = []
    for name in OAUTH_WINDOWS:
        entry = payload.get(name)
        if not isinstance(entry, dict):
            continue
        try:
            window = _oauth_window(name, entry)
        except (KeyError, TypeError, ValueError) as exc:
            msg = f"unexpected usage entry for {name}: {exc!r}"
            raise UsageUnavailableError(msg) from exc
        if window:
            windows.append(window)
    if not windows:
        msg = "usage response has no known windows"
        raise UsageUnavailableError(msg)
    return ClaudeUsage(windows=tuple(windows))


def _stream_window(name: str, w: dict[str, Any]) -> UsageWindow | None:
    """One stream window; None when it is malformed or has no reset time."""
    try:
        resets = float(w["resetsAt"])
        resets = resets / 1000 if resets > MILLIS_THRESHOLD else resets
        return UsageWindow(
            name=name,
            utilization=float(w.get("utilization") or 0.0),
            resets_at=datetime.fromtimestamp(resets, tz=UTC),
            rejected=w.get("status") == "rejected",
        )
    except KeyError, TypeError, ValueError, OverflowError, OSError:
        return None


def parse_rate_limit_info(info: dict[str, Any]) -> ClaudeUsage:
    """Parse `rate_limit_event.rate_limit_info` from Claude Code's stream-json output (empty when it has no windows)."""
    raw = info.get("unifiedWindows")
    entries = raw.items() if isinstance(raw, dict) else ()
    windows = (_stream_window(name, w) for name, w in entries if isinstance(w, dict))
    return ClaudeUsage(windows=tuple(w for w in windows if w))


def fetch_claude_usage(token: str, *, timeout: float = 15) -> ClaudeUsage:
    """Read the account's usage windows with an OAuth token (blocking; use `asyncio.to_thread` in async code)."""
    payload = oauth_get(USAGE_URL, token, timeout=timeout)
    if not isinstance(payload, dict):
        msg = "usage response is not an object"
        raise UsageUnavailableError(msg)
    return parse_oauth_usage(payload)


def read_cli_token(config_dir: Path | None = None) -> str:
    """
    Read the access token the local Claude Code login stored in `<config dir>/.credentials.json`.

    It is short-lived and only the `claude` CLI refreshes it. Not available where the CLI keeps credentials in a
    keychain (macOS).
    """
    folder = config_dir or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        oauth = json.loads((folder / ".credentials.json").read_text(encoding="utf-8"))["claudeAiOauth"]
        token, expires_ms = str(oauth["accessToken"]), float(oauth.get("expiresAt") or 0)
    except (OSError, KeyError, TypeError, ValueError) as exc:  # ValueError covers bad JSON, UTF-8 and numbers
        msg = f"no Claude Code credentials in {folder}"
        raise UsageUnavailableError(msg) from exc
    if expires_ms and expires_ms / 1000 < time.time():
        msg = "the stored Claude Code token has expired; run `claude` once to refresh it"
        raise UsageUnavailableError(msg)
    return token
