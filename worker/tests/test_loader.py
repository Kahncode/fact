"""Loading a project's workflows from a temporary home repository, pinned to its default branch's SHA."""

import os
import stat
from pathlib import Path

import pytest
import temporal_server
from fact.core.refusals import RefusalClass
from fact.core.settings import REPO_ROOT, Settings
from fact.core.settings_sections import ProjectRef
from fact.core.version import VERSION
from fact.sdk.base import FactWorkflow
from fact.worker.generation import Refused, load_projects
from fact.worker.loader import (
    IncompatibleProjectError,
    WorkflowLoadError,
    config_tree,
    default_branch_sha,
    factory_sha,
    load_project,
    sandbox_runner,
    version_id,
)
from fact.worker.project_pins import remove_project_pins
from fact.worker.runners import LocalRunner
from fact.worker.workflow_imports import load_workflows
from home_repo import HELLO, HOME, HomeRepo, _git, _project
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Worker

pytestmark = pytest.mark.usefixtures("runs_local")  # these runners run their pools `local`

WINDOWS_MAX_PATH = 260


@pytest.fixture
def home(tmp_path: Path) -> HomeRepo:
    return HomeRepo(tmp_path)


@pytest.fixture
def runner(settings: Settings, home: HomeRepo) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: home.bare.as_uri())


async def test_loads_workflows_pinned_to_the_default_branch(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    sha = home.push({".fact/workflows/hello.py": HELLO, ".fact/workflows/_shared.py": "raise RuntimeError\n"})
    project = _project()

    loaded = await load_project(project, HOME, runner.remote_url, settings.pinned_dir, "f" * 40)

    assert loaded.home_sha == sha
    assert loaded.checkout == settings.pinned_dir / "projects" / project / sha
    assert _git("rev-parse", "HEAD", cwd=loaded.checkout) == sha
    assert [cls.__name__ for cls in loaded.workflows] == ["Hello"]
    assert issubclass(loaded.workflows[0], FactWorkflow)
    tree = _git("rev-parse", f"{sha}:.fact", cwd=loaded.checkout)
    assert (loaded.config_version, loaded.version) == (tree, f"{'f' * 12}+{tree}")
    assert loaded.task_queue == loaded.deployment_name == f"wf-{project}"


async def test_loads_from_a_data_dir_whose_pinned_clone_s_own_files_pass_windows_path_limit(
    tmp_path: Path, home: HomeRepo, runner: LocalRunner
) -> None:
    sha = home.push({".fact/workflows/hello.py": HELLO})
    project = _project()
    # a runner's data dir under a user name such as `José` and deep enough that the clone's pack files pass 260
    # characters (MAX_PATH), while the checkout and its `.fact/` files stay under it
    folder = tmp_path / "José data"
    pad = WINDOWS_MAX_PATH - 30 - len(str(folder / "x" / "projects" / project / sha))
    pinned_dir = folder / ("p" * pad)

    loaded = await load_project(project, HOME, runner.remote_url, pinned_dir, "f" * 40)

    assert loaded.home_sha == sha
    assert [cls.__name__ for cls in loaded.workflows] == ["Hello"]
    assert max(len(str(p)) for p in (loaded.checkout / ".git" / "objects" / "pack").iterdir()) > WINDOWS_MAX_PATH


async def test_reuses_the_checkout_and_follows_new_commits(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    first_sha = home.push({".fact/workflows/hello.py": HELLO})
    project = _project()
    first = await load_project(project, HOME, runner.remote_url, settings.pinned_dir, "f" * 40)
    marker = first.checkout / "untracked.txt"
    marker.write_text("kept\n", encoding="utf-8")

    again = await load_project(project, HOME, runner.remote_url, settings.pinned_dir, "f" * 40)
    assert again.checkout == first.checkout
    assert marker.exists()  # reused, not re-created

    second_sha = home.push({"README.md": "new\n"})
    moved = await load_project(project, HOME, runner.remote_url, settings.pinned_dir, "f" * 40)
    assert moved.home_sha == second_sha != first_sha
    assert moved.checkout.name == second_sha
    assert (moved.config_version, moved.version) == (first.config_version, first.version)  # `.fact/` did not change
    assert first.checkout.exists()  # the old version's checkout stays for runs pinned to it


async def test_the_fact_tree_of_a_new_head_is_read_in_the_current_clone_without_a_checkout(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    home.push({".fact/workflows/hello.py": HELLO})
    current = await load_project(_project(), HOME, runner.remote_url, settings.pinned_dir, "f" * 40)
    url = home.bare.as_uri()

    outside = home.push({"README.md": "new\n"})
    assert await config_tree(url, current.checkout, await default_branch_sha(url, settings.pinned_dir)) == (
        current.config_version
    )
    changed = home.push({".fact/workflows/hello.py": HELLO + "\n# changed\n"})

    assert await config_tree(url, current.checkout, changed) != current.config_version
    assert not (settings.pinned_dir / "projects" / current.project / outside).exists()  # nothing checked out


async def test_a_clone_cut_short_is_never_loaded(settings: Settings, home: HomeRepo, runner: LocalRunner) -> None:
    sha = home.push({".fact/workflows/hello.py": HELLO})
    project = _project()
    partial = settings.pinned_dir / "projects" / project / f".{sha[:12]}.{os.getpid()}.clone"  # a clone cut short
    partial.mkdir(parents=True)
    (partial / "junk.txt").write_text("partial\n", encoding="utf-8")

    loaded = await load_project(project, HOME, runner.remote_url, settings.pinned_dir, "f" * 40)

    assert [cls.__name__ for cls in loaded.workflows] == ["Hello"]
    assert not partial.exists()


async def test_module_that_fails_to_import_names_the_file(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    home.push({".fact/workflows/broken.py": "import does_not_exist_anywhere\n"})

    with pytest.raises(WorkflowLoadError, match=r"broken\.py: ModuleNotFoundError") as info:
        await load_project(_project(), HOME, runner.remote_url, settings.pinned_dir, "f" * 40)
    assert "does_not_exist_anywhere" in str(info.value)


async def test_invalid_project_name_is_refused(settings: Settings, runner: LocalRunner) -> None:
    with pytest.raises(WorkflowLoadError, match="invalid project name"):
        await load_project("../escape", HOME, runner.remote_url, settings.pinned_dir, "f" * 40)


async def test_loaded_workflow_passes_the_sandbox(settings: Settings, home: HomeRepo, runner: LocalRunner) -> None:
    home.push({".fact/workflows/hello.py": HELLO})
    loaded = await load_project(_project(), HOME, runner.remote_url, settings.pinned_dir, "f" * 40)
    env_cm = await temporal_server.start_time_skipping(data_converter=pydantic_data_converter)
    async with env_cm as env:
        # the worker imports each workflow again inside the sandbox and refuses one that fails there
        Worker(
            env.client, task_queue=loaded.task_queue, workflows=list(loaded.workflows), workflow_runner=sandbox_runner()
        )


async def test_a_version_failing_the_check_is_refused_as_incompatible(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    home.push({".fact/workflows/hello.py": "from temporalio import workflow as _w\n" + HELLO})
    refused: list[Refused] = []

    refs = [ProjectRef(name=_project(), home=HOME)]
    assert await load_projects(settings, runner, "f" * 40, refs, refused=refused) == []

    assert refused
    assert all(r.incompatible for r in refused)  # what the API holds the tasks on and answers 409 for
    assert all("fails fact.sdk.check" in r.error and "line 1: imports temporalio" in r.error for r in refused)
    with pytest.raises(IncompatibleProjectError):
        await load_project(_project(), HOME, runner.remote_url, settings.pinned_dir, "f" * 40)


def test_version_id_format() -> None:
    factory, config = "a" * 40, "b" * 40
    version = version_id(factory, config)
    assert version == f"{'a' * 12}+{config}"
    assert len(version) <= 64  # noqa: PLR2004 - the `worker_version` column


async def test_factory_sha_is_the_checkout_head(tmp_path: Path) -> None:
    assert await factory_sha(REPO_ROOT) == _git("rev-parse", "HEAD", cwd=REPO_ROOT)
    assert await factory_sha(tmp_path) == "unknown"


async def test_factory_sha_of_an_image_is_the_one_it_was_built_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FACT_FACTORY_SHA", "a" * 40)
    assert await factory_sha(tmp_path) == "a" * 40
    monkeypatch.setenv("FACT_FACTORY_SHA", "not a sha")
    assert await factory_sha(tmp_path) == "unknown"


async def test_load_projects_skips_a_project_that_fails(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    home.push({".fact/workflows/broken.py": "raise RuntimeError('boom')\n"})  # every project's home is this repo

    assert await load_projects(settings, runner, "f" * 40, [ProjectRef(name=_project(), home=HOME)]) == []


def test_files_that_map_to_one_module_name_are_refused(tmp_path: Path) -> None:
    workflows_dir = tmp_path / ".fact" / "workflows"
    workflows_dir.mkdir(parents=True)
    (workflows_dir / "a-b.py").write_text("", encoding="utf-8")
    (workflows_dir / "a_b.py").write_text("", encoding="utf-8")

    with pytest.raises(WorkflowLoadError, match=r"a_b\.py: its module name .* is taken by .*a-b\.py"):
        load_workflows(_project(), tmp_path, "e" * 40)


async def test_two_projects_sharing_a_home_serve_the_first_and_refuse_the_second_as_the_factorys(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    home.push({".fact/workflows/hello.py": HELLO})
    twins = [ProjectRef(name=_project(), home=HOME), ProjectRef(name=_project(), home=HOME)]
    refused: list[Refused] = []

    served = await load_projects(settings, runner, "f" * 40, twins, refused=refused)

    assert [p.project for p in served] == [twins[0].name]  # the load goes on
    (item,) = refused
    assert (item.project, item.refusal_class, item.cause, item.subject) == (
        twins[1].name,
        RefusalClass.FACTORY,
        "shared_home",
        HOME,
    )


def _project_yaml(name: str, fact_range: str) -> str:
    return f"name: {name}\nfact: {fact_range!r}\nrepositories: [{{full_name: {HOME}, role: app}}]\n"


async def test_a_project_whose_range_excludes_this_fact_is_refused_and_the_others_served(
    settings: Settings, tmp_path: Path
) -> None:
    for name in ("old", "ok"):
        (tmp_path / name).mkdir()
    homes = {name: HomeRepo(tmp_path / name) for name in ("old", "ok")}
    homes["old"].push(
        {".fact/project.yaml": _project_yaml("old", "~0.0"), ".fact/workflows/hello.py": "raise ImportError\n"}
    )
    homes["ok"].push({".fact/project.yaml": _project_yaml("ok", f"~{VERSION}"), ".fact/workflows/hello.py": HELLO})
    old, ok = _project(), _project()
    refs = [ProjectRef(name=old, home="acme/old"), ProjectRef(name=ok, home="acme/ok")]
    runner = LocalRunner(settings, remote_url=lambda name: homes[name.removeprefix("acme/")].bare.as_uri())
    refused: list[Refused] = []

    served = await load_projects(settings, runner, "f" * 40, refs, refused=refused)

    assert [p.project for p in served] == [ok]
    (refusal,) = refused
    assert refusal.project == old
    assert "declares fact '~0.0'" in refusal.error
    assert f"this factory runs fact {VERSION}: move its range" in refusal.error  # before its workflows imported
    assert (refusal.refusal_class, refusal.file) == (RefusalClass.PROJECT, ".fact/project.yaml")
    with pytest.raises(IncompatibleProjectError):
        await load_project(old, "acme/old", runner.remote_url, settings.pinned_dir, "f" * 40)


async def test_a_range_only_newer_versions_satisfy_is_the_factorys_to_upgrade(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    project = _project()
    home.push({".fact/project.yaml": _project_yaml(project, "~99.0"), ".fact/workflows/hello.py": HELLO})
    refused: list[Refused] = []

    assert await load_projects(settings, runner, "f" * 40, [ProjectRef(name=project, home=HOME)], refused=refused) == []

    (item,) = refused
    assert (item.refusal_class, item.cause, item.subject) == (RefusalClass.FACTORY, "fact_version", "~99.0")
    assert "upgrade the factory" in item.error


async def test_a_version_naming_a_pool_it_does_not_declare_is_refused_as_its_own_problem(
    settings: Settings, home: HomeRepo, runner: LocalRunner
) -> None:
    project = _project()
    config = f"name: {project}\nfact: '~0.21'\nrepositories: [{{full_name: {HOME}, role: app}}]\n"
    home.push({".fact/workflows/hello.py": HELLO, ".fact/project.yaml": config})
    home.push({".fact/project.yaml": config + "runner_pool: gpu\n"})
    refused: list[Refused] = []

    assert await load_projects(settings, runner, "f" * 40, [ProjectRef(name=project, home=HOME)], refused=refused) == []

    (item,) = refused  # its `error` notification's body is this error (`notify_refused`): a commit settles it
    assert item.refusal_class is RefusalClass.PROJECT
    assert "runner_pool 'gpu' names none of the project's pools (pools: local)" in item.error


def test_a_deleted_projects_pins_go_and_no_other_projects(tmp_path: Path) -> None:
    acme, beta = tmp_path / "projects" / "acme", tmp_path / "projects" / "beta" / ("b" * 40)
    for folder in (acme / ("a" * 40) / ".git", acme / f".{'c' * 12}.1.clone", acme / ".trash-old", beta):
        folder.mkdir(parents=True)
    pack = acme / ("a" * 40) / ".git" / "pack"
    pack.write_text("x", encoding="utf-8")
    pack.chmod(stat.S_IREAD)  # git leaves its objects read-only

    remove_project_pins(tmp_path, "acme")
    remove_project_pins(tmp_path, "acme")  # already gone: nothing to do

    assert not acme.exists()
    assert beta.is_dir()
