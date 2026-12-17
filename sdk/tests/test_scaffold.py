"""`python -m fact.sdk.scaffold`: `project.yaml` extending the stock and `repo.yaml`, written where `.fact/` lacks them."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from fact.core.onboarding import OnboardingChoices, ScaffoldInput
from fact.sdk import check
from fact.sdk.scaffold import main, scaffold

SPEC = ScaffoldInput(project="widget", home="acme/widget")  # New project's defaults


def _git(clone: Path, *args: str) -> str:
    argv = ["git", *args]
    return subprocess.run(argv, cwd=clone, check=True, capture_output=True, text=True).stdout  # noqa: S603


def _clone(tmp_path: Path) -> Path:
    """Return a clone whose `origin/main` holds a README only."""
    clone = tmp_path / "widget"
    clone.mkdir()
    _git(clone, "init", "-q", "-b", "main")
    _git(clone, "config", "user.email", "t@example.com")
    _git(clone, "config", "user.name", "t")
    (clone / "README.md").write_text("# widget\n")
    _git(clone, "add", ".")
    _git(clone, "commit", "-q", "-m", "init")
    _git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")
    return clone


def test_project_yaml_extending_the_stock_and_repo_yaml_alone_are_committed_and_pass_the_check(
    tmp_path: Path,
) -> None:
    clone = _clone(tmp_path)

    result = scaffold(clone, SPEC)

    assert _git(clone, "status", "--porcelain") == ""  # committed
    assert result.written == [".fact/project.yaml", ".fact/repo.yaml"]  # no workflow, hook or prompt: the stock's
    assert sorted(p.name for p in (clone / ".fact").iterdir()) == ["project.yaml", "repo.yaml"]
    assert check.main([str(clone / ".fact")]) == 0  # laid over fact's own `.fact/`, as `python -m fact.sdk.check .fact`
    config = yaml.safe_load((clone / ".fact" / "project.yaml").read_text())
    assert config["extends"] == "stock"
    assert [r["full_name"] for r in config["repositories"]] == ["acme/widget"]  # one repository per project
    assert config["task_source"] == {"type": "github", "repo": "acme/widget"}  # the home's issues
    assert config["runner_pool"] == "default"  # the pool Connect a runner makes a token for
    assert config["pools"] == [{"name": "default", "max_concurrent_runs": 2}]  # how a runner runs it is its own
    assert config["workflows"] == {"plan": "plan"}
    assert config["planning"] == {"direct_paths": ["docs/**", "*.md"]}
    assert config["classify"] == {}


def test_fact_s_own_tasks_name_no_task_source(tmp_path: Path) -> None:
    clone = _clone(tmp_path)
    choices = OnboardingChoices(task_source="internal")

    scaffold(clone, SPEC.model_copy(update={"choices": choices}))

    config = yaml.safe_load((clone / ".fact" / "project.yaml").read_text())
    assert "task_source" not in config  # fact's own tasks


def test_stored_choices_new_project_no_longer_asks_are_ignored() -> None:
    stored = {"task_source": "internal", "merging": "merge", "harness": "codex", "runner_pool": "local"}

    choices = OnboardingChoices.stored(stored)  # New project's request is refused them (`extra="forbid"`)

    assert choices.model_dump() == {"task_source": "internal"}


def test_a_person_s_files_are_kept_and_a_complete_fact_dir_is_left_alone(tmp_path: Path) -> None:
    clone = _clone(tmp_path)
    (clone / ".fact").mkdir()
    (clone / ".fact" / "repo.yaml").write_text("test:\n  - [pytest]\n")
    (clone / ".fact" / "workflows").mkdir()
    (clone / ".fact" / "workflows" / "own.py").write_text("")
    _git(clone, "add", ".")
    _git(clone, "commit", "-q", "-m", "repo.yaml")
    _git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")

    first = scaffold(clone, SPEC)
    again = scaffold(clone, SPEC)

    assert first.written == [".fact/project.yaml"]  # its own workflows and repo.yaml stay as they are
    assert (clone / ".fact" / "repo.yaml").read_text() == "test:\n  - [pytest]\n"
    assert again.written == []


def test_a_resumed_sessions_project_yaml_keeps_what_its_agent_changed(tmp_path: Path) -> None:
    clone = _clone(tmp_path)
    scaffold(clone, SPEC)
    project = clone / ".fact" / "project.yaml"
    project.write_text(changed := project.read_text().replace("role: app", "role: backend"))
    _git(clone, "commit", "-q", "-am", "role")

    assert scaffold(clone, SPEC).written == []
    assert project.read_text() == changed
    assert _git(clone, "status", "--porcelain") == ""


def test_a_failed_git_command_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clone = tmp_path / "not-a-clone"
    clone.mkdir()
    spec = tmp_path / "input.json"
    spec.write_text(json.dumps(SPEC.model_dump(mode="json")))
    monkeypatch.setenv("FACT_INPUT", str(spec))
    monkeypatch.setenv("FACT_RESULT", str(tmp_path / "result.json"))
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.chdir(clone)

    assert main() == 1
    assert "not a git repository" in capsys.readouterr().err.lower()
