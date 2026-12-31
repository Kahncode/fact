"""Fact's built-in workflows load from `builtin/.fact/` of the worker's factory checkout, or fetched at its commit."""

import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.sandboxes import STOCK_SANDBOX
from fact.core.settings import REPO_ROOT, Settings
from fact.core.settings_sections import UpgradeSettings
from fact.worker import shipped_folder
from fact.worker.builtin_loader import for_project, load_builtin
from fact.worker.loader import version_id

pytestmark = pytest.mark.usefixtures("harness_token", "runs_local")  # a runner loads it: its harness's secret is there


@pytest.fixture(autouse=True)
def stock_image(monkeypatch: pytest.MonkeyPatch) -> None:
    """Find fact's stock image instead of building it: a runner builds it whenever Docker is there (CI)."""

    async def found(_project: str, _checkout: Path, names: Mapping[str, object]) -> dict[str, str]:
        return {name: f"fact-stock-{name}:test" for name in names}

    monkeypatch.setattr(shipped_folder, "sandbox_images", found)


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


@pytest.fixture
def factory(tmp_path: Path) -> tuple[Path, str]:
    """Return a factory checkout holding committed copies of the shipped `builtin/.fact/`: root, SHA."""
    root = tmp_path / "fact"
    for source in (REPO_ROOT / "builtin" / ".fact").rglob("*"):
        if source.is_file():
            target = root / source.relative_to(REPO_ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
    _git("init", "-b", "main", cwd=root)
    _git("add", ".", cwd=root)
    _git("config", "user.name", "t", cwd=root)
    _git("config", "user.email", "t@example.com", cwd=root)
    _git("commit", "-m", "factory", cwd=root)
    return root, _git("rev-parse", "HEAD", cwd=root)


async def test_a_worker_without_a_checkout_loads_the_same_version_fetched_at_the_factory_sha(
    factory: tuple[Path, str], tmp_path: Path
) -> None:
    root, _ = factory
    _git("commit", "--allow-empty", "-m", "an installed runner's SHA", cwd=root)  # its own workflow module names
    sha = _git("rev-parse", "HEAD", cwd=root)
    installed = tmp_path / "site-packages"  # an installed runner's packages: no repository holds them
    installed.mkdir()
    settings = Settings().model_copy(
        update={"data_dir": tmp_path / "data", "upgrade": UpgradeSettings(repository=root.as_uri())}
    )

    loaded = await load_builtin(sha, settings, installed)

    tree = _git("rev-parse", f"{sha}:builtin/.fact", cwd=root)
    assert loaded.version == version_id(sha, tree)  # the build id a checkout gives it: its runs are pinned to it
    assert settings.data_dir in loaded.checkout.parents


async def test_the_builtin_workflows_load_from_the_checkout_and_serve_a_project_on_its_own_queue_and_pool(
    factory: tuple[Path, str],
) -> None:
    root, _ = factory
    _git("commit", "--allow-empty", "-m", "a SHA of its own", cwd=root)  # its own workflow module names
    sha = _git("rev-parse", "HEAD", cwd=root)
    settings = Settings()

    loaded = await load_builtin(sha, settings, root)
    served = for_project(loaded, "acme", "acme/app", keyed("acme", RunnerPoolSettings(name="local")), settings)

    tree = _git("rev-parse", f"{sha}:builtin/.fact", cwd=root)
    assert sorted(cls.__name__ for cls in loaded.workflows) == ["Analyze", "Edit", "GateChat", "Results"]
    assert STOCK_SANDBOX in loaded.sandbox_images  # a runner's built-ins take fact's stock image
    assert (loaded.version, loaded.built_in) == (version_id(sha, tree), True)  # moves with fact's version alone
    assert (loaded.checkout / ".fact" / "prompts" / "edit.md").is_file()  # where its runs' prompts are read
    assert (served.project, served.home, served.task_queue) == ("acme", "acme/app", "builtin-acme")
    assert (served.pool.name, served.version) == ("acme/local", loaded.version)  # the project's pool, the same build
