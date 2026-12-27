"""A version whose types are wrong is refused by the worker that loads it, and the project keeps its current one."""

# ruff: noqa: F811 - the tests take the fixtures imported from loader_fixtures by name

import sys
from dataclasses import replace

import pytest
from config_world import World
from fact.core.refusals import RefusalClass
from fact.core.settings import Settings
from fact.worker.config_versions import ConfigVersions
from fact.worker.loader import ProjectWorkflows, WorkflowLoadError, load_project
from fact.worker.runners import LocalRunner
from home_repo import HELLO, HOME, HomeRepo, _project
from loader_fixtures import home, runner  # noqa: F401 - fixtures

pytestmark = pytest.mark.usefixtures("runs_local")  # these runners run their pools `local`

FILE = ".fact/workflows/hello.py"
MISSPELT = HELLO.replace("        return None\n", "        print(self.input.complexty)\n")


async def test_a_version_with_a_misspelt_field_is_refused_and_the_current_one_stays(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    async def load(project: str, home_name: str, sha: str) -> ProjectWorkflows:
        return await load_project(project, home_name, runner.remote_url, settings.pinned_dir, "f" * 40, sha=sha)

    project = _project()
    current = await load(project, HOME, home.push({FILE: HELLO}))
    world = World(current=current.version, registry={project: HOME})
    versions = ConfigVersions(replace(world.ops(), load=load), watch=lambda: True)
    await versions.start([current], [])

    world.head = home.push({FILE: MISSPELT})
    await versions.check()

    assert world.current == current.version
    assert world.polling == {current.version}
    (refused,) = world.refusals
    line = MISSPELT.splitlines().index("        print(self.input.complexty)") + 1
    assert (refused.refusal_class, refused.file, refused.line) == (RefusalClass.PROJECT, FILE, line)
    assert "complexty" in refused.error
    await versions.aclose()


async def test_a_worker_without_ty_refuses_the_version_as_its_machines_failure(
    settings: Settings, home: HomeRepo, runner: LocalRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    home.push({FILE: HELLO})
    monkeypatch.setitem(sys.modules, "ty", None)

    with pytest.raises(WorkflowLoadError, match="ty is not installed") as info:
        await load_project(_project(), HOME, runner.remote_url, settings.pinned_dir, "f" * 40)

    assert info.value.refusal_class == RefusalClass.MACHINE
