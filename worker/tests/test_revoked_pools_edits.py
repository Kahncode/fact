"""The edits `RevokedPools` makes to the home: two that overlap both hold, and one that failed is made again."""

import asyncio
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.core.runner_auth import POOL_TOKENS_HEADER, REVOKED_POOLS_HEADER
from fact.core.runner_home import DATA_DIR_VAR
from fact.core.runner_home_files import Home
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.worker.revoked_pools import RevokedPools

ACME, BETA, GAMMA = "acme/docker", "acme/local", "gamma/box"
TOKENS = {ACME: "tok-acme", BETA: "tok-beta", GAMMA: "tok-gamma"}
WAIT_S = 5.0
OVERLAP_S = 0.2  # how long the first edit leaves a second one, not kept out, to read what it is changing


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Home:
    folder = tmp_path / "runner hömé"
    monkeypatch.setenv(CONFIG_VAR, str(folder / "fact.yaml"))
    monkeypatch.setenv(DATA_DIR_VAR, str(folder))
    reset_settings()
    home = Home(folder)
    for n, token in enumerate(TOKENS.values()):
        home.set_env(f"FACT_POOL_TOKEN_{n}", token)
    home.write({"runner": {"pools": [{"pool": p, "token_env": f"FACT_POOL_TOKEN_{n}"} for n, p in enumerate(TOKENS)]}})
    return home


def _naming(*pools: str) -> httpx.Response:
    sent = {"Authorization": f"Bearer {TOKENS[GAMMA]}", POOL_TOKENS_HEADER: f"{TOKENS[ACME]},{TOKENS[BETA]}"}
    request = httpx.Request("PUT", "http://api.test", headers=sent)
    return httpx.Response(200, headers={REVOKED_POOLS_HEADER: ",".join(pools)}, request=request)


def _held(home: Home) -> tuple[list[str], list[str]]:
    """Return the pools the home names, and the tokens it holds."""
    return [entry["pool"] for entry in home.entries(home.read())], list(home.env().values())


async def test_two_answers_at_once_both_remove_their_pools(home: Home) -> None:
    first_writes, second_read = threading.Event(), threading.Event()

    class SlowHome(Home):
        def read(self) -> dict[str, Any]:
            data = super().read()
            if first_writes.is_set():
                second_read.set()
            return data

        def write(self, data: dict[str, Any]) -> None:
            if not first_writes.is_set():
                first_writes.set()
                second_read.wait(OVERLAP_S)  # kept out, the second never reads now
            super().write(data)

    revoked = RevokedPools(lambda: SlowHome(home.folder))

    first = asyncio.create_task(revoked.heard(_naming(ACME)))
    assert await asyncio.to_thread(first_writes.wait, WAIT_S)
    await asyncio.wait_for(asyncio.gather(first, revoked.heard(_naming(ACME, BETA))), WAIT_S)

    assert _held(home) == ([GAMMA], [TOKENS[GAMMA]])


async def test_a_pool_the_home_kept_is_removed_when_it_is_read_again(home: Home) -> None:
    class FullDisk(Home):
        def write(self, data: dict[str, Any]) -> None:
            msg = f"no space left for {len(data)} sections"
            raise OSError(msg)

    homes = iter([FullDisk(home.folder), home])
    revoked = RevokedPools(lambda: next(homes))
    await revoked.heard(_naming(ACME))
    assert ACME in _held(home)[0]

    served = revoked.unrevoked(Settings())

    assert [entry.pool for entry in served.runner.pools] == [BETA, GAMMA]
    assert _held(home) == ([BETA, GAMMA], [TOKENS[BETA], TOKENS[GAMMA]])
