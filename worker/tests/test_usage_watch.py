"""
A runner's usage watch: at the reserve or a refused session it pauses every pool it serves until the reset, then rests.

The API is a fake counting the pauses written; the usage endpoint a fake counting its reads; the clock a fake the test
moves.
"""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fact.core import claude_usage
from fact.core.claude_usage import ClaudeUsage, UsageRefusedError, UsageWindow
from fact.core.settings_sections import ClaudeSettings
from fact.core.usage_reserve import RESET_MARGIN
from fact.worker.usage_watch import REFUSED_PAUSE, REFUSED_REASON, Refusal, UsageWatch, bills_api, read_login_usage

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
RESET = NOW + timedelta(hours=1)
ROUND = timedelta(seconds=30)  # `HEARTBEAT_S`
POOLS = ["docker", "local"]


def _window(name: str, utilization: float, resets_at: datetime = RESET) -> ClaudeUsage:
    return ClaudeUsage(windows=(UsageWindow(name=name, utilization=utilization, resets_at=resets_at),))


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class Endpoint:
    """The usage endpoint: counts its reads; `refusals` are raised first, one per read."""

    def __init__(self, clock: Clock, usage: ClaudeUsage) -> None:
        self.clock, self.usage, self.reads = clock, usage, []
        self.refusals: list[UsageRefusedError] = []

    def __call__(self) -> ClaudeUsage:
        self.reads.append(self.clock.now)
        if self.refusals:
            raise self.refusals.pop(0)
        return self.usage


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def api() -> AsyncIterator[tuple[httpx.AsyncClient, list[tuple[str, dict, str]]]]:
    """Yield a fake API recording each call as (path, body, machine header)."""
    calls: list[tuple[str, dict, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.content), request.headers.get("x-fact-machine-id", "")))
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        yield http, calls


def _watch(http: httpx.AsyncClient, clock: Clock, source: str = "stream", **kwargs: object) -> UsageWatch:
    claude = ClaudeSettings(usage_source=source)  # the default reserve: five_hour 10%, weekly 5%
    return UsageWatch(http, "http://api.test", "pc-1", POOLS, claude, clock=clock, **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(("window", "full"), [("five_hour", 0.90), ("seven_day", 0.95), ("seven_day_opus", 0.95)])
async def test_a_window_at_its_reserve_pauses_every_pool_until_its_reset_then_nothing_is_called(
    api: tuple[httpx.AsyncClient, list], clock: Clock, window: str, full: float
) -> None:
    http, calls = api
    endpoint = Endpoint(clock, _window(window, full))
    watch = _watch(http, clock, "login", read=endpoint)

    await watch.observe(_window(window, full - 0.01))
    assert calls == []  # below the reserve: nothing written

    await watch.observe(_window(window, full))

    until = (RESET + RESET_MARGIN).isoformat()
    assert [(path, body["until"], machine) for path, body, machine in calls] == [
        ("/api/v1/pools/docker/pause", until, "pc-1"),
        ("/api/v1/pools/local/pause", until, "pc-1"),
    ]
    assert calls[0][1]["reason"].startswith(f"{window} {full:.0%}")
    while clock.now < RESET + RESET_MARGIN:  # until the pause ends: no read, no write
        await watch.observe(_window(window, 1.0))
        await watch.round()
        clock.now += ROUND
    assert (len(calls), endpoint.reads) == (2, [])

    endpoint.usage = _window(window, 0.01, RESET + timedelta(hours=5))
    await watch.round()  # the pause ended: it reads again, and the window is low
    assert (len(calls), endpoint.reads) == (2, [clock.now])


async def test_with_usage_source_login_the_endpoint_is_read_at_most_every_5_minutes_honouring_retry_after(
    api: tuple[httpx.AsyncClient, list], clock: Clock
) -> None:
    http, calls = api
    endpoint = Endpoint(clock, _window("five_hour", 0.3))
    endpoint.refusals.append(UsageRefusedError("429 Too Many Requests", 429, retry_after=1200))
    watch = _watch(http, clock, "login", read=endpoint)

    while clock.now < NOW + timedelta(minutes=30):
        await watch.round()
        clock.now += ROUND

    assert endpoint.reads == [NOW + timedelta(minutes=m) for m in (0, 20, 25)]
    assert calls == []


async def test_with_usage_source_stream_the_endpoint_is_never_read(
    api: tuple[httpx.AsyncClient, list], clock: Clock
) -> None:
    http, calls = api
    endpoint = Endpoint(clock, _window("five_hour", 0.99))
    watch = _watch(http, clock, "stream", read=endpoint)

    for _ in range(20):
        await watch.round()
        clock.now += ROUND

    assert (endpoint.reads, calls) == ([], [])


def test_the_login_read_uses_the_machines_claude_code_login_never_the_env_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "env-token")
    tokens: list[str] = []
    monkeypatch.setattr(claude_usage, "read_cli_token", lambda: "cli-login-token")
    monkeypatch.setattr(claude_usage, "fetch_claude_usage", lambda token: tokens.append(token) or ClaudeUsage())

    read_login_usage()

    assert tokens == ["cli-login-token"]


async def test_a_draining_generations_runner_pauses_from_its_steps_but_never_reads_the_endpoint(
    api: tuple[httpx.AsyncClient, list], clock: Clock
) -> None:
    http, calls = api
    endpoint = Endpoint(clock, _window("five_hour", 0.3))
    draining = _watch(http, clock, "login", read=endpoint, newest=lambda: False)

    await draining.round()
    await draining.observe(_window("five_hour", 0.9))

    assert endpoint.reads == []
    assert [path for path, _, _ in calls] == ["/api/v1/pools/docker/pause", "/api/v1/pools/local/pause"]


async def test_an_api_key_runner_neither_reads_nor_writes(api: tuple[httpx.AsyncClient, list], clock: Clock) -> None:
    http, calls = api
    endpoint = Endpoint(clock, _window("five_hour", 1.0))
    api_key = _watch(http, clock, "login", read=endpoint, enabled=not bills_api({"ANTHROPIC_API_KEY": "sk"}))

    await api_key.round()
    await api_key.observe(_window("five_hour", 1.0))

    assert (endpoint.reads, calls) == ([], [])
    assert not bills_api({"ANTHROPIC_API_KEY": "sk", "CLAUDE_CODE_OAUTH_TOKEN": "t"})  # the subscription is used


@pytest.mark.parametrize(
    ("resets_at", "until"), [(RESET, RESET + RESET_MARGIN), (None, NOW + REFUSED_PAUSE)], ids=["reset", "unknown"]
)
async def test_a_refused_session_pauses_every_pool_until_the_reset_even_inside_an_earlier_pause(
    api: tuple[httpx.AsyncClient, list], clock: Clock, resets_at: datetime | None, until: datetime
) -> None:
    http, calls = api
    watch = _watch(http, clock)
    await watch.observe(_window("five_hour", 0.95, NOW + timedelta(minutes=10)))  # its own pause, ending sooner

    await watch.refused(Refusal(resets_at))
    await watch.refused(Refusal(resets_at))  # a second refusal before then writes nothing more

    assert [(path, body["until"]) for path, body, _ in calls[2:]] == [
        ("/api/v1/pools/docker/pause", until.isoformat()),
        ("/api/v1/pools/local/pause", until.isoformat()),
    ]
    assert REFUSED_REASON in calls[-1][1]["reason"]
