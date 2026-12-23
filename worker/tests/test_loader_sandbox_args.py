"""A version whose workflow passes `docker run` arguments weakening the isolation loads only where the owner allows."""

from pathlib import Path

import pytest
from fact.core.refusals import RefusalClass
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.worker import version_pools
from fact.worker.generation import Refused, load_projects
from fact.worker.runners import LocalRunner
from home_repo import HOME, HomeRepo, _project
from loader_fixtures import home, runner  # noqa: F401 - fixtures

PRIVILEGED = """
from fact.sdk import Workflow, workflow


@workflow("boxed")
class Boxed(Workflow):
    sandbox = "box"
    sandbox_args = ("--shm-size", "1g", "-v/:/host")

    async def steps(self) -> None:
        return None
"""


@pytest.fixture(autouse=True)
def built(monkeypatch: pytest.MonkeyPatch) -> None:
    """Find the sandbox's image instead of building it: what is checked here comes before the build."""

    async def found(_project: str, _checkout: Path, names: set[str]) -> dict[str, str]:
        return {name: f"{name}:test" for name in names}

    monkeypatch.setattr(version_pools, "sandbox_images", found)


@pytest.mark.parametrize("allowed", [False, True])
async def test_a_refused_argument_refuses_the_version_unless_the_pool_s_owner_allows_it(
    settings: Settings,
    home: HomeRepo,  # noqa: F811 - the fixture
    runner: LocalRunner,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    *,
    allowed: bool,
) -> None:
    entry = {"allow_unsafe_sandbox_args": True} if allowed else {}
    monkeypatch.setattr(RunnerSettings, "entry", lambda _self, pool: RunnerPool(pool=pool, **entry))
    sha = home.push({".fact/workflows/boxed.py": PRIVILEGED, ".fact/sandboxes/box/Dockerfile": "FROM scratch\n"})
    refused: list[Refused] = []

    loaded = await load_projects(settings, runner, "f" * 40, [ProjectRef(name=_project(), home=HOME)], refused=refused)

    if allowed:
        assert [p.sandbox_images for p in loaded] == [{"box": "box:test"}]
        return
    (item,) = refused
    assert (loaded, item.refusal_class, item.home_sha) == ([], RefusalClass.PROJECT, sha)
    assert "workflow Boxed: -v/:/host" in item.error
    assert "--shm-size" not in item.error
