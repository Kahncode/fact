"""
scripts/deploy_changes.py decides what a push to `main` deploys (`docs/spec/19-cloud.md`, Upgrades 1).

A version bump, a patch included, deploys; a push that keeps the version deploys nothing; a `.railway/` change is
reported apart, so a push carrying both applies once.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy_changes.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deploy_changes", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


deploy_changes = load_script()


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout.strip()


def commit(repo: Path, files: dict[str, str]) -> str:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c")
    return git(repo, "rev-parse", "HEAD")


def pyproject(version: str) -> str:
    return f'[project]\nname = "fact"\nversion = "{version}"\n'


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    git(tmp_path, "init", "-q")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"pyproject.toml": pyproject("0.9.2")}, {"version": True, "railway": False}),
        ({"pyproject.toml": pyproject("0.9.1") + "\n# a comment\n"}, {"version": False, "railway": False}),
        ({"docs/spec.md": "more"}, {"version": False, "railway": False}),
        ({".railway/railway.py": "# b", "pyproject.toml": pyproject("0.10.0")}, {"version": True, "railway": True}),
        ({".railway/railway.py": "# b"}, {"version": False, "railway": True}),
    ],
)
def test_reports_a_moved_version_and_a_railway_change(repo: Path, files: dict[str, str], expected: dict) -> None:
    before = commit(repo, {"pyproject.toml": pyproject("0.9.1"), ".railway/railway.py": "# a"})
    after = commit(repo, files)
    assert deploy_changes.changes(before, after) == expected


@pytest.mark.parametrize("before", ["0" * 40, "1" * 40])
def test_an_unknown_before_moves_nothing(repo: Path, before: str) -> None:
    after = commit(repo, {"pyproject.toml": pyproject("0.9.2"), ".railway/railway.py": "# a"})
    assert deploy_changes.changes(before, after) == {"version": False, "railway": False}
