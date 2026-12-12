"""
One runner serves several pools (`fact.worker.runner_pools`), each with its own slots: a full pool never holds another.

It serves exactly the pools its settings name, each as its entry says: it reads nothing of a pool from the factory.
"""

from pathlib import Path

import pytest
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import Settings
from fact.worker.runner_pools import RunnerPools
from pydantic import SecretStr

API = "http://api.test"


def _settings(tmp_path: Path, *pools: tuple[str, int | None], **how: object) -> Settings:
    entries = [RunnerPool(pool=key, slots=slots, token=SecretStr(f"token-{key}"), **how) for key, slots in pools]
    return Settings(data_dir=tmp_path, api={"url": API}, runner=RunnerSettings(pools=entries))


def test_two_pools_with_their_own_tokens_hold_their_own_slots_and_a_full_one_never_holds_the_other(
    tmp_path: Path,
) -> None:
    pools = RunnerPools(_settings(tmp_path, ("acme/local", 1), ("beta/box", 2)), None)
    pools.start()

    acme, beta = pools.slots["acme/local"], pools.slots["beta/box"]
    assert (acme.size, beta.size) == (1, 2)
    assert acme.claim("r-1", "wf-1")
    assert (acme.free(), acme.try_reserve()) == (0, None)  # acme's pool is full
    assert beta.free() == beta.size  # beta's is not: it claims on
    assert beta.claim("r-2", "wf-2")
    assert beta.claim("r-3", "wf-3")
    assert (acme.free(), beta.free()) == (0, 0)


def test_each_pool_runs_as_its_entry_says(tmp_path: Path) -> None:
    local = RunnerPool(pool="acme/box", type="local", token=SecretStr("t-1"))
    docker = RunnerPool(
        pool="beta/local", memory="2g", cpus=1, pids=64, run_args=["--network=none"], token=SecretStr("t-2")
    )
    settings = Settings(data_dir=tmp_path, api={"url": API}, runner=RunnerSettings(pools=[local, docker]))
    pools = RunnerPools(settings, None)
    pools.start()

    assert pools.pools == {"acme/box": local, "beta/local": docker}
    assert pools.docker == ["beta/local"]  # only it is held while Docker is down
    assert {key: s.size for key, s in pools.slots.items()} == {"acme/box": 1, "beta/local": 1}


def test_an_entry_without_slots_takes_slots_else_one_and_a_bare_pool_a_default_entry(tmp_path: Path) -> None:
    with_slots = RunnerPools(_settings(tmp_path, ("acme/box", None)), None, slots=4)
    with_slots.start()
    bare = RunnerPools(_settings(tmp_path, ("acme/box", None)), None, named=("beta/local",))
    bare.start()

    assert {key: s.size for key, s in with_slots.slots.items()} == {"acme/box": 4}
    assert {key: s.size for key, s in bare.slots.items()} == {"acme/box": 1, "beta/local": 1}
    assert (bare.pools["beta/local"].type, bare.docker) == ("docker", ["acme/box", "beta/local"])


def test_a_runner_with_no_pool_says_so(tmp_path: Path) -> None:
    pools = RunnerPools(Settings(data_dir=tmp_path, api={"url": API}, runner=RunnerSettings()), None)
    with pytest.raises(ValueError, match="serves no pool"):
        pools.start()
