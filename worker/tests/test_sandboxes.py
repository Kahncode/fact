"""Sandbox images: a runner builds them once per folder hash when a version loads; the control worker builds none."""

import json
import shutil
import subprocess
import uuid
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

import pytest
from docker_env import needs_docker
from fact.core.refusals import RefusalClass
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.sandboxes import STOCK_SANDBOX
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.settings_sections import ProjectRef
from fact.worker import sandbox_builds, sandboxes, version_checks
from fact.worker.generation import Refused, load_projects, serve
from fact.worker.loader import load_project
from fact.worker.runners import LocalRunner
from fact.worker.sandboxes import LABEL_NAME, LABEL_PROJECT, LABEL_SANDBOX, SandboxBuild, image_tag
from home_repo import with_route

WORKFLOW = """
from fact.sdk import Workflow, workflow


@workflow("boxed")
class Boxed(Workflow):
    sandbox = "tiny"

    async def steps(self) -> None:
        return None


@workflow("plain")
class Plain(Workflow):
    async def steps(self) -> None:
        return None
"""
CONFIG = """name: p
fact: "~0.28"
repositories: [{full_name: acme/home, role: app}]
pools: [{name: docker}]
runner_pool: docker
default_sandbox: base
"""
SCRATCH = "FROM scratch\nCOPY marker.txt /marker.txt\n"  # builds offline, without pulling a base image


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


class Home:
    def __init__(self, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.bare, self.seed = root / "home.git", root / "seed"
        _git("init", "--bare", "-b", "main", str(self.bare), cwd=root)
        _git("clone", str(self.bare), str(self.seed), cwd=root)
        _git("config", "user.name", "seed", cwd=self.seed)
        _git("config", "user.email", "seed@example.com", cwd=self.seed)

    def push(self, files: dict[str, str]) -> str:
        for rel, text in with_route(files).items():
            path = self.seed / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        _git("add", ".", cwd=self.seed)
        _git("commit", "-m", "update", cwd=self.seed)
        _git("push", "origin", "HEAD:main", cwd=self.seed)
        return _git("rev-parse", "HEAD", cwd=self.seed)


def _sandbox_files(names: tuple[str, ...] = ("tiny", "base"), dockerfile: str = SCRATCH) -> dict[str, str]:
    files = {".fact/workflows/boxed.py": WORKFLOW, ".fact/project.yaml": CONFIG}
    for name in names:
        files[f".fact/sandboxes/{name}/Dockerfile"] = dockerfile
        files[f".fact/sandboxes/{name}/marker.txt"] = f"{name}\n"
    return files


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Return the factory settings: no `runner.pools` entry, so a runner runs the project's pool `docker`."""
    config = tmp_path / "fact.yaml"
    config.write_text(f"data_dir: {(tmp_path / 'data').as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
def project() -> Iterator[str]:
    name = f"box-{uuid.uuid4().hex[:8]}"  # fresh module names and image tags per test
    yield name
    if shutil.which("docker"):
        images = subprocess.run(  # noqa: S603
            ["docker", "image", "ls", "--quiet", "--filter", f"label={LABEL_PROJECT}={name}"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        ).stdout.split()
        if images:
            rm = ["docker", "image", "rm", "--force", *images]
            subprocess.run(rm, capture_output=True, check=False)  # noqa: S603


@pytest.fixture
def unchecked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the check of what an image holds: these images are `FROM scratch`, to build offline."""

    async def nothing_missing(_build: SandboxBuild, _clis: object) -> list[str]:
        return []

    monkeypatch.setattr(sandbox_builds, "missing_requirements", nothing_missing)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return Home(tmp_path)


def _url(home: Home) -> str:
    return home.bare.as_uri()


def test_changing_a_file_changes_the_tag(tmp_path: Path) -> None:
    folder = tmp_path / "tiny"
    folder.mkdir()
    (folder / "Dockerfile").write_text(SCRATCH, encoding="utf-8")
    before = image_tag("Acme", "tiny", folder)
    (folder / "Dockerfile").write_text(SCRATCH + "# changed\n", encoding="utf-8")

    assert before.startswith("fact-sandbox/acme/tiny:")
    assert image_tag("Acme", "tiny", folder) != before


@needs_docker
@pytest.mark.usefixtures("unchecked")
async def test_builds_each_sandbox_once(
    settings: Settings, home: Home, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    home.push(_sandbox_files())
    built: list[str] = []
    real_build = sandbox_builds.build_image

    async def counting_build(build: SandboxBuild, cache: str | None, *, no_cache: bool = False) -> None:
        built.append(build.name)
        await real_build(build, cache, no_cache=no_cache)

    monkeypatch.setattr(sandbox_builds, "build_image", counting_build)

    loaded = await load_project(project, "acme/home", lambda _: _url(home), settings.pinned_dir, "f" * 40)
    again = await load_project(project, "acme/home", lambda _: _url(home), settings.pinned_dir, "f" * 40)

    assert built == ["base", "tiny"]  # `Plain` names none: the project's default
    assert again.sandbox_images == loaded.sandbox_images
    tiny = loaded.sandbox_images["tiny"]
    assert tiny == image_tag(project, "tiny", loaded.checkout / ".fact" / "sandboxes" / "tiny")
    inspect = subprocess.run(  # noqa: S603, ASYNC221 - a test, after the loads
        ["docker", "image", "inspect", "--format", "{{json .Config.Labels}}", tiny],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    labels = json.loads(inspect.stdout)
    assert (labels[LABEL_SANDBOX], labels[LABEL_PROJECT], labels[LABEL_NAME]) == ("true", project, "tiny")


@needs_docker
@pytest.mark.usefixtures("unchecked")
async def test_a_failed_build_refuses_the_version_only(settings: Settings, tmp_path: Path, project: str) -> None:
    broken, fine = Home(tmp_path / "broken"), Home(tmp_path / "fine")
    broken.push(_sandbox_files(dockerfile="FROM scratch\nRUN false\n"))
    fine_files = _sandbox_files()  # served by the pool `docker` too: it needs its sandboxes' folders
    fine_files[".fact/workflows/boxed.py"] = WORKFLOW.replace('"boxed"', '"boxed2"').replace('"plain"', '"plain2"')
    fine.push(fine_files)
    homes = {"acme/broken": broken, "acme/fine": fine}
    refs = [ProjectRef(name=project, home="acme/broken"), ProjectRef(name=f"{project}-ok", home="acme/fine")]
    runner = LocalRunner(settings, remote_url=lambda name: _url(homes[name]))
    refused: list[Refused] = []

    loaded = await load_projects(settings, runner, "f" * 40, refs, refused=refused)

    assert [p.project for p in loaded] == [f"{project}-ok"]
    assert [r.project for r in refused] == [project]
    assert "failed to build" in refused[0].error


async def test_a_runner_refuses_a_version_missing_a_sandbox_folder_before_building(
    settings: Settings, home: Home, project: str
) -> None:
    """A runner running the pool `docker` (no entry says otherwise) refuses a sandbox it does not have, Docker or not."""
    sha = home.push(_sandbox_files(names=("tiny",)))  # no `base`, the pool's default
    runner = LocalRunner(settings, remote_url=lambda _: _url(home))
    refs = [ProjectRef(name=project, home="acme/home")]

    served = await serve(settings, runner, None, refs)  # a runner's start

    assert served.projects == []
    assert "sandbox 'base' has no folder .fact/sandboxes/base/" in served.refused[0].error
    assert (served.refused[0].home_sha, served.refused[0].sandbox) == (sha, "base")  # the refusal's dedupe key


async def test_the_control_worker_serves_a_docker_project_without_docker(
    settings: Settings, home: Home, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hosted control worker has no Docker: it serves the version and leaves the images to the runners."""
    home.push(_sandbox_files())
    monkeypatch.setattr(sandboxes, "DOCKER", "docker-not-installed-here")
    runner = LocalRunner(settings, remote_url=lambda _: _url(home))
    refs = [ProjectRef(name=project, home="acme/home")]

    served = await serve(settings, runner, None, refs, build_sandboxes=False)

    assert ([p.project for p in served.projects], served.refused) == ([project], [])
    assert served.projects[0].sandbox_images == {}


async def test_docker_unavailable_refuses_a_runners_version_as_its_machines_problem(
    settings: Settings, home: Home, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner stays up: the version is a `machine` refusal, retried each round, never an exit."""
    home.push(_sandbox_files())
    monkeypatch.setattr(sandboxes, "DOCKER", "docker-not-installed-here")
    runner = LocalRunner(settings, remote_url=lambda _: _url(home))
    refs = [ProjectRef(name=project, home="acme/home")]
    refused: list[Refused] = []

    assert await load_projects(settings, runner, "f" * 40, refs, refused=refused) == []

    (item,) = refused
    assert (item.refusal_class, item.cause, item.settled) == (RefusalClass.MACHINE, "docker", False)
    assert "Docker is not available" in item.error


async def test_a_runner_with_a_local_entry_for_the_pool_builds_no_image_and_needs_no_docker(
    settings: Settings, home: Home, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner decides how it runs a pool: with a `local` entry it builds no image (else `docker`, the default)."""
    home.push(_sandbox_files())
    monkeypatch.setattr(sandboxes, "DOCKER", "docker-not-installed-here")
    entry = RunnerPool(pool=f"{project}/docker", type="local")
    local = settings.model_copy(update={"runner": RunnerSettings(pools=[entry])})
    runner = LocalRunner(local, remote_url=lambda _: _url(home))
    refused: list[Refused] = []

    (loaded,) = await load_projects(
        local, runner, "f" * 40, [ProjectRef(name=project, home="acme/home")], refused=refused
    )

    assert refused == []
    assert (loaded.pool.name, loaded.run_as.type, loaded.sandbox_images) == (f"{project}/docker", "local", {})


async def test_a_project_naming_no_sandbox_loads_on_a_docker_runner_with_the_stock_image(
    settings: Settings, home: Home, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `default_sandbox` and no `.fact/sandboxes/`: its workflows run on fact's stock image, never refused."""
    workflow = WORKFLOW.replace('    sandbox = "tiny"\n', "")
    home.push(
        {".fact/workflows/boxed.py": workflow, ".fact/project.yaml": CONFIG.replace("default_sandbox: base\n", "")}
    )
    asked: list[Mapping[str, Collection[str]]] = []

    async def built(_project: str, _checkout: Path, needs: Mapping[str, Collection[str]], _cache: object) -> dict:
        asked.append(needs)
        return {name: f"{name}:built" for name in needs}

    monkeypatch.setattr(version_checks, "build_sandboxes", built)

    loaded = await load_project(project, "acme/home", lambda _: _url(home), settings.pinned_dir, "f" * 40)

    assert loaded.sandbox_images == {STOCK_SANDBOX: f"{STOCK_SANDBOX}:built"}
    assert [set(needs) for needs in asked] == [{STOCK_SANDBOX}]
