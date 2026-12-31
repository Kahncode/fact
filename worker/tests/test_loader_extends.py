"""Loading a home whose `.fact/project.yaml` extends a base: `stock` at the factory SHA, or a repository at a ref."""

from pathlib import Path

import pytest
from fact.core import generations
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.worker.bases import Bases
from fact.worker.generation import serve
from fact.worker.generation_records import record_replaced
from fact.worker.loader import WorkflowLoadError, factory_sha, load_project
from fact.worker.runners import LocalRunner
from fact.worker.workflow_imports import module_name
from home_repo import HELLO, ROUTE, ROUTE_FILE, HomeRepo, _git, _project

pytestmark = pytest.mark.usefixtures("harness_token", "runs_local")

PROJECT = 'name: acme\nfact: ">=0.36"\nrepositories: [{full_name: acme/home, role: app}]\n'
EXTENDS = PROJECT + "extends: {repo: acme/base, ref: main}\n"
REPO_YAML = "test: [[uv, run, pytest]]\n"


def _push_only(repo: HomeRepo, files: dict[str, str]) -> str:
    """Commit and push exactly `files`, no `route` hook added."""
    for rel, text in files.items():
        (repo.seed / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo.seed / rel).write_text(text, encoding="utf-8")
    _git("add", ".", cwd=repo.seed)
    _git("commit", "-m", "update", cwd=repo.seed)
    _git("push", "origin", "HEAD:main", cwd=repo.seed)
    return _git("rev-parse", "HEAD", cwd=repo.seed)


@pytest.fixture
def repos(tmp_path: Path) -> dict[str, HomeRepo]:
    (tmp_path / "home").mkdir()
    (tmp_path / "base").mkdir()
    return {"acme/home": HomeRepo(tmp_path / "home"), "acme/base": HomeRepo(tmp_path / "base")}


@pytest.fixture
def runner(settings: Settings, repos: dict[str, HomeRepo]) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda name: repos[name].bare.as_uri())


async def test_a_home_extending_stock_runs_facts_own_workflows_prompts_and_route(
    settings: Settings, repos: dict[str, HomeRepo], runner: LocalRunner
) -> None:
    files = {".fact/project.yaml": PROJECT + "extends: stock\n", ".fact/repo.yaml": REPO_YAML}
    sha = _push_only(repos["acme/home"], files)
    factory = await factory_sha()

    loaded = await load_project(_project(), "acme/home", runner.remote_url, settings.pinned_dir, factory)

    assert loaded.home_sha == sha
    assert {"Standard", "Chat"} <= {cls.__name__ for cls in loaded.workflows}
    assert "route" in loaded.hooks
    assert (loaded.checkout / ".fact" / "prompts" / "implement.md").is_file()  # fact's prompts at the factory SHA
    assert loaded.base is not None
    assert (loaded.base.repo, loaded.base.sha, loaded.base.pinned_sha) == ("stock", factory, None)
    assert loaded.home_tree == _git("rev-parse", f"{sha}:.fact", cwd=loaded.home_clone)
    assert loaded.config_version != loaded.home_tree  # the base's tree is in it


async def test_a_repository_base_loads_at_its_refs_sha_and_a_new_commit_on_it_is_a_new_version(
    settings: Settings, repos: dict[str, HomeRepo], runner: LocalRunner
) -> None:
    base, home = repos["acme/base"], repos["acme/home"]
    first_base = base.push({".fact/workflows/hello.py": HELLO, ".fact/schedules/nightly.yaml": "nope\n"})
    sha = _push_only(home, {".fact/project.yaml": EXTENDS, ".fact/repo.yaml": REPO_YAML})
    project, bases = _project(), Bases.of(settings, runner.remote_url)

    first = await load_project(project, "acme/home", runner.remote_url, settings.pinned_dir, "f" * 40, bases=bases)
    moved_base = base.push({".fact/workflows/hello.py": HELLO + "\n# changed\n"})
    bases.new_round()
    second = await load_project(project, "acme/home", runner.remote_url, settings.pinned_dir, "f" * 40, bases=bases)

    assert [cls.__name__ for cls in first.workflows] == ["Hello"]
    assert not (first.checkout / ".fact" / "schedules").exists()  # never the base's schedules
    assert first.base is not None
    assert second.base is not None
    assert (first.home_sha, first.base.sha, second.home_sha, second.base.sha) == (sha, first_base, sha, moved_base)
    assert second.config_version != first.config_version
    assert second.version != first.version
    file = first.checkout / ".fact" / "workflows" / "hello.py"
    assert module_name(project, first.config_version, file) != module_name(project, second.config_version, file)
    assert await bases.moved(project) == moved_base  # what the config round compares


async def test_a_project_file_replaces_the_bases_and_the_base_is_loaded_again_at_its_recorded_sha(
    settings: Settings, repos: dict[str, HomeRepo], runner: LocalRunner
) -> None:
    base, home = repos["acme/base"], repos["acme/home"]
    recorded = base.push({".fact/workflows/hello.py": HELLO, ".fact/prompts/implement.md": "base\n"})
    base.push({".fact/prompts/implement.md": "moved\n"})
    files = {".fact/project.yaml": EXTENDS, ".fact/prompts/review.md": "own\n", ROUTE_FILE: ROUTE}
    _push_only(home, files)

    loaded = await load_project(
        _project(), "acme/home", runner.remote_url, settings.pinned_dir, "f" * 40, base_sha=recorded
    )

    prompts = loaded.checkout / ".fact" / "prompts"
    assert (prompts / "implement.md").read_text(encoding="utf-8") == "base\n"  # the recorded SHA, not the ref's now
    assert (prompts / "review.md").read_text(encoding="utf-8") == "own\n"
    assert (loaded.checkout / ".fact" / "hooks" / "route.py").read_text(encoding="utf-8") == ROUTE


async def test_a_base_that_itself_extends_or_lacks_its_folder_is_refused(
    settings: Settings, repos: dict[str, HomeRepo], runner: LocalRunner
) -> None:
    base, home = repos["acme/base"], repos["acme/home"]
    base.push({".fact/project.yaml": "extends: stock\n", ".fact/workflows/hello.py": HELLO})
    _push_only(home, {".fact/project.yaml": EXTENDS})

    with pytest.raises(WorkflowLoadError, match="itself extends a base") as nested:
        await load_project(_project(), "acme/home", runner.remote_url, settings.pinned_dir, "f" * 40)
    _push_only(home, {".fact/project.yaml": EXTENDS.replace("ref: main}", "ref: main, path: elsewhere}")})
    with pytest.raises(WorkflowLoadError, match="no elsewhere/ folder") as missing:
        await load_project(_project(), "acme/home", runner.remote_url, settings.pinned_dir, "f" * 40)

    assert nested.value.refusal_class == missing.value.refusal_class == "project"  # until the base or home moves


async def test_a_restarted_generation_serves_each_version_on_the_base_it_recorded(
    settings: Settings, repos: dict[str, HomeRepo], runner: LocalRunner
) -> None:
    base = repos["acme/base"]
    first_base = base.push({".fact/workflows/hello.py": HELLO})
    _push_only(repos["acme/home"], {".fact/project.yaml": EXTENDS})
    project, factory = _project(), await factory_sha()
    refs = [ProjectRef(name=project, home="acme/home")]
    directory = generations.generations_dir(settings.data_dir)
    created = generations.create(directory, factory)
    old = (await serve(settings, runner, created.id, refs)).projects[0]
    moved_base = base.push({".fact/workflows/hello.py": HELLO + "\n# moved\n"})
    new = await load_project(project, "acme/home", runner.remote_url, settings.pinned_dir, factory)
    record_replaced(settings, created.id, old, new)
    base.push({".fact/workflows/hello.py": HELLO + "\n# moved again, not loaded yet\n"})

    served = await serve(settings, runner, created.id, refs)

    assert [(p.version, p.base.sha if p.base else None) for p in served.projects] == [(new.version, moved_base)]
    assert [(p.version, p.base.sha if p.base else None) for p in served.draining] == [(old.version, first_base)]
