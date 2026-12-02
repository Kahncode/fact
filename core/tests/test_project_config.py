from pathlib import Path

import pytest
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.pools import RunnerPoolSettings
from fact.core.project_config import (
    ConfigError,
    for_project,
    load_project_config,
    load_repo_config,
    planning_path_allowed,
    project_pool,
)
from fact.core.settings import REPO_ROOT, Settings
from fact.core.types import Route
from pydantic import ValidationError


def _write(root: Path, name: str, text: str) -> Path:
    (root / ".fact").mkdir(exist_ok=True)
    (root / ".fact" / name).write_text(text, encoding="utf-8")
    return root


def test_committed_config_files_validate() -> None:
    project_pool(load_project_config(REPO_ROOT), Settings())  # its pool is one the committed fact.yaml defines
    load_repo_config(REPO_ROOT)


def test_the_factory_project_needs_no_repository_nor_workflow_and_runs_on_the_factory_pool() -> None:
    config = load_project_config(REPO_ROOT / "factory", factory=True)  # the shipped `factory/.fact/project.yaml`
    settings = Settings()

    assert (config.repositories, config.default_workflow) == ([], None)
    assert for_project(FACTORY_PROJECT, config, settings).runner_pool == settings.factory.runner_pool
    project_pool(for_project(FACTORY_PROJECT, config, settings), settings)  # a pool the committed fact.yaml defines


@pytest.mark.parametrize("name", ["acme", FACTORY_PROJECT])  # a home naming itself `_factory` is no factory project
def test_any_other_project_still_needs_its_repositories_and_default_workflow(tmp_path: Path, name: str) -> None:
    _write(tmp_path, "project.yaml", f'name: {name}\nfact: "~0.1"\n')
    with pytest.raises(ConfigError) as exc:
        load_project_config(tmp_path)
    assert "repositories" in str(exc.value)
    assert "workflows" in str(exc.value)


def test_project_missing_name(tmp_path: Path) -> None:
    _write(tmp_path, "project.yaml", "repositories: [{full_name: a/b, role: x}]\nworkflows: {default: s}\n")
    with pytest.raises(ConfigError) as exc:
        load_project_config(tmp_path)
    assert "project.yaml" in str(exc.value)
    assert "name" in str(exc.value)


def test_command_as_string_rejected(tmp_path: Path) -> None:
    _write(tmp_path, "repo.yaml", "test:\n  - uv run pytest\n")
    with pytest.raises(ConfigError) as exc:
        load_repo_config(tmp_path)
    assert "repo.yaml" in str(exc.value)
    assert "test.0" in str(exc.value)


def test_github_task_source_needs_repo(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "project.yaml",
        "name: p\nfact: '~0.10'\nrepositories: [{full_name: a/b, role: x}]\ntask_source: {kind: github}\nworkflows: {default: s}\n",
    )
    with pytest.raises(ConfigError, match="task_source"):
        load_project_config(tmp_path)


def test_project_defaults_fill_in_the_route(tmp_path: Path) -> None:
    _write(tmp_path, "project.yaml", BASE + "defaults: {model: opus}\n")
    assert load_project_config(tmp_path).defaults == Route(harness="claude-code", model="opus")


def test_missing_file_named(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"repo.yaml"):
        load_repo_config(tmp_path)


BASE = "name: p\nfact: '~0.10'\nrepositories: [{full_name: a/b, role: x}]\nworkflows: {default: s}\n"


@pytest.mark.parametrize(
    ("setting", "line"),
    [("merge_method", "merge_method: squash"), ("auto_merge", "auto_merge: true"), ("classify", "classify: {}")],
)
def test_merge_and_classify_settings_are_refused_as_the_change_set_steps(
    tmp_path: Path, setting: str, line: str
) -> None:
    _write(tmp_path, "project.yaml", BASE + line + "\n")
    with pytest.raises(ConfigError, match=rf"{setting}: Extra inputs are not permitted"):
        load_project_config(tmp_path)


def test_an_old_runner_pool_mapping_says_where_its_fields_moved(tmp_path: Path) -> None:
    _write(tmp_path, "project.yaml", BASE + "runner_pool: {kind: docker, max_concurrent_runs: 3}\n")
    with pytest.raises(ConfigError, match=r"runner_pool: .*under `pools` in fact\.yaml"):
        load_project_config(tmp_path)


@pytest.mark.parametrize("name", ["python-", "py.", "a..b", "-py", "Py"])
def test_a_sandbox_name_docker_refuses_in_a_tag_is_refused(tmp_path: Path, name: str) -> None:
    _write(tmp_path, "project.yaml", BASE + f"default_sandbox: '{name}'\n")
    with pytest.raises(ConfigError, match="default_sandbox"):
        load_project_config(tmp_path)


def test_docker_only_field_refused_on_a_local_pool() -> None:
    with pytest.raises(ValidationError, match="memory: only for kind docker"):
        RunnerPoolSettings(name="p", kind="local", memory="4g")


def test_a_github_pool_takes_the_container_limits_and_names_its_runner_workflow() -> None:
    pool = RunnerPoolSettings(name="actions", kind="github", memory="4g", run_args=["--init"])
    assert (pool.runner_workflow, pool.memory, pool.run_args) == ("fact-runner.yaml", "4g", ["--init"])
    assert RunnerPoolSettings(name="pc", kind="docker").runner_workflow is None
    with pytest.raises(ValidationError, match="workflow: only for kind github"):
        RunnerPoolSettings(name="pc", kind="docker", workflow="runner.yaml")


def test_planning_paths_match_whole_paths() -> None:
    globs = ["docs/**", "*.md"]
    allowed = ["docs/spec/08-planning.md", "AGENTS.md"]
    assert [
        p for p in [*allowed, "core/README.md", "src/notes.md", "core/x.py"] if planning_path_allowed(p, globs)
    ] == (allowed)
