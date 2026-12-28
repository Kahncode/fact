"""
A running runner reads its runner home again (`runner_config`): a pool joined is served, one left is not.

It reads as soon as a home file's time changes (`HomeWatch`, `keep_reading`), else every `READ_AGAIN_S`; a read that
changed its settings wakes its heartbeat, and one that added a pool its config round too.

The home is a real `fact.yaml` and `.env` read through `Settings`, as `fact runner join` and `leave` write them; the
runner asks the API nothing about its pools, so the API is a stand-in that refuses every call.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import yaml
from fact.core.codex_usage import CodexUsage, CodexWindow
from fact.core.runner_auth import POOL_TOKENS_HEADER
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.subscription_usage import SubscriptionUsage
from fact.worker.capacity import Advertiser
from fact.worker.machine_slots import MachineSlots
from fact.worker.runner_config import READ_AGAIN_S, HomeWatch, Wakes, keep_reading, read_again, set_credential
from fact.worker.runner_pools import RunnerPools
from fact.worker.secrets import runner_secrets
from fact.worker.slots import Slots
from fact.worker.usage_watch import UsageWatch
from fact.worker.wake import Wake

API = "http://api.test"


def _answer(request: httpx.Request) -> httpx.Response:
    raise AssertionError(request.url)  # a runner reads nothing of its pools from the factory


def _write_home(home: Path, pools: dict[str, str], *, slots: int = 1) -> None:
    """Write the home as `join` leaves it: each pool's entry in `fact.yaml`, its token in `.env`."""
    entries, env = [], []
    for n, (pool, token) in enumerate(pools.items(), start=1):
        entries.append({"pool": pool, "token_env": f"FACT_POOL_TOKEN_{n}"})
        env.append(f"FACT_POOL_TOKEN_{n}={token}\n")
    config = {"data_dir": str(home), "api": {"url": API}, "runner": {"slots": slots, "pools": entries}}
    (home / "fact.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    (home / ".env").write_text("".join(env), encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "runner hömé"
    folder.mkdir()
    monkeypatch.setenv(CONFIG_VAR, str(folder / "fact.yaml"))
    reset_settings()
    return folder


async def _woken(wake: Wake) -> bool:
    """Whether `wake` was set: its sleep of an hour returns at once."""
    try:
        async with asyncio.timeout(0.05):  # set: returns at once
            await wake.sleep(3600)
    except TimeoutError:
        return False
    return True


def test_an_unchanged_home_is_read_again_only_every_read_again_s(home: Path) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    watch = HomeWatch(home, 0.0)

    assert not any(watch.due(float(second)) for second in range(1, int(READ_AGAIN_S)))
    assert watch.due(READ_AGAIN_S)  # the read every minute, with no time changed
    assert not watch.due(READ_AGAIN_S + 1)


@pytest.mark.parametrize(
    "change",
    ["fact.yaml", "fact.local.yaml added", ".env", "pools/acme.docker.env added", "pools/acme.docker.env removed"],
)
def test_a_home_file_changed_added_or_removed_is_read_at_the_next_look(home: Path, change: str) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    (home / "pools").mkdir()
    pool_env = home / "pools" / "acme.docker.env"
    if change.endswith("removed"):
        pool_env.write_text("A=1\n", encoding="utf-8")
    watch = HomeWatch(home, 0.0)
    assert not watch.due(1.0)

    if change == "fact.yaml":
        _write_home(home, {"acme/docker": "tok-acme", "beta/box": "tok-beta"})
    elif change == "fact.local.yaml added":  # a checkout's, which `fact runner join --dev` writes
        (home / "fact.local.yaml").write_text("runner: {slots: 2}\n", encoding="utf-8")
    elif change == ".env":
        (home / ".env").write_text("FACT_POOL_TOKEN_1=tok-acme\nSHARED=1\n", encoding="utf-8")
    elif change.endswith("added"):
        pool_env.write_text("A=1\n", encoding="utf-8")
    else:
        pool_env.unlink()

    assert watch.due(2.0)
    assert not watch.due(3.0)  # read once: the same times read nothing more


class _StopError(Exception):
    pass


@pytest.mark.parametrize("while_loading", [False, True])  # joined before the runner looks, as its projects load
async def test_a_pool_joined_while_it_runs_is_read_within_a_look_and_wakes_its_heartbeat_and_config_round(
    home: Path, *, while_loading: bool
) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    looks: list[float] = []

    def join() -> None:
        _write_home(home, {"acme/docker": "tok-acme", "beta/box": "tok-beta"})

    async def sleep(seconds: float) -> None:  # one look: `join` writes the home before it, the next one stops
        looks.append(seconds)
        if len(looks) > 1:
            raise _StopError
        if not while_loading:
            join()

    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as http:
        watch, settings = HomeWatch(home, 0.0), Settings()
        set_credential(http, settings, "pc")
        pools = RunnerPools(settings, None)
        pools.start()
        if while_loading:
            join()
        heartbeat, config = Wake(), Wake()
        wakes = Wakes(heartbeat=heartbeat, config=config)
        with pytest.raises(_StopError):
            await keep_reading(pools, http, "pc", Settings, wakes=wakes, watch=watch, sleep=sleep, clock=lambda: 0.0)

    assert pools.served == ["acme/docker", "beta/box"]  # read with the clock still at its start
    assert all(seconds <= 1 for seconds in looks)
    assert await _woken(heartbeat)
    assert await _woken(config)


async def test_new_slots_wake_the_heartbeat_alone(home: Path) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    settings = Settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as http:
        set_credential(http, settings, "pc")
        pools = RunnerPools(settings, None)
        pools.start()
        heartbeat, config = Wake(), Wake()
        _write_home(home, {"acme/docker": "tok-acme"}, slots=3)  # `fact runner configure --slots 3`

        assert not await read_again(pools, http, "pc", Settings, wakes=Wakes(heartbeat, config))

    assert pools.machine.size == 3  # noqa: PLR2004
    assert await _woken(heartbeat)
    assert not await _woken(config)  # no pool added: no project to load


async def test_a_reserve_changed_alone_wakes_the_heartbeat_and_holds_the_usage_seen_before(home: Path) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    paused: list[str] = []

    def pause(request: httpx.Request) -> httpx.Response:
        paused.append(request.url.path)
        return httpx.Response(204)

    settings = Settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(pause)) as http:
        set_credential(http, settings, "pc")
        pools = RunnerPools(settings, None)
        pools.start()
        now = datetime(2026, 12, 2, tzinfo=UTC)
        watch = UsageWatch(http, API, "pc", pools.served, lambda: pools.settings, clock=lambda: now)
        window = CodexWindow(minutes=7 * 24 * 60, utilization=0.7, resets_at=now + timedelta(days=1))
        await watch.observe(SubscriptionUsage(codex=CodexUsage(windows=(window,))))
        assert paused == []
        with (home / "fact.yaml").open("a", encoding="utf-8") as config:
            config.write("codex: {reserve: {weekly: 0.3}}\n")
        heartbeat = Wake()

        assert not await read_again(pools, http, "pc", Settings, wakes=Wakes(heartbeat))
        await watch.round()

    assert await _woken(heartbeat)  # its round runs the watch's
    assert paused == ["/api/v1/pools/acme/docker/pause"]


async def test_a_token_replaced_in_the_env_file_is_sent_from_the_next_read(home: Path) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    settings = Settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as http:
        set_credential(http, settings, "pc")
        pools = RunnerPools(settings, None)
        pools.start()
        _write_home(home, {"acme/docker": "tok-new"})  # joined again with a new token: the same entry

        assert not await read_again(pools, http, "pc", Settings)

        assert http.headers["Authorization"] == "Bearer tok-new"


async def test_a_woken_advertiser_beats_at_once_not_at_its_next_heartbeat(tmp_path: Path) -> None:
    beats = asyncio.Queue[None]()

    def answer(_request: httpx.Request) -> httpx.Response:
        beats.put_nowait(None)
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        slots = Slots("acme/docker", MachineSlots(1), tmp_path / "slots.json")
        advertiser = Advertiser(http, API, "pc", {"acme/docker": slots})
        task = asyncio.get_running_loop().create_task(advertiser.run())
        try:
            async with asyncio.timeout(5):
                await beats.get()  # its first round
                advertiser.woken.set()
                await beats.get()  # the woken one, an hour before its next `HEARTBEAT_S`
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task


async def test_a_pool_joined_is_served_at_the_next_read_and_one_left_is_served_no_more(home: Path) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    settings = Settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as http:
        set_credential(http, settings, "pc")
        pools = RunnerPools(settings, None)
        pools.start()
        assert pools.served == ["acme/docker"]

        _write_home(home, {"acme/docker": "tok-acme", "beta/box": "tok-beta"})  # `fact runner join`
        assert await read_again(pools, http, "pc", Settings)

        assert pools.served == ["acme/docker", "beta/box"]
        assert (http.headers["Authorization"], http.headers[POOL_TOKENS_HEADER]) == ("Bearer tok-acme", "tok-beta")
        acme = pools.slots["acme/docker"]

        _write_home(home, {"beta/box": "tok-beta"})  # `fact runner leave acme/docker`
        assert await read_again(pools, http, "pc", Settings)

        assert pools.served == ["beta/box"]
        assert list(pools.slots) == list(pools.pools) == ["beta/box"]  # out of the heartbeat and new versions
        assert acme.free() == 0  # its workers poll no new run
        assert http.headers["Authorization"] == "Bearer tok-beta"
        assert POOL_TOKENS_HEADER not in http.headers
        assert not await read_again(pools, http, "pc", Settings)  # nothing changed since

        _write_home(home, {"beta/box": "tok-beta", "acme/docker": "tok-acme"})  # joined again
        assert await read_again(pools, http, "pc", Settings)
        assert pools.slots["acme/docker"] is acme  # the slots its workers still hold
        assert acme.free() == pools.machine.size


async def test_settings_that_do_not_read_change_nothing(home: Path) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    settings = Settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as http:
        set_credential(http, settings, "pc")
        pools = RunnerPools(settings, None)
        pools.start()
        (home / "fact.yaml").write_text("runner:\n  pools:\n    - pool: no-project\n", encoding="utf-8")
        assert not await read_again(pools, http, "pc", Settings)
    assert pools.served == ["acme/docker"]


def test_a_key_in_a_pools_env_file_wins_over_the_shared_env_for_that_pool_alone(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "from-the-environment")
    monkeypatch.setenv("ONLY_IN_ENVIRONMENT", "env")
    (home / ".env").write_text("CLAUDE_CODE_OAUTH_TOKEN=shared\nCODEX_API_KEY=shared-codex\n", encoding="utf-8")
    (home / "pools").mkdir()
    (home / "pools" / "acme.docker.env").write_text("CLAUDE_CODE_OAUTH_TOKEN=acme-account\n", encoding="utf-8")

    acme, beta = runner_secrets("acme/docker"), runner_secrets("beta/box")

    assert (acme["CLAUDE_CODE_OAUTH_TOKEN"], beta["CLAUDE_CODE_OAUTH_TOKEN"]) == ("acme-account", "shared")
    assert acme["CODEX_API_KEY"] == beta["CODEX_API_KEY"] == "shared-codex"
    assert acme["ONLY_IN_ENVIRONMENT"] == "env"
