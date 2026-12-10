"""`python -m fact.sdk.scaffold`: onboarding's template, written where `.fact/` lacks it, passes the check."""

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


def test_the_template_is_committed_and_passes_the_check(tmp_path: Path) -> None:
    clone = _clone(tmp_path)

    result = scaffold(clone, SPEC)

    assert _git(clone, "status", "--porcelain") == ""  # committed
    assert check.check(clone / ".fact") == []
    config = yaml.safe_load((clone / ".fact" / "project.yaml").read_text())
    assert [r["full_name"] for r in config["repositories"]] == ["acme/widget"]  # one repository per project
    assert config["task_source"] == {"type": "github", "repo": "acme/widget"}  # the home's issues
    assert config["runner_pool"] == "default"  # the pool onboarding's `connect` makes a token for
    assert config["pools"] == [{"name": "default", "max_concurrent_runs": 2}]  # how a runner runs it is its own
    assert "defaults" not in config  # harnesses are in the workflows' code
    assert config["workflows"] == {"default": "standard", "plan": "plan"}
    assert config["planning"] == {"direct_paths": ["docs/**", "*.md"]}
    stock = [
        ".fact/workflows/standard.py",
        ".fact/workflows/plan.py",
        ".fact/workflows/plan.yaml",
        ".fact/hooks/route.py",
    ]
    assert {*stock, ".fact/prompts/plan.md"} <= set(result.written)
    assert "+name: widget" in result.diff
    standard = (clone / ".fact" / "workflows" / "standard.py").read_text()
    assert 'on_green="wait"' in standard  # a person reviews every PR
    assert "harness = claude_code()" in standard


@pytest.mark.parametrize(
    ("harness", "written"),
    [("codex", "harness = codex()"), ("pi", 'harness = pi(provider="openrouter", model="moonshotai/kimi-k2")')],
)
def test_the_chosen_merging_harness_task_source_and_pool_are_written(
    tmp_path: Path, harness: str, written: str
) -> None:
    clone = _clone(tmp_path)
    choices = OnboardingChoices(task_source="internal", merging="merge", harness=harness, runner_pool="local")

    scaffold(clone, SPEC.model_copy(update={"choices": choices}))

    assert check.check(clone / ".fact") == []  # the harness is imported where it is used
    standard = (clone / ".fact" / "workflows" / "standard.py").read_text()
    assert 'on_green="merge"' in standard
    assert written in standard
    assert "claude_code" not in standard
    config = yaml.safe_load((clone / ".fact" / "project.yaml").read_text())
    assert "task_source" not in config  # fact's own tasks
    assert config["pools"] == [{"name": "default", "max_concurrent_runs": 2}]  # `local` is Connect a runner's `--type`


def test_a_person_s_files_are_kept_and_a_complete_fact_dir_needs_no_change(tmp_path: Path) -> None:
    clone = _clone(tmp_path)
    (clone / ".fact").mkdir()
    (clone / ".fact" / "repo.yaml").write_text("test:\n  - [pytest]\n")
    (clone / ".fact" / "workflows").mkdir()
    (clone / ".fact" / "workflows" / "own.py").write_text("")
    _git(clone, "add", ".")
    _git(clone, "commit", "-q", "-m", "repo.yaml")
    _git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")

    first = scaffold(clone, SPEC)
    _git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")  # merged
    again = scaffold(clone, SPEC)

    assert first.written == [".fact/project.yaml"]  # its own workflows and repo.yaml stay as they are
    assert (clone / ".fact" / "repo.yaml").read_text() == "test:\n  - [pytest]\n"
    assert (again.written, again.changed) == ([], False)


def test_choices_answered_again_rewrite_the_project_yaml_a_stopped_run_pushed(tmp_path: Path) -> None:
    clone = _clone(tmp_path)
    scaffold(clone, SPEC)  # the stopped run's branch
    choices = OnboardingChoices(task_source="internal")

    rewritten = scaffold(clone, SPEC.model_copy(update={"choices": choices}))

    assert rewritten.written == [".fact/project.yaml"]  # main has none: the choices are this run's
    assert "task_source" not in yaml.safe_load((clone / ".fact" / "project.yaml").read_text())
    assert _git(clone, "status", "--porcelain") == ""


def test_diff_only_keeps_what_the_agents_wrote_and_shows_it(tmp_path: Path) -> None:
    clone = _clone(tmp_path)
    scaffold(clone, SPEC)
    project = clone / ".fact" / "project.yaml"
    project.write_text(project.read_text() + "# filled by the write agent\n")  # main has no project.yaml
    _git(clone, "commit", "-q", "-am", "write")

    shown = scaffold(clone, SPEC.model_copy(update={"diff_only": True}))

    assert shown.written == []
    assert "+# filled by the write agent" in shown.diff  # not rewritten from the choices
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
