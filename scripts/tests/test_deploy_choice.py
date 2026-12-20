"""
scripts/deploy_choice.py chooses the newest green commit of `main` to deploy (`docs/spec/upgrades.md`, Deploys).

It passes over a red, running or docs-only push and stops short of a `.railway/` change that is not applied.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deploy_choice", SCRIPTS / "deploy_choice.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


deploy_choice = load_script()


def jobs(ci: str | None = "success", windows: str = "success", **applying: str) -> list[dict]:
    """Return a CI run's jobs: the CI jobs concluded `ci` (None: still running), and `railway-apply`/`deploy` given."""
    found = [{"name": "lint", "conclusion": ci}, {"name": "test-windows (1/5)", "conclusion": windows}]
    found += [{"name": name.replace("_", "-"), "conclusion": conclusion} for name, conclusion in applying.items()]
    return found


class Main:
    """A real repository whose `origin/main` is base, a, r (a `.railway/` change), b, c, newest last."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.git("init", "-q")
        self.base = self.commit({"pyproject.toml": '[project]\nversion = "1"\n', ".railway/railway.py": "1\n"})
        self.a = self.commit({"README.md": "a\n"})
        self.r = self.commit({".railway/railway.py": "2\n"})
        self.b = self.commit({"README.md": "b\n"})
        self.c = self.commit({"pyproject.toml": '[project]\nversion = "2"\n'})  # a version bump
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.history = [self.c, self.b, self.r, self.a, self.base]
        self.runs: dict[str, list[list[dict]]] = {}

    def git(self, *args: str) -> str:
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
        return subprocess.run(command, cwd=self.path, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603

    def commit(self, files: dict[str, str]) -> str:
        for name, text in files.items():
            (self.path / name).parent.mkdir(parents=True, exist_ok=True)
            (self.path / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")
        return self.git("rev-parse", "HEAD")

    def choose(self, deployed: str | None, failed: tuple[str, ...] = ()) -> str | None:
        return deploy_choice.choose(
            self.history, deployed, lambda commit: self.runs.get(commit, []), lambda _line: None, failed.__contains__
        )


@pytest.fixture
def main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Main:
    folder = tmp_path / "main ü"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return Main(folder)


@pytest.mark.parametrize(
    ("c", "b", "expected"),
    [
        ([jobs("failure")], [], "r"),  # c red, b a push of only docs (no CI run)
        ([jobs(None)], [jobs(windows="failure")], "b"),  # c still running; a red test-windows alone is green
        ([jobs("failure"), jobs()], [], "c"),  # c red, then run again green
    ],
)
def test_chooses_the_newest_green_commit(main: Main, c: list, b: list, expected: str) -> None:
    main.runs = {main.c: c, main.b: b, main.r: [jobs(railway_apply="success")], main.a: [jobs()]}
    assert main.choose(main.base) == getattr(main, expected)


def test_chooses_nothing_when_the_api_runs_the_newest_green_commit_or_a_later_one(main: Main) -> None:
    main.runs = {main.b: [jobs(railway_apply="skipped")], main.r: [jobs(railway_apply="success")]}
    assert main.choose(main.b) is None
    assert main.choose(main.c) is None
    assert main.choose(None) == main.b  # the API cannot say what it runs


def test_goes_no_further_than_a_railway_change_that_is_not_applied(main: Main) -> None:
    main.runs = {commit: [jobs()] for commit in main.history}
    main.runs[main.base] = [jobs(deploy="success")]  # the deployed commit's `.railway/`, applied
    main.runs[main.r] = [jobs(railway_apply="failure")]
    assert main.choose(main.base) == main.a
    main.runs[main.c] = [jobs(deploy="success")]  # the next version bump's deploy applied `.railway/` whole
    assert main.choose(main.base) == main.c


def test_the_hour_passes_over_a_commit_whose_last_deploy_failed(main: Main) -> None:
    main.runs = {commit: [jobs()] for commit in main.history}
    main.runs[main.r] = [jobs(railway_apply="success")]
    assert main.choose(main.base, failed=(main.c,)) == main.b  # an older green commit after the deployed one
    assert main.choose(main.base, failed=(main.c, main.b, main.r, main.a)) is None
    assert main.choose(main.base) == main.c  # by hand
