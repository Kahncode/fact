"""The site's figures come from the repository, and a figure that cannot be read is absent, never 0."""

import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import jsonschema
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "site_facts.py"
SITE_DATA = Path(__file__).resolve().parents[2] / "site" / "src" / "data"
SCHEMA = json.loads((SITE_DATA / "facts.schema.json").read_text(encoding="utf-8"))


def load_main() -> Callable[[list[str]], int]:
    spec = importlib.util.spec_from_file_location("site_facts", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["site_facts"] = module
    spec.loader.exec_module(module)
    return module.main


main = load_main()


def git(repo: Path, *args: str, date_: str | None = None) -> None:
    env = os.environ | {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    if date_:
        env |= {"GIT_AUTHOR_DATE": date_, "GIT_COMMITTER_DATE": date_}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)  # noqa: S603, S607


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Make a repository on `main` with three commits, the first on 1 Nov 2026, and a version in `pyproject.toml`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "--initial-branch=main")
    (repo / "pyproject.toml").write_text('[project]\nname = "fact"\nversion = "1.2.3"\n', encoding="utf-8")
    git(repo, "add", ".")
    for day in ("2026-11-01", "2026-11-05", "2026-11-20"):
        git(repo, "commit", "--allow-empty", "-m", day, date_=f"{day}T12:00:00+00:00")
    return repo


def run(repo: Path, out: Path, today: str, monkeypatch: pytest.MonkeyPatch) -> dict:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    assert main(["--repo", str(repo), "--output", str(out), "--today", today]) == 0
    facts = json.loads(out.read_text(encoding="utf-8"))
    jsonschema.validate(facts, SCHEMA)
    return facts


def test_figures_from_a_fixed_history_without_a_token(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts = run(repo, tmp_path / "facts.json", "2026-12-02", monkeypatch)
    assert facts == {
        "fact_version": "1.2.3",
        "as_of": "2026-12-02",
        "first_commit": "2026-11-01",
        "days_since_first_commit": 31,
        "commits_on_main": 3,
    }


def test_a_shallow_clone_leaves_the_history_figures_out(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shallow = tmp_path / "shallow"
    git(tmp_path, "clone", "--depth=1", repo.as_uri(), str(shallow))
    facts = run(shallow, tmp_path / "facts.json", "2026-12-02", monkeypatch)
    assert set(facts) == {"fact_version", "as_of"}


def test_the_committed_facts_validate_against_their_schema() -> None:
    facts = json.loads((SITE_DATA / "facts.json").read_text(encoding="utf-8"))
    jsonschema.validate(facts, SCHEMA)
