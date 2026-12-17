"""
One runner serves several pools (`fact.worker.runner_pools`), which share its machine's slots.

It serves exactly the pools its settings name, each as its entry says: it reads nothing of a pool from the factory.
"""

from pathlib import Path

import pytest
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import Settings
from fact.worker.runner_pools import RunnerPools
from pydantic import SecretStr

API = "http://api.test"


def _settings(tmp_path: Path, *pools: RunnerPool, slots: int | None = None) -> Settings:
    return Settings(data_dir=tmp_path, api={"url": API}, runner=RunnerSettings(slots=slots, pools=list(pools)))


def _pool(key: str, **how: object) -> RunnerPool:
    return RunnerPool(pool=key, token=SecretStr(f"token-{key}"), **how)


def test_the_pools_share_the_machines_slots(tmp_path: Path) -> None:
    pools = RunnerPools(_settings(tmp_path, _pool("acme/local"), _pool("beta/box"), slots=2), None)
    pools.start()

    acme, beta = pools.slots["acme/local"], pools.slots["beta/box"]
    assert beta.claim("r-1", "wf-1")
    assert (acme.free(), beta.free()) == (1, 1)
    assert beta.claim("r-2", "wf-2")  # one pool may take them all
    assert (acme.free(), acme.open_slots()) == (0, 0)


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


@pytest.mark.parametrize(("in_settings", "option", "size"), [(5, 4, 5), (None, 4, 4), (None, None, 1)])
def test_the_machines_slots_are_its_settings_else_the_option_else_one(
    tmp_path: Path, in_settings: int | None, option: int | None, size: int
) -> None:
    pools = RunnerPools(_settings(tmp_path, _pool("acme/box"), slots=in_settings), None, slots=option)
    assert pools.machine.size == size


def test_a_bare_pool_takes_a_default_entry(tmp_path: Path) -> None:
    bare = RunnerPools(_settings(tmp_path, _pool("acme/box")), None, named=("beta/local",))
    bare.start()
    assert (bare.pools["beta/local"].type, bare.docker) == ("docker", ["acme/box", "beta/local"])


def test_new_slots_and_limits_apply_at_the_next_read(tmp_path: Path) -> None:
    pools = RunnerPools(_settings(tmp_path, _pool("acme/box"), slots=1), None)
    pools.start()
    pools.slots["acme/box"].claim("r-1", "wf-1")

    assert pools.reread(_settings(tmp_path, _pool("acme/box", memory="4g"), slots=3)) == ([], [])

    assert pools.slots["acme/box"].free() == 2  # noqa: PLR2004 - three, less the one held
    assert pools.pools["acme/box"].memory == "4g"


def test_a_pool_changes_its_type_only_once_its_runs_here_have_ended(tmp_path: Path) -> None:
    pools = RunnerPools(_settings(tmp_path, _pool("acme/box"), _pool("beta/box"), slots=3), None)
    pools.start()
    acme, beta = pools.slots["acme/box"], pools.slots["beta/box"]
    acme.claim("r-1", "wf-1")

    pools.reread(_settings(tmp_path, _pool("acme/box", type="local"), _pool("beta/box"), slots=3))
    assert (acme.free(), beta.free()) == (0, 2)  # it takes no new run meanwhile, the other does
    assert (pools.pools["acme/box"].type, pools.ready_to_switch()) == ("docker", {})

    acme.release("r-1")
    ((key, entry),) = pools.ready_to_switch().items()
    pools.switched(key, entry)
    assert (pools.pools["acme/box"].type, pools.docker, acme.free()) == ("local", ["beta/box"], 3)


def test_a_pool_put_back_to_its_type_takes_runs_again(tmp_path: Path) -> None:
    docker = _settings(tmp_path, _pool("acme/box"))
    pools = RunnerPools(docker, None)
    pools.start()
    pools.reread(_settings(tmp_path, _pool("acme/box", type="local")))
    pools.reread(docker)
    assert (pools.slots["acme/box"].free(), pools.ready_to_switch()) == (1, {})


def test_a_runner_with_no_pool_says_so(tmp_path: Path) -> None:
    pools = RunnerPools(Settings(data_dir=tmp_path, api={"url": API}, runner=RunnerSettings()), None)
    with pytest.raises(ValueError, match="serves no pool"):
        pools.start()
