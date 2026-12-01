"""
A runner's live capacity: its harness account's usage windows and the slots it advertises (`docs/spec/19-cloud.md`).

Usage limits belong to the harness account, and the runner enforces them from the windows the factory database holds
(`fact.worker.usage_account.Account`). In M5 a runner holds one Claude account: the token in its `.env`
(`CLAUDE_CODE_OAUTH_TOKEN`), else the local Claude Code login of its machine; with `ANTHROPIC_API_KEY` set the harness
bills the API and there are no windows.

`Advertiser` runs one round every `HEARTBEAT_S`: it reads the account's stored windows (`GET /runner/usage/<account>`),
and when they are due for a read, claims it (`POST /runner/usage/<account>/claim`), granted to one caller per
interval for the whole factory; only the winner calls the usage endpoint, then writes the windows with the read's
outcome (`PUT /usage/<account>`; a 429's `Retry-After` stops every runner reading until then). Then it advertises the
runner's capacity (`PUT /runner/heartbeat`): its machine id, and for each pool it serves its slots and the free ones
(those no workspace holds), none while the account is paused, with `paused_until`, or while the pool is held (Docker
unavailable on a `docker` pool, `docker_watch.py`), with the reason as its `hold`; meanwhile its slots poll for no run
either (`Account.pauser`). After each agent step it writes the windows the step's stream reported the same way and
runs a round at once. An API out of reach is logged and the last windows seen stand. Nothing here is a run's state.
"""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import httpx
from fact.core.capacity import HEARTBEAT_S
from fact.core.claude_usage import ClaudeUsage, UsageWindow
from fact.core.logging import get_logger
from fact.worker.slots import Slots
from fact.worker.usage_account import Account

log = get_logger(__name__)

API_PREFIX = "/api/v1"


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
        holds: Mapping[str, str] | None = None,
    ) -> None:
        self._http, self._base = http, api_url.rstrip("/") + API_PREFIX
        self._machine_id, self._slots, self._account, self._clock = machine_id, slots, account, clock
        self._holds = holds if holds is not None else {}  # pool to why it takes no run (`docker_watch.DockerWatch`)

    def heartbeat(self) -> dict[str, Any]:
        """Return the heartbeat's body now: no free slot while the account is inside its reserve or a pool is held."""
        paused = self._account.paused_until(self._clock())
        pools = [
            {
                "pool": pool,
                "slots": s.size,
                "free": 0 if paused or pool in self._holds else s.open_slots(),
                "hold": self._holds.get(pool),
            }
            for pool, s in self._slots.items()
        ]
        return {"machine_id": self._machine_id, "pools": pools, "paused_until": paused.isoformat() if paused else None}

    async def _send(self, what: str, method: str, path: str, body: dict[str, Any] | None = None) -> Any:  # noqa: ANN401
        """Call the API; return the response's JSON, None when it failed (logged)."""
        try:
            response = await self._http.request(method, self._base + path, json=body)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("runner_report_failed", what=what, error=str(exc))
            return None

    async def beat(self) -> None:
        await self._send("heartbeat", "PUT", "/runner/heartbeat", self.heartbeat())

    async def _write(self, name: str, windows: Sequence[UsageWindow], read: dict[str, Any] | None = None) -> None:
        """Write windows (and a read's outcome) to the account's rows; take the stored windows it returns."""
        body: dict[str, Any] = {"windows": [w.model_dump(mode="json") for w in windows]}
        if read is not None:
            body["read"] = read
        rows = await self._send("usage", "PUT", f"/usage/{name}", body)
        if isinstance(rows, list):
            self._account.store(rows)

    async def sync_usage(self) -> None:
        """Take the account's stored windows; when a read is due, claim it and, if granted, read and write them."""
        now = self._clock()
        name = await self._account.resolve(now)
        if name is None:
            return
        state = await self._send("usage state", "GET", f"/runner/usage/{name}")
        if not isinstance(state, dict):
            return
        self._account.store(state["windows"])
        if not self._account.wants_read(state, now):
            return
        claim = await self._send("usage claim", "POST", f"/runner/usage/{name}/claim")
        if isinstance(claim, dict) and claim.get("granted"):
            usage, outcome = await self._account.read()
            await self._write(name, usage.windows, outcome)

    async def after_step(self, usage: ClaudeUsage) -> None:
        """After an agent step: write the windows its stream reported, run a round of usage and advertise at once."""
        self._account.observe(usage)  # pauses at once, even with the API out of reach
        name = await self._account.resolve(self._clock())
        if name is not None and usage.windows:
            await self._write(name, usage.windows)
        await self.sync_usage()
        await self.beat()

    async def run(self) -> None:
        """Each `HEARTBEAT_S`: a round of usage, then advertise, until cancelled."""
        while True:
            try:
                await self.sync_usage()
                await self.beat()
            except Exception:  # a bug here must not stop the heartbeats: the pool would lose this runner
                log.exception("runner_heartbeat_failed")
            await asyncio.sleep(HEARTBEAT_S)
