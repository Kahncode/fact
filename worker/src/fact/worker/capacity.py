"""
A runner's live capacity: its harness account's usage windows and the slots it advertises (`docs/spec/19-cloud.md`).

Usage limits belong to the harness account, and the runner enforces them. In M5 a runner holds one account, `claude`:
the Claude token in its `.env` (`CLAUDE_CODE_OAUTH_TOKEN`), else the local Claude Code login of its machine; with
`ANTHROPIC_API_KEY` set the harness bills the API and there are no windows to read. `Account` keeps the windows it
last saw, read every `USAGE_S` and after each agent step (which also merges the windows its stream reported), and says
until when its reserve pauses it (`fact.core.usage_reserve.paused_until`).

`Advertiser` reports them (`PUT /usage/claude`, keyed by account) and every `HEARTBEAT_S` advertises the runner's
capacity (`PUT /runner/heartbeat`): its machine id, and for each pool it serves its slots and the free ones (those no
workspace holds), none while the account is paused, with `paused_until`; meanwhile its slots poll for no run either
(`Account.pauser`). Once the reset has passed it advertises its free slots again, and the API, seeing the pool's
capacity come back, starts the next task. Unreadable usage is logged and the last windows seen stand. Nothing here is a run's state: a restarted runner reads the windows again.
"""

import asyncio
import os
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from fact.core.capacity import HEARTBEAT_S
from fact.core.claude_usage import ClaudeUsage, UsageUnavailableError, fetch_claude_usage, read_cli_token
from fact.core.logging import get_logger
from fact.core.settings import ClaudeSettings, Settings
from fact.core.usage_reserve import CLAUDE_ACCOUNT, paused_until
from fact.worker.slots import Slots

log = get_logger(__name__)

USAGE_S = 300.0  # how often the runner reads its account's usage windows, besides after each agent step
API_KEY_VAR = "ANTHROPIC_API_KEY"  # pragma: allowlist secret
API_PREFIX = "/api/v1"


def usage_reader(settings: Settings, environ: Mapping[str, str] = os.environ) -> Callable[[], ClaudeUsage] | None:
    """Return how to read the account's windows (blocking); None when the harness bills the API key instead."""
    if environ.get(API_KEY_VAR):
        return None
    token = settings.claude_code_oauth_token

    def read() -> ClaudeUsage:
        return fetch_claude_usage(token.get_secret_value() if token else read_cli_token())

    return read


class Account:
    """The runner's harness account: the usage windows it last saw, and until when its reserve pauses the runner."""

    name = CLAUDE_ACCOUNT

    def __init__(self, claude: ClaudeSettings, read: Callable[[], ClaudeUsage] | None) -> None:
        self._claude, self._read = claude, read
        self.usage = ClaudeUsage()

    def observe(self, usage: ClaudeUsage) -> None:
        """Take windows an agent step's stream reported, the newer winning by name."""
        self.usage = self.usage.merge(usage)

    async def refresh(self) -> None:
        """Read the account's windows now; unreadable usage is logged and the last windows seen stand."""
        if self._read is None:
            return
        try:
            self.observe(await asyncio.to_thread(self._read))
        except UsageUnavailableError as exc:
            log.warning("account_usage_unavailable", account=self.name, error=str(exc))

    def paused_until(self, now: datetime) -> datetime | None:
        return paused_until(self.usage, self._claude, now)

    def pauser(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> Callable[[], bool]:
        """Return whether the runner is paused now: what its `Slots` ask before polling (`fact.worker.slots`)."""
        return lambda: self.paused_until(clock()) is not None


class Advertiser:
    """Report the account's windows and advertise the runner's free slots on each pool it serves."""

    def __init__(  # noqa: PLR0913 - what a heartbeat is made of
        self,
        http: httpx.AsyncClient,
        api_url: str,
        machine_id: str,
        slots: Mapping[str, Slots],
        account: Account,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._http, self._base = http, api_url.rstrip("/") + API_PREFIX
        self._machine_id, self._slots, self._account, self._clock = machine_id, slots, account, clock

    def heartbeat(self) -> dict[str, Any]:
        """Return the heartbeat's body now: no free slot while the account is inside its reserve."""
        paused = self._account.paused_until(self._clock())
        pools = [
            {"pool": pool, "slots": s.size, "free": 0 if paused else s.open_slots()} for pool, s in self._slots.items()
        ]
        return {"machine_id": self._machine_id, "pools": pools, "paused_until": paused.isoformat() if paused else None}

    async def _put(self, what: str, path: str, body: dict[str, Any]) -> None:
        try:
            response = await self._http.put(self._base + path, json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("runner_report_failed", what=what, error=str(exc))

    async def beat(self) -> None:
        await self._put("heartbeat", "/runner/heartbeat", self.heartbeat())

    async def report_usage(self) -> None:
        windows = [w.model_dump(mode="json") for w in self._account.usage.windows]
        if windows:
            await self._put("usage", f"/usage/{self._account.name}", {"windows": windows})

    async def after_step(self, usage: ClaudeUsage) -> None:
        """After an agent step: take its windows, read the account's again, report them and advertise at once."""
        self._account.observe(usage)
        await self._account.refresh()
        await self.report_usage()
        await self.beat()

    async def run(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        """Read the usage every `USAGE_S` and advertise every `HEARTBEAT_S`, until cancelled."""
        next_read = monotonic()
        while True:
            try:
                if monotonic() >= next_read:
                    next_read = monotonic() + USAGE_S
                    await self._account.refresh()
                    await self.report_usage()
                await self.beat()
            except Exception:  # a bug here must not stop the heartbeats: the pool would lose this runner
                log.exception("runner_heartbeat_failed")
            await asyncio.sleep(HEARTBEAT_S)
