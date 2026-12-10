"""
One runner serves several pools (`fact.worker.runner_pools`), each with its own slots: a full pool never holds another.

The API's `GET /api/v1/runner/pools` is a stand-in answering the pools the runner's credential may serve.
"""

from pathlib import Path

import httpx
import pytest
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import Settings
from fact.worker.runner_pools import RunnerPools
from pydantic import SecretStr

API = "http://api.test"


def _api(pools: list[dict[str, object]]) -> httpx.AsyncClient:
    """Return a client whose API answers `pools` (`project`, `settings`) to `GET /runner/pools`, read when asked."""

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/runner/pools"
        return httpx.Response(200, json=[{"key": f"{p['project']}/{p['name']}", **_entry(p)} for p in pools])

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def _entry(pool: dict[str, object]) -> dict[str, object]:
    settings = {k: v for k, v in pool.items() if k != "project"}
    return {"project": pool["project"], "settings": settings}


def _settings(tmp_path: Path, *pools: tuple[str, int]) -> Settings:
    entries = [RunnerPool(pool=key, slots=slots, token=SecretStr(f"token-{key}")) for key, slots in pools]
    return Settings(data_dir=tmp_path, api={"url": API}, runner=RunnerSettings(pools=entries))


async def test_two_pools_with_their_own_tokens_hold_their_own_slots_and_a_full_one_never_holds_the_other(
    tmp_path: Path,
) -> None:
    declared = [
        {"project": "acme", "name": "local", "type": "local"},
        {"project": "beta", "name": "box", "type": "docker", "max_concurrent_runs": 5},
    ]
    settings = _settings(tmp_path, ("acme/local", 1), ("beta/box", 2))
    async with _api(declared) as http:
        pools = RunnerPools(http, settings, None)
        await pools.start()

    acme, beta = pools.slots["acme/local"], pools.slots["beta/box"]
    assert (acme.size, beta.size, pools.docker) == (1, 2, ["beta/box"])
    assert acme.claim("r-1", "wf-1")
    assert (acme.free(), acme.try_reserve()) == (0, None)  # acme's pool is full
    assert beta.free() == beta.size  # beta's is not: it claims on
    assert beta.claim("r-2", "wf-2")
    assert beta.claim("r-3", "wf-3")
    assert (acme.free(), beta.free()) == (0, 0)


async def test_a_pool_the_api_does_not_let_its_token_serve_is_refused(tmp_path: Path) -> None:
    async with _api([{"project": "acme", "name": "local"}]) as http:
        pools = RunnerPools(http, _settings(tmp_path, ("acme/local", 1), ("beta/local", 1)), None)
        with pytest.raises(ValueError, match="beta/local"):
            await pools.start()


async def test_serving_every_pool_takes_a_project_registered_since_at_the_next_round(tmp_path: Path) -> None:
    declared: list[dict[str, object]] = [{"project": "_factory", "name": "docker", "type": "docker"}]
    async with _api(declared) as http:
        pools = RunnerPools(http, Settings(data_dir=tmp_path, api={"url": API}), None, slots=2)
        await pools.start()
        declared += [{"project": "acme", "name": "local"}, {"project": "acme", "name": "ci", "type": "github"}]
        added = await pools.refresh()

    assert added == ["acme/local"]  # a `github` pool's job serves itself
    assert pools.served == ["_factory/docker", "acme/local"]
    assert {key: s.size for key, s in pools.slots.items()} == {"_factory/docker": 2, "acme/local": 2}
