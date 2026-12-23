"""The factory project and the built-ins load from `factory/.fact/`, `builtin/.fact/` of the worker's factory checkout."""

import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest
from fact.core.factory_project import FACTORY_PROJECT, factory_home
from fact.core.hooks import TaskInfo
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.sandboxes import STOCK_SANDBOX
from fact.core.settings import REPO_ROOT, Settings
from fact.core.settings_sections import ProjectRef, UpgradeSettings
from fact.worker import factory_loader, generation
from fact.worker.builtin_loader import for_project, load_builtin
from fact.worker.factory_loader import load_factory_project
from fact.worker.generation import Refused, load_projects
from fact.worker.loader import version_id
from fact.worker.runners import LocalRunner
from home_repo import HELLO, HomeRepo

pytestmark = pytest.mark.usefixtures("harness_token", "runs_local")  # a runner loads it: its harness's secret is there


@pytest.fixture(autouse=True)
def stock_image(monkeypatch: pytest.MonkeyPatch) -> None:
    """Find fact's stock image instead of building it: a runner builds it whenever Docker is there (CI)."""

    async def found(_project: str, _checkout: Path, names: Mapping[str, object]) -> dict[str, str]:
        return {name: f"fact-stock-{name}:test" for name in names}

    monkeypatch.setattr(factory_loader, "sandbox_images", found)


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


@pytest.fixture
def factory(tmp_path: Path) -> tuple[Path, str]:
    """Return a factory checkout holding committed copies of the shipped `factory/.fact/`, `builtin/.fact/`: root, SHA."""
    root = tmp_path / "fact"
    for folder in ("factory", "builtin"):
        for source in (REPO_ROOT / folder / ".fact").rglob("*"):
            if source.is_file():
                target = root / folder / ".fact" / source.relative_to(REPO_ROOT / folder / ".fact")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
    _git("init", "-b", "main", cwd=root)
    _git("add", ".", cwd=root)
    _git("config", "user.name", "t", cwd=root)
    _git("config", "user.email", "t@example.com", cwd=root)
    _git("commit", "-m", "factory", cwd=root)
    return root, _git("rev-parse", "HEAD", cwd=root)


def _settings(pool: str) -> Settings:
    return Settings(pools=[RunnerPoolSettings(name="local")], factory={"runner_pool": pool})


async def test_the_shipped_factory_project_loads_from_the_pin_with_its_workflows(
    factory: tuple[Path, str],
) -> None:
    root, sha = factory

    loaded = await load_factory_project(sha, _settings("local"), root)

    tree = _git("rev-parse", f"{sha}:factory/.fact", cwd=root)
    assert (loaded.project, loaded.task_queue) == (FACTORY_PROJECT, "wf-_factory")
    assert sorted(cls.__name__ for cls in loaded.workflows) == ["Onboard"]  # the built-ins are not the factory's
    onboarding = TaskInfo(key="fact:_factory/onboard-acme", source="internal", title="Onboard acme", type="onboard")
    assert loaded.hooks["route"](onboarding).__name__ == "Onboard"  # its route hook, beside its workflows
    assert (loaded.home_sha, loaded.config_version, loaded.version) == (sha, tree, version_id(sha, tree))
    assert loaded.checkout == root / "factory"
    assert loaded.pool.name == "_factory/local"  # the factory setting's pool, keyed: not a key of its project.yaml
    assert STOCK_SANDBOX in loaded.sandbox_images  # a runner's factory version takes fact's stock image


async def test_a_worker_without_a_checkout_loads_the_same_version_fetched_at_the_factory_sha(
    factory: tuple[Path, str], tmp_path: Path
) -> None:
    root, _ = factory
    _git("commit", "--allow-empty", "-m", "an installed runner's SHA", cwd=root)  # its own workflow module names
    sha = _git("rev-parse", "HEAD", cwd=root)
    installed = tmp_path / "site-packages"  # an installed runner's packages: no repository holds them
    installed.mkdir()
    settings = _settings("local").model_copy(
        update={"data_dir": tmp_path / "data", "upgrade": UpgradeSettings(repository=root.as_uri())}
    )

    loaded = await load_factory_project(sha, settings, installed)

    tree = _git("rev-parse", f"{sha}:factory/.fact", cwd=root)
    assert loaded.version == version_id(sha, tree)  # the build id a checkout gives it: its runs are pinned to it
    assert sorted(cls.__name__ for cls in loaded.workflows) == ["Onboard"]
    assert settings.data_dir in loaded.checkout.parents
    assert (loaded.checkout / ".fact" / "prompts" / "onboard.md").is_file()  # where its runs' prompts are read


async def test_the_factory_project_shares_its_home_with_the_project_working_on_the_factory(
    factory: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = factory
    _git("commit", "--allow-empty", "-m", "another factory SHA", cwd=root)  # its own workflow module names
    sha = _git("rev-parse", "HEAD", cwd=root)
    settings = _settings("local").model_copy(update={"data_dir": tmp_path / "data"})
    (tmp_path / "home").mkdir()
    home = HomeRepo(tmp_path / "home")
    home.push({".fact/workflows/hello.py": HELLO})
    runner = LocalRunner(settings, remote_url=lambda _name: home.bare.as_uri())
    monkeypatch.setattr(
        generation,
        "load_factory_project",
        lambda f, s, build_sandboxes: load_factory_project(f, s, root, build_sandboxes=build_sandboxes),
    )
    refs = [
        ProjectRef(name="fact", home=factory_home(settings)),
        ProjectRef(name=FACTORY_PROJECT, home=factory_home(settings)),
    ]
    refused: list[Refused] = []

    served = await load_projects(settings, runner, sha, refs, refused=refused)

    assert [p.project for p in served] == ["fact", FACTORY_PROJECT]
    assert refused == []


async def test_the_builtin_workflows_load_from_the_checkout_and_serve_a_project_on_its_own_queue_and_pool(
    factory: tuple[Path, str],
) -> None:
    root, _ = factory
    _git("commit", "--allow-empty", "-m", "a SHA of its own", cwd=root)  # its own workflow module names
    sha = _git("rev-parse", "HEAD", cwd=root)
    settings = _settings("local")

    loaded = await load_builtin(sha, settings, root)
    served = for_project(loaded, "acme", "acme/app", keyed("acme", RunnerPoolSettings(name="local")), settings)

    tree = _git("rev-parse", f"{sha}:builtin/.fact", cwd=root)
    assert sorted(cls.__name__ for cls in loaded.workflows) == ["Analyze", "Chat", "Edit"]
    assert (loaded.version, loaded.built_in) == (version_id(sha, tree), True)  # moves with fact's version alone
    assert (loaded.checkout / ".fact" / "prompts" / "edit.md").is_file()  # where its runs' prompts are read
    assert (served.project, served.home, served.task_queue) == ("acme", "acme/app", "builtin-acme")
    assert (served.pool.name, served.version) == ("acme/local", loaded.version)  # the project's pool, the same build
