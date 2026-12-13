from pathlib import Path

import pytest
from fact.core.classification import ClassifyPaths
from fact.core.config_files import ConfigError
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.pools import RunnerPoolSettings
from fact.core.project_config import (
    for_project,
    load_project_config,
    load_repo_config,
    planning_path_allowed,
    project_pool,
    project_pools,
)
from fact.core.settings import REPO_ROOT, Settings
from pydantic import ValidationError


def _write(root: Path, name: str, text: str) -> Path:
    (root / ".fact").mkdir(exist_ok=True)
    (root / ".fact" / name).write_text(text, encoding="utf-8")
    return root


def test_committed_config_files_validate() -> None:
    pool = project_pool("fact", load_project_config(REPO_ROOT))  # fact's own `docker` pool, in its project.yaml
    assert (pool.name, pool.type) == ("fact/docker", None)  # served by the runners holding its tokens
    load_repo_config(REPO_ROOT)


def test_the_factory_project_needs_no_repository_and_runs_on_the_factory_pool() -> None:
    config = load_project_config(REPO_ROOT / "factory", factory=True)  # the shipped `factory/.fact/project.yaml`
    settings = Settings()

    assert config.repositories == []
    factory = for_project(FACTORY_PROJECT, config, settings)
    assert factory.runner_pool == settings.factory.runner_pool
    assert factory.pools == settings.pools  # the factory's own pools, which no other project has
    assert project_pool(FACTORY_PROJECT, factory).name == f"_factory/{settings.factory.runner_pool}"


def test_a_project_declares_several_pools_and_runs_on_the_one_it_names(tmp_path: Path) -> None:
    pools = (
        "pools:\n  - {name: home}\n  - {name: office, max_concurrent_runs: 5}\n"
        "  - {name: actions, type: github}\nrunner_pool: office\n"
    )
    config = load_project_config(_write(tmp_path, "project.yaml", BASE + pools))

    assert [p.name for p in project_pools("acme", config)] == ["acme/home", "acme/office", "acme/actions"]
    assert (project_pool("acme", config).name, project_pool("acme", config).max_concurrent_runs) == ("acme/office", 5)


def test_a_project_declaring_no_pool_has_one_local_pool(tmp_path: Path) -> None:
    config = load_project_config(_write(tmp_path, "project.yaml", BASE))
    assert [(p.name, p.type) for p in project_pools("acme", config)] == [("acme/local", None)]


@pytest.mark.parametrize(
    ("pools", "error"),
    [
        ("pools: [{name: docker}]\nrunner_pool: gpu\n", "runner_pool 'gpu' names none of the project"),
        ("pools: [{name: a}, {name: a}]\nrunner_pool: a\n", "pool names must be unique: a"),
        ("pools: [{name: a, blocks: [b]}, {name: b}]\nrunner_pool: a\n", "blocks"),
    ],
)
def test_a_runner_pool_off_the_projects_own_pools_or_an_unknown_pool_field_is_refused(
    tmp_path: Path, pools: str, error: str
) -> None:
    _write(tmp_path, "project.yaml", BASE + pools)
    with pytest.raises(ConfigError, match=error):
        load_project_config(tmp_path)


@pytest.mark.parametrize("name", ["acme", FACTORY_PROJECT])  # a home naming itself `_factory` is no factory project
def test_any_other_project_still_needs_its_repositories(tmp_path: Path, name: str) -> None:
    _write(tmp_path, "project.yaml", f'name: {name}\nfact: "~0.1"\n')
    with pytest.raises(ConfigError) as exc:
        load_project_config(tmp_path)
    assert "repositories" in str(exc.value)


def test_a_default_workflow_is_refused(tmp_path: Path) -> None:
    """Routing is the `route` hook's code: `workflows.default` is no field."""
    _write(
        tmp_path,
        "project.yaml",
        'name: p\nfact: "~0.1"\nrepositories: [{full_name: a/b, role: x}]\nworkflows: {default: standard}\n',
    )
    with pytest.raises(ConfigError, match="default"):
        load_project_config(tmp_path)


def test_project_missing_name(tmp_path: Path) -> None:
    _write(tmp_path, "project.yaml", "repositories: [{full_name: a/b, role: x}]\n")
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
        "name: p\nfact: '~0.22'\nrepositories: [{full_name: a/b, role: x}]\ntask_source: {type: github}\n",
    )
    with pytest.raises(ConfigError, match="task_source"):
        load_project_config(tmp_path)


def test_a_harness_or_model_in_the_project_yaml_is_refused(tmp_path: Path) -> None:
    _write(tmp_path, "project.yaml", BASE + "defaults: {harness: claude-code, model: opus}\n")
    with pytest.raises(ConfigError, match="defaults"):  # harnesses are values in the workflows' code
        load_project_config(tmp_path)


def test_missing_file_named(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"repo.yaml"):
        load_repo_config(tmp_path)


BASE = "name: p\nfact: '~0.22'\nrepositories: [{full_name: a/b, role: x}]\n"


@pytest.mark.parametrize(
    ("setting", "line"),
    [
        ("merge_method", "merge_method: squash"),
        ("auto_merge", "auto_merge: true"),
        ("classify.schema_paths", "classify: {schema_paths: []}"),
    ],
)
def test_merge_and_classify_settings_are_refused_as_the_change_set_steps(
    tmp_path: Path, setting: str, line: str
) -> None:
    _write(tmp_path, "project.yaml", BASE + line + "\n")
    with pytest.raises(ConfigError, match=rf"{setting}: Extra inputs are not permitted"):
        load_project_config(tmp_path)


def test_classify_paths_default_empty_and_load_from_the_file(tmp_path: Path) -> None:
    assert load_project_config(_write(tmp_path, "project.yaml", BASE)).classify == ClassifyPaths()
    _write(
        tmp_path,
        "project.yaml",
        BASE + "classify: {always_review_paths: [core/**], review_before_merge_paths: [.github/**]}\n",
    )
    loaded = load_project_config(tmp_path).classify
    assert (loaded.always_review_paths, loaded.review_before_merge_paths) == (["core/**"], [".github/**"])


def test_an_old_runner_pool_mapping_says_where_its_fields_moved(tmp_path: Path) -> None:
    _write(tmp_path, "project.yaml", BASE + "runner_pool: {type: docker, max_concurrent_runs: 3}\n")
    with pytest.raises(ConfigError, match=r"runner_pool: .*under `pools` in this file"):
        load_project_config(tmp_path)


@pytest.mark.parametrize("name", ["python-", "py.", "a..b", "-py", "Py"])
def test_a_sandbox_name_docker_refuses_in_a_tag_is_refused(tmp_path: Path, name: str) -> None:
    _write(tmp_path, "project.yaml", BASE + f"default_sandbox: '{name}'\n")
    with pytest.raises(ConfigError, match="default_sandbox"):
        load_project_config(tmp_path)


@pytest.mark.parametrize(
    "field", ["type: docker", "type: local", "memory: 8g", "cpus: 4", "pids: 4096", "run_args: [--privileged]"]
)
def test_how_a_machine_runs_a_pool_is_refused_in_a_projects_config(tmp_path: Path, field: str) -> None:
    """A runner decides how it runs a pool: a project's pool says only its name and cap (a `github` one more)."""
    _write(tmp_path, "project.yaml", BASE + f"pools:\n  - name: docker\n    {field}\nrunner_pool: docker\n")
    with pytest.raises(ConfigError, match=r"pools\.0"):
        load_project_config(tmp_path)


def test_a_github_pool_still_loads(tmp_path: Path) -> None:
    pools = "pools:\n  - {name: actions, type: github, workflow: runner.yaml}\nrunner_pool: actions\n"
    pool = project_pool("acme", load_project_config(_write(tmp_path, "project.yaml", BASE + pools)))
    assert (pool.name, pool.runner_workflow) == ("acme/actions", "runner.yaml")


def test_a_runner_workflow_is_refused_off_a_github_pool() -> None:
    with pytest.raises(ValidationError, match="workflow: only for type github"):
        RunnerPoolSettings(name="pc", workflow="runner.yaml")


@pytest.mark.parametrize("pool_type", [None, "github"])
def test_a_pool_validates_again_from_its_full_dump(pool_type: str | None) -> None:
    pool = RunnerPoolSettings(name="p", type=pool_type)  # the API answers every field, defaults included
    assert RunnerPoolSettings.model_validate(pool.model_dump(mode="json")) == pool


def test_planning_paths_match_whole_paths() -> None:
    globs = ["docs/**", "*.md"]
    allowed = ["docs/spec/08-planning.md", "AGENTS.md"]
    assert [
        p for p in [*allowed, "core/README.md", "src/notes.md", "core/x.py"] if planning_path_allowed(p, globs)
    ] == (allowed)
