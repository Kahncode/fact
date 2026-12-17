"""A running runner's pool changes its type: the runner its activities hold follows, with the images it then needs."""

from pathlib import Path
from typing import Any

import pytest
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import Settings
from fact.worker import pool_switch
from fact.worker.load_errors import WorkflowLoadError
from fact.worker.loader import ProjectWorkflows
from fact.worker.pool_switch import switch_pools
from fact.worker.runner_pools import RunnerPools
from fact.worker.runners import LocalRunner
from fact.worker.version_workers import Machine, project_runner

KEY = "acme/box"
VERSION = ProjectWorkflows(
    "acme", "acme/home", "b" * 40, Path("checkout"), "v1", (), pool=keyed("acme", RunnerPoolSettings(name="box"))
)


def _settings(tmp_path: Path, run_type: str) -> Settings:
    return Settings(data_dir=tmp_path, runner=RunnerSettings(pools=[RunnerPool(pool=KEY, type=run_type)]))  # type: ignore[arg-type]


async def test_a_local_pool_changed_to_docker_runs_in_the_images_built_for_its_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[Any] = [WorkflowLoadError("no disk left"), {"python": "fact-sandbox:1"}]

    async def build(*_: object) -> Any:  # noqa: ANN401 - an image map, or what the build failed with
        found = built.pop(0)
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(pool_switch, "sandbox_images", build)
    monkeypatch.setattr(pool_switch, "sandbox_names", lambda *_: {"python"})
    settings = _settings(tmp_path, "local")
    pools = RunnerPools(settings, None)
    pools.start()
    machine = Machine("m1", pools.slots, pools=pools.pools)
    runner = project_runner(settings, VERSION, LocalRunner(settings), None, machine)
    assert runner.capabilities().isolation == "none"

    pools.reread(_settings(tmp_path, "docker"))
    await switch_pools(pools, [VERSION], machine.images)
    assert "no disk left" in pools.switching[KEY]  # on hold, saying why, and tried again next round
    assert runner.capabilities().isolation == "none"

    await switch_pools(pools, [VERSION], machine.images)
    assert runner.capabilities().isolation == "container"
    assert machine.images == {("acme", "v1"): {"python": "fact-sandbox:1"}}
    assert pools.slots[KEY].free() == 1
