"""
A runner's capacity: its account's usage reserve pauses it until the reset, and it advertises what it takes.

The API is an `httpx.MockTransport` recording each PUT; the clock is a fake the test moves.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fact.core.claude_usage import ClaudeUsage, UsageUnavailableError, UsageWindow
from fact.core.settings import ClaudeSettings
from fact.core.usage_reserve import RESET_MARGIN
from fact.worker.capacity import Account, Advertiser
from fact.worker.slots import POLL_S, Slots, SlotsFullError

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
RESET = NOW + timedelta(hours=1)


def _five_hour(utilization: float) -> ClaudeUsage:
    return ClaudeUsage(windows=(UsageWindow(name="five_hour", utilization=utilization, resets_at=RESET),))


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def _advertiser(tmp_path: Path, account: Account, clock: Clock, sent: list[tuple[str, dict]]) -> Advertiser:
    def handle(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    slots = Slots("local", 2, tmp_path / "slots.json")
    slots.claim("run-1", "wf-1")  # one workspace held: one slot free
    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return Advertiser(http, "http://api", "m1", {"local": slots}, account, clock=clock)


async def test_inside_its_reserve_a_runner_advertises_no_slot_until_the_reset(tmp_path: Path) -> None:
    clock, sent = Clock(), []
    account = Account(ClaudeSettings(), read=lambda: _five_hour(0.95))  # five_hour's reserve is 10%
    advertiser = _advertiser(tmp_path, account, clock, sent)

    await advertiser.after_step(ClaudeUsage())  # an agent step ended: read, report, advertise

    assert [path for path, _ in sent] == ["/api/v1/usage/claude", "/api/v1/runner/heartbeat"]
    assert sent[0][1]["windows"][0]["utilization"] == 0.95  # noqa: PLR2004
    paused = sent[1][1]
    assert paused["pools"] == [{"pool": "local", "slots": 2, "free": 0}]
    assert datetime.fromisoformat(paused["paused_until"]) == RESET + RESET_MARGIN

    clock.now = RESET + RESET_MARGIN  # the window reset: the runner takes runs again
    assert advertiser.heartbeat() == {
        "machine_id": "m1",
        "pools": [{"pool": "local", "slots": 2, "free": 1}],
        "paused_until": None,
    }


async def test_an_agent_steps_windows_pause_it_when_usage_cannot_be_read(tmp_path: Path) -> None:
    def unreadable() -> ClaudeUsage:
        msg = "403"
        raise UsageUnavailableError(msg)

    clock, sent = Clock(), []
    advertiser = _advertiser(tmp_path, Account(ClaudeSettings(), read=unreadable), clock, sent)

    await advertiser.after_step(_five_hour(0.97))  # the windows the session's stream reported

    assert sent[-1][1]["pools"][0]["free"] == 0
    assert sent[-1][1]["paused_until"] is not None


async def test_inside_its_reserve_a_runner_polls_for_no_run_until_the_reset(tmp_path: Path) -> None:
    clock = Clock()
    account = Account(ClaudeSettings(), read=None)
    account.observe(_five_hour(0.95))
    slots = Slots("local", 2, tmp_path / "slots.json", paused=account.pauser(clock))

    assert slots.try_reserve() is None
    with pytest.raises(TimeoutError):  # the pool queue's worker waits in the gate: no poll is sent
        async with asyncio.timeout(3 * POLL_S):
            await slots.reserve()
    with pytest.raises(SlotsFullError):  # a poll already out when the pause began takes no run either
        slots.claim("run-1", "wf-1")

    clock.now = RESET + RESET_MARGIN
    assert slots.try_reserve() is not None
    slots.claim("run-1", "wf-1")
