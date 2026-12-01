"""`python -m fact.sdk.scaffold`: onboarding's template, written where `.fact/` lacks it, passes the check."""

import subprocess
from pathlib import Path

import yaml
from fact.core.onboarding import OnboardingChoices, RepoChoice, ScaffoldInput
from fact.sdk import check
from fact.sdk.scaffold import scaffold

SPEC = ScaffoldInput(
    project="widget",
    home="acme/widget",
    choices=OnboardingChoices(
        repositories=[RepoChoice(full_name="acme/widget-api", role="backend")],
        task_source="acme/widget",
        runner_pool="docker",
        model="opus",
    ),
)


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
    assert [r["full_name"] for r in config["repositories"]] == ["acme/widget", "acme/widget-api"]
    assert config["task_source"] == {"kind": "github", "repo": "acme/widget"}
    assert (config["runner_pool"], config["defaults"]["model"]) == ("docker", "opus")
    assert ".fact/workflows/standard.py" in result.written
    assert "+name: widget" in result.diff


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
