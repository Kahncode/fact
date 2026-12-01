"""
A runner's capacity: one usage read per account for the whole factory, and every runner pauses from the stored windows.

Several runners (`Advertiser`s: two worker generations and a cloud runner) share the real API app; the usage endpoint
is a fake counting its calls, and the clock, the API's included, is a fake the test moves.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.core.claude_usage import ClaudeUsage, UsageRefusedError, UsageWindow
from fact.core.settings import ClaudeSettings
from fact.core.usage_reserve import RESET_MARGIN
from fact.worker.capacity import Advertiser
from fact.worker.slots import POLL_S, Slots, SlotsFullError
from fact.worker.usage_account import Account
from httpx import AsyncClient

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
RESET = NOW + timedelta(hours=1)
ROUND = timedelta(seconds=30)  # `HEARTBEAT_S`
ACCOUNT = "claude-0b7c3e2a-1111-4222-8333-944455556666"


def _five_hour(utilization: float) -> ClaudeUsage:
    return ClaudeUsage(windows=(UsageWindow(name="five_hour", utilization=utilization, resets_at=RESET),))


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class Endpoint:
    """The account's usage endpoint: counts its calls; `refusals` are raised first, one per call."""

    def __init__(self, clock: Clock, usage: ClaudeUsage) -> None:
        self.clock, self.usage, self.calls = clock, usage, []
        self.refusals: list[UsageRefusedError] = []

    def login(self) -> FakeLogin:
        return FakeLogin(self)


class FakeLogin:
    def __init__(self, endpoint: Endpoint) -> None:
        self._endpoint = endpoint

    def identify(self) -> tuple[str, bool]:
        return ACCOUNT, True

    def read(self) -> ClaudeUsage:
        self._endpoint.calls.append(self._endpoint.clock.now)
        if self._endpoint.refusals:
            raise self._endpoint.refusals.pop(0)
        return self._endpoint.usage


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr("fact.api.routers.usage.utcnow", fake)
    return fake


def _runner(tmp_path: Path, client: AsyncClient, clock: Clock, login: FakeLogin, name: str) -> Advertiser:
    slots = Slots("local", 2, tmp_path / f"{name}.json")
    account = Account(ClaudeSettings(), login)  # type: ignore[arg-type] - the fake login
    return Advertiser(client, "http://test", name, {"local": slots}, account, clock=clock)


def _runners(tmp_path: Path, client: AsyncClient, clock: Clock, endpoint: Endpoint) -> list[Advertiser]:
    """Return the newest generation's runner, a draining generation's (it claims no read) and the cloud runner."""
    runners = [_runner(tmp_path, client, clock, endpoint.login(), name) for name in ("gen-2", "gen-1", "cloud")]
    runners[1]._account.may_claim = lambda: False  # noqa: SLF001 - a newer generation runs on its machine
    return runners


async def _rounds(runners: list[Advertiser], clock: Clock, until: datetime) -> None:
    while clock.now < until:
        for runner in runners:
            await runner.sync_usage()
        clock.now += ROUND


async def test_the_endpoint_is_read_once_per_interval_for_every_runner_of_the_account(
    tmp_path: Path, client: AsyncClient, clock: Clock
) -> None:
    endpoint = Endpoint(clock, _five_hour(0.3))
    runners = _runners(tmp_path, client, clock, endpoint)

    await _rounds(runners, clock, NOW + timedelta(minutes=20))

    assert endpoint.calls == [NOW + timedelta(minutes=m) for m in (0, 5, 10, 15)]
    assert all(r._account.usage == endpoint.usage for r in runners)  # noqa: SLF001 - each took the stored windows


async def test_a_429_with_retry_after_stops_every_runner_reading_until_then(
    tmp_path: Path, client: AsyncClient, clock: Clock
) -> None:
    endpoint = Endpoint(clock, _five_hour(0.3))
    endpoint.refusals.append(UsageRefusedError("429 Too Many Requests", 429, retry_after=600))
    runners = _runners(tmp_path, client, clock, endpoint)

    await _rounds(runners, clock, NOW + timedelta(seconds=600))
    state = (await client.get(f"/api/v1/runner/usage/{ACCOUNT}")).json()
    await _rounds(runners, clock, NOW + timedelta(seconds=630))

    assert datetime.fromisoformat(state["next_read_at"]) == NOW + timedelta(seconds=600)
    assert "429" in state["last_error"]
    assert endpoint.calls == [NOW, NOW + timedelta(seconds=600)]


async def test_every_runner_pauses_from_the_stored_windows(tmp_path: Path, client: AsyncClient, clock: Clock) -> None:
    endpoint = Endpoint(clock, _five_hour(0.3))
    endpoint.refusals.append(UsageRefusedError("403 Forbidden", 403))  # the read fails: the stream's windows stand
    stepping, *others = _runners(tmp_path, client, clock, endpoint)
    others[0]._account.observe(_five_hour(0.2))  # noqa: SLF001 - its own memory: replaced by the stored windows

    await stepping.after_step(_five_hour(0.95))  # an agent step's stream: five_hour inside its 10% reserve
    for runner in others:
        await runner.sync_usage()

    assert len(endpoint.calls) == 1
    paused = [r.heartbeat()["paused_until"] for r in (stepping, *others)]
    assert paused == [(RESET + RESET_MARGIN).isoformat()] * 3
    assert all(r.heartbeat()["pools"][0]["free"] == 0 for r in (stepping, *others))
    clock.now = RESET + RESET_MARGIN  # the window reset: they take runs again together
    assert {r.heartbeat()["paused_until"] for r in (stepping, *others)} == {None}


async def test_inside_its_reserve_a_runner_polls_for_no_run_until_the_reset(tmp_path: Path) -> None:
    clock = Clock()
    account = Account(ClaudeSettings(), None)
    account.observe(_five_hour(0.95))
    slots = Slots("local", 2, tmp_path / "slots.json", paused=account.pauser(clock))

    assert slots.try_reserve() is None
    with pytest.raises(TimeoutError):  # the pool queue's worker waits in the gate: no poll is sent
        async with asyncio.timeout(3 * POLL_S):
            await slots.reserve()
    with pytest.raises(SlotsFullError):  # a poll already out when the pause began takes no run either
        slots.claim("run-1", "wf-1")
    with pytest.raises(SlotsFullError):  # nor a light workspace: past the cap, not past the reserve
        slots.claim("run-2", "wf-2", past_cap=True)

    clock.now = RESET + RESET_MARGIN
    assert slots.try_reserve() is not None
    slots.claim("run-1", "wf-1")
