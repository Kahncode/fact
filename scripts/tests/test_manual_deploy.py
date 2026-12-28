"""scripts/manual_deploy.py deploys an older commit of `main` only when the running database and workers allow it."""

import importlib.util
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
GREEN = [{"name": "lint", "conclusion": "success"}, {"name": "test-windows (1/5)", "conclusion": "failure"}]
RED = [{"name": "lint", "conclusion": "failure"}]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("manual_deploy", SCRIPTS / "manual_deploy.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


manual_deploy = load_script()


class Repository:
    """A real repository whose `origin/main` holds four commits, and the fakes of what is outside: GitHub, Railway."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.git("init", "-q")
        self.oldest = self.commit({"a_first.py": ""}, compat=1)
        self.older = self.commit({"b_second.py": ""}, compat=1)
        self.old = self.commit({}, compat=2)
        self.new = self.commit({}, compat=2)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.off_main = self.commit({}, compat=2)
        self.jobs = GREEN
        self.deployed: str | None = self.new
        self.went_out: list[str] = []
        self.configured: list[str] = []  # the commits whose `.railway/` was applied
        self.redeployed: list[str] = []  # the services deployed outside a whole deploy
        self.emails: list[str] = []

    def git(self, *args: str) -> str:
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
        return subprocess.run(command, cwd=self.path, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603

    def compare(self, base: str, head: str) -> str:
        """GitHub's comparison of `head` against `base`, from this repository's history."""
        if base == head:
            return "identical"
        ancestor = subprocess.run(["git", "merge-base", "--is-ancestor", base, head], cwd=self.path, check=False)  # noqa: S603, S607
        return "ahead" if ancestor.returncode == 0 else "behind"

    def commit(self, migrations: dict[str, str], compat: int) -> str:
        files = {f"{manual_deploy.MIGRATIONS}/{name}": text for name, text in migrations.items()}
        files[manual_deploy.API_COMPAT_FILE] = f"API_COMPAT = {compat}\n"
        for name, text in files.items():
            (self.path / name).parent.mkdir(parents=True, exist_ok=True)
            (self.path / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    found = Repository(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(manual_deploy.railway_deploy, "github", lambda _path: {"workflow_runs": [{"id": 1}]})
    monkeypatch.setattr(manual_deploy.railway_deploy, "run_jobs", lambda _run_id: found.jobs)
    monkeypatch.setattr(manual_deploy.railway_config, "deployed_sha", lambda _url: found.deployed)
    monkeypatch.setattr(manual_deploy.railway_deploy, "compare", found.compare)

    def deploy(commit: str, _deployed: str | None, _version_url: str) -> int:
        found.went_out.append(commit)
        return 0

    @contextmanager
    def planned(commit: str, _deployed: str | None, _history: list[str]) -> Iterator[Callable[[], int]]:
        yield lambda: found.configured.append(commit) or 0

    def redeploy(services: list[str], _commit: str) -> int:
        found.redeployed.extend(services)
        return 0

    monkeypatch.setattr(manual_deploy.railway_deploy, "deploy", deploy)
    monkeypatch.setattr(manual_deploy.railway_deploy, "redeploy", redeploy)
    # what an apply does is `test_railway_apply`'s
    monkeypatch.setattr(manual_deploy.railway_deploy.railway_apply, "planned", planned)
    # whether the deploy is breaking is `test_breaking_deploy`'s: here it never is
    monkeypatch.setattr(manual_deploy.railway_deploy.breaking_deploy, "breaking_reasons", lambda _deployed, _commit: [])
    monkeypatch.setattr(
        manual_deploy.railway_deploy.supabase_deploy, "send_emails", lambda commit: found.emails.append(commit) or 0
    )
    return found


def test_deploys_an_older_commit_named_by_its_short_sha(repository: Repository) -> None:
    assert manual_deploy.main([repository.old[:10]]) == 0
    assert (repository.went_out, repository.configured) == ([repository.old], [])  # going back applies no `.railway/`


def test_refuses_a_commit_off_main_or_whose_ci_is_red(repository: Repository) -> None:
    assert manual_deploy.main([repository.off_main]) == 1
    repository.jobs = RED
    assert manual_deploy.main([repository.old]) == 1
    assert repository.went_out == []


def test_refuses_to_go_back_past_a_migration(repository: Repository, capsys: pytest.CaptureFixture[str]) -> None:
    assert manual_deploy.main([repository.oldest, "--allow-api-compat-change"]) == 1
    assert "b_second" in capsys.readouterr().err
    assert repository.went_out == []


def test_goes_back_past_an_api_compat_change_only_when_told(repository: Repository) -> None:
    assert manual_deploy.main([repository.older]) == 1
    assert manual_deploy.main([repository.older, "--allow-api-compat-change"]) == 0
    repository.deployed = repository.older
    assert manual_deploy.main([repository.new]) == 0  # forward, as CI deploys it
    assert (repository.went_out, repository.configured) == ([repository.older, repository.new], [repository.new])


def test_deploys_while_the_api_is_down(repository: Repository) -> None:
    repository.deployed = None
    assert manual_deploy.main([repository.old]) == 0
    assert repository.went_out == [repository.old]


def test_finishes_the_deploy_when_the_api_already_runs_the_commit(repository: Repository) -> None:
    repository.deployed = repository.old  # a deploy whose foreman or emails failed, run again
    assert manual_deploy.main([repository.old]) == 0
    assert repository.went_out == []
    assert (repository.redeployed, repository.emails) == (["foreman"], [repository.old])


@pytest.mark.parametrize(("deployed", "went_out"), [("old", ["new"]), ("new", []), ("off_main", [])])
def test_deploys_a_chosen_commit_only_while_it_is_ahead_of_what_runs(
    repository: Repository, deployed: str, went_out: list[str]
) -> None:
    repository.deployed = getattr(repository, deployed)  # another deploy may have gone further meanwhile
    assert manual_deploy.main([repository.new, "--chosen"]) == 0
    assert repository.went_out == [getattr(repository, name) for name in went_out]
    assert repository.emails == []
