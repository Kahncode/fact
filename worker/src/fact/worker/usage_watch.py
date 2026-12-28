"""
A runner's usage watch: it pauses its pools once its Claude or Codex account reaches its reserve (`runner-pools.md`).

Usage limits are the runner's business: the factory stores no window and never reads a Claude credential. Every
runner process on a machine, a draining generation's included, learns its account's windows

- from the stream of every agent step it runs (`observe`, called by `capacity.Advertiser.after_step`): what a step saw
  is fresh whichever generation ran it, and while versions drain the older generations run much of the agent work, so
  each one acts on what its own steps report; and
- with `claude.usage_source: login`, also from the usage endpoint, read only by the newest generation's runner
  (`newest`, `generation.still_newest`, so the machine reads it once), with this machine's own Claude Code login
  (`read_cli_token`, never the `CLAUDE_CODE_OAUTH_TOKEN` the agents run with, which cannot read it), at most every
  `READ_INTERVAL`; a refusal backs off locally (`Retry-After`, else `READ_INTERVAL` doubled per refusal in a row, at
  most `MAX_BACKOFF`).

When a window reaches `1 - reserve`, its own account's (`claude.reserve`, `codex.reserve`, `fact.core.usage_reserve`:
by default 90% of a five-hour window and 95% of a longer one fact knows, over the windows the plan has), as the settings were read last, it writes a pause for every pool it serves (`PUT /api/v1/pools/{project}/{pool}/pause`; they share the machine's account) until that
window's reset plus `RESET_MARGIN`, with the windows and their utilization as the reason, then sleeps until the pause
ends: it neither reads nor writes meanwhile. A session the account refused (`refused`, a `Refusal` from any harness that
reports one) pauses them too, until the limit's reset plus `RESET_MARGIN`, else for `REFUSED_PAUSE`; the run waits for
it and resumes the session (`fact.sdk.pool_holds`). A pause not written to every pool is written again each round. Several runners writing is harmless: a runner only moves a pause's end
later, never earlier. With `ANTHROPIC_API_KEY` and no `CLAUDE_CODE_OAUTH_TOKEN` Claude Code bills the API: no Claude window
is read or watched, and a Codex subscription's still are. A Codex session signed in with `CODEX_API_KEY` reports none.
Pools served by other runners on the same subscription are paused by those runners, which see the same windows in
their own steps (A runner pool can be paused).
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from fact.core import claude_usage
from fact.core.api_paths import api_path
from fact.core.claude_usage import ClaudeUsage, UsageRefusedError, UsageUnavailableError
from fact.core.harness_protocol import HarnessResult
from fact.core.logging import get_logger
from fact.core.runner_auth import MACHINE_HEADER
from fact.core.settings import Settings
from fact.core.subscription_usage import SubscriptionUsage
from fact.core.usage_reserve import RESET_MARGIN, Reserves, full_reason, paused_until, reserve_windows

log = get_logger(__name__)

API_KEY_VAR = "ANTHROPIC_API_KEY"
TOKEN_VAR = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - a secret's name, never a value
READ_INTERVAL = timedelta(minutes=5)  # the usage endpoint is read at most this often
MAX_BACKOFF = timedelta(hours=1)  # the longest wait after refused reads
REFUSED_PAUSE = timedelta(hours=1)  # how long a refused session pauses the pools when its harness gave no reset
REFUSED_REASON = "the account's usage limit refused a session"


@dataclass(frozen=True)
class Refusal:
    """A session the account's usage limit refused (`rate_limited`): when the limit resets, when its harness said."""

    resets_at: datetime | None = None


# what an agent step hands the runner: the windows its session saw, and its refusal (None: it was not refused)
type OnUsage = Callable[[SubscriptionUsage, Refusal | None], Awaitable[None]]


async def report_usage(log_line: Callable[[str], None], result: HarnessResult, on_usage: OnUsage | None) -> None:
    """Log the windows an agent session saw, and hand them to the runner's watch with its refusal, when it has one."""
    if result.usage_windows.seen:
        log_line(f"usage windows: {result.usage_windows.summary()}")
    if on_usage is not None:
        refusal = Refusal(result.limit_resets_at) if result.end == "rate_limited" else None
        await on_usage(result.usage_windows, refusal)


def read_login_usage() -> ClaudeUsage:
    """Read the account's windows with this machine's Claude Code login (blocking); never the `.env` token."""
    return claude_usage.fetch_claude_usage(claude_usage.read_cli_token())


def backoff(failures: int, retry_after: float | None) -> timedelta:
    """Return the wait after `failures` failed reads in a row: `Retry-After` when given, else the doubled interval."""
    if retry_after is not None:
        return max(timedelta(seconds=retry_after), READ_INTERVAL)
    return min(READ_INTERVAL * 2 ** max(failures, 0), MAX_BACKOFF)


def bills_api(secrets: Mapping[str, str]) -> bool:
    """Whether Claude Code bills the API key: held without the subscription's token, which it prefers."""
    return bool(secrets.get(API_KEY_VAR)) and not secrets.get(TOKEN_VAR)


class UsageWatch:
    """Pause the runner's pools once its account reaches its reserve; only the newest generation's reads the endpoint."""

    def __init__(  # noqa: PLR0913 - what the watch reads and where it writes
        self,
        http: httpx.AsyncClient,
        api_url: str,
        machine_id: str,
        pools: Sequence[str],
        settings: Callable[[], Settings],
        *,
        newest: Callable[[], bool] = lambda: True,
        watch_claude: bool = True,
        read: Callable[[], ClaudeUsage] = read_login_usage,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._http, self._base, self._machine_id = http, api_path(api_url), machine_id
        # the pools it pauses, by key: the runner's own list, so a pool it serves later is paused too
        self._pools, self._read, self._clock = pools, read, clock
        self._settings = settings  # as read last: a reserve changed holds from the next decision
        self._watch_claude = watch_claude  # False: an API key pays for Claude, only a Codex subscription is watched
        self.newest = newest  # whether it reads the endpoint, set once it knows its generation (`still_newest`)
        self.usage = SubscriptionUsage()
        self.paused_until: datetime | None = None  # the pause it wrote: no read nor write before then
        self._refused_until: datetime | None = None  # a refused session's pause, until written and over
        self._next_read: datetime | None = None
        self._failures = 0

    def _active(self, now: datetime) -> bool:
        """Whether the watch may act now: not inside its own pause."""
        if self.paused_until is not None and now < self.paused_until:
            return False
        if self.paused_until is not None:  # the pause ended: what it saw before is stale
            self.paused_until, self.usage, self._refused_until = None, SubscriptionUsage(), None
        return True

    async def observe(self, usage: SubscriptionUsage) -> None:
        """Take the windows an agent step's stream reported, and pause the pools if one reached the reserve."""
        if not self._watch_claude:
            usage = SubscriptionUsage(codex=usage.codex)
        if not usage.seen or not self._active(self._clock()):
            return
        self.usage = self.usage.merge(usage)
        await self._decide()

    async def refused(self, refusal: Refusal) -> None:
        """
        Pause the pools after a session the account refused: until its reset (plus the margin), else `REFUSED_PAUSE`.

        Even inside its own pause, which only moves later: the account refused before the reset it expected. Not where an
        API key pays for Claude, as a refusal does not say whose it is: a used up Codex window pauses by itself.
        """
        if not self._watch_claude:
            return
        now = self._clock()
        resets = refusal.resets_at
        until = resets + RESET_MARGIN if resets is not None and resets + RESET_MARGIN > now else now + REFUSED_PAUSE
        if self.paused_until is not None and until <= self.paused_until:
            return
        self._refused_until = max(until, self._refused_until or until)
        await self._decide()

    async def round(self) -> None:
        """One round: with `usage_source: login`, read the endpoint when due; pause the pools if a window is full."""
        now = self._clock()
        if not self._active(now):
            return
        due = self._next_read is None or now >= self._next_read
        if self._watch_claude and self._settings().claude.usage_source == "login" and due and self.newest():
            await self._read_login(now)
        await self._decide()

    async def _read_login(self, now: datetime) -> None:
        try:
            read = await asyncio.to_thread(self._read)
        except UsageUnavailableError as exc:
            self._failures += 1
            retry_after = exc.retry_after if isinstance(exc, UsageRefusedError) else None
            wait = backoff(self._failures, retry_after)
            self._next_read = now + wait
            log.warning("usage_read_failed", error=str(exc), failures=self._failures, next_read=self._next_read)
            return
        self._failures, self._next_read = 0, now + READ_INTERVAL
        self.usage = self.usage.merge(SubscriptionUsage(claude=read))

    async def _decide(self) -> None:
        now, settings = self._clock(), self._settings()
        reserves = Reserves(settings.claude.reserve, settings.codex.reserve)
        full = paused_until(self.usage, reserves, now)
        refused = self._refused_until if self._refused_until is not None and self._refused_until > now else None
        if full is None and refused is None:
            return
        until = max(at for at in (full, refused) if at is not None)
        reasons = [full_reason(reserve_windows(self.usage, reserves))] if full is not None else []
        reason = "; ".join([*reasons, *([REFUSED_REASON] if refused is not None else [])])
        written = [await self._write(pool, until, reason) for pool in self._pools]
        if all(written):  # one not written: the next round writes again (a runner only moves the end later)
            self.paused_until = until
            log.info("pools_paused", pools=list(self._pools), until=until.isoformat(), reason=reason)

    async def _write(self, pool: str, until: datetime, reason: str) -> bool:
        body = {"until": until.isoformat(), "reason": reason[:2000]}
        try:
            response = await self._http.put(
                f"{self._base}/pools/{pool}/pause", json=body, headers={MACHINE_HEADER: self._machine_id}
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("pool_pause_failed", pool=pool, error=str(exc))
            return False
        return True
