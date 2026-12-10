"""
A running runner reads its runner home again (`runner_role.read_again`): a pool joined is served, one left is not.

The home is a real `fact.yaml` and `.env` read through `Settings`, as `fact runner join` and `leave` write them; the
API is a stand-in answering `GET /api/v1/runner/pools` with the pools of the tokens each call carries.
"""

from pathlib import Path

import httpx
import pytest
import yaml
from fact.core.runner_auth import POOL_TOKENS_HEADER
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.worker.runner_pools import RunnerPools
from fact.worker.runner_role import READ_AGAIN_S, read_again, set_credential
from fact.worker.secrets import runner_secrets

API = "http://api.test"
TOKENS = {"tok-acme": ("acme", "docker"), "tok-beta": ("beta", "box")}


def _answer(request: httpx.Request) -> httpx.Response:
    sent = [request.headers.get("Authorization", "").removeprefix("Bearer ")]
    sent += [t for t in request.headers.get(POOL_TOKENS_HEADER, "").split(",") if t]
    if any(t not in TOKENS for t in sent):
        return httpx.Response(401)
    pools = [TOKENS[t] for t in sent]
    body = [{"key": f"{p}/{n}", "project": p, "settings": {"name": n, "type": "docker"}} for p, n in pools]
    return httpx.Response(200, json=body)


def _write_home(home: Path, pools: dict[str, str]) -> None:
    """Write the home as `join` leaves it: each pool's entry in `fact.yaml`, its token in `.env`."""
    entries, env = [], []
    for n, (pool, token) in enumerate(pools.items(), start=1):
        entries.append({"pool": pool, "token_env": f"FACT_POOL_TOKEN_{n}", "slots": n})
        env.append(f"FACT_POOL_TOKEN_{n}={token}\n")
    config = {"data_dir": str(home), "api": {"url": API}, "runner": {"pools": entries}}
    (home / "fact.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    (home / ".env").write_text("".join(env), encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(CONFIG_VAR, str(tmp_path / "fact.yaml"))
    reset_settings()
    return tmp_path


async def test_a_pool_joined_is_served_at_the_next_read_and_one_left_is_served_no_more(home: Path) -> None:
    assert READ_AGAIN_S <= 60  # noqa: PLR2004 - within a minute
    _write_home(home, {"acme/docker": "tok-acme"})
    settings = Settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as http:
        set_credential(http, settings, "pc")
        pools = RunnerPools(http, settings, None)
        await pools.start()
        assert pools.served == ["acme/docker"]

        _write_home(home, {"acme/docker": "tok-acme", "beta/box": "tok-beta"})  # `fact runner join`
        assert await read_again(pools, http, "pc", Settings)

        assert pools.served == ["acme/docker", "beta/box"]
        assert {k: s.size for k, s in pools.slots.items()} == {"acme/docker": 1, "beta/box": 2}
        assert (http.headers["Authorization"], http.headers[POOL_TOKENS_HEADER]) == ("Bearer tok-acme", "tok-beta")
        acme = pools.slots["acme/docker"]

        _write_home(home, {"beta/box": "tok-beta"})  # `fact runner leave acme/docker`
        assert await read_again(pools, http, "pc", Settings)

        assert pools.served == ["beta/box"]
        assert list(pools.slots) == list(pools.pools) == ["beta/box"]  # out of the heartbeat and new versions
        assert (acme.free(), acme.try_reserve()) == (0, None)  # its workers poll no new run
        assert http.headers["Authorization"] == "Bearer tok-beta"
        assert POOL_TOKENS_HEADER not in http.headers
        assert not await read_again(pools, http, "pc", Settings)  # nothing changed since

        _write_home(home, {"beta/box": "tok-beta", "acme/docker": "tok-acme"})  # joined again
        assert await read_again(pools, http, "pc", Settings)
        assert pools.slots["acme/docker"] is acme  # the slots its workers still hold
        assert acme.free() == acme.size


async def test_settings_that_do_not_read_change_nothing(home: Path) -> None:
    _write_home(home, {"acme/docker": "tok-acme"})
    settings = Settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as http:
        set_credential(http, settings, "pc")
        pools = RunnerPools(http, settings, None)
        await pools.start()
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
