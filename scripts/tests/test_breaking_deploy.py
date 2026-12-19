"""
scripts/breaking_deploy.py: a breaking deploy stops every open run before it deploys, and gives the factory back.

Whether an upgrade is breaking is read from a real repository's commits; the API is a stateful fake standing in for
`call`, whose open runs end as the deploy waits on them.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
VERSION_URL = "https://api.example.test/api/v1/version"
ROUTE = "https://api.example.test/api/v1/upgrade/breaking"
OLD, NEW = "a" * 40, "b" * 40
FAILED = 4  # a deploy's own exit code


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("breaking_deploy", SCRIPTS / "breaking_deploy.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


breaking_deploy = load_script()

MIGRATION = 'revision = "{rev}"\ndown_revision = {down!r}\n{extra}\n\ndef upgrade() -> None:\n    pass\n'


class Repository:
    """A real repository whose commits change `API_COMPAT` and add migrations."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.git("init", "-q")

    def git(self, *args: str) -> str:
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
        return subprocess.run(command, cwd=self.path, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603

    def commit(self, files: dict[str, str]) -> str:
        for name, text in files.items():
            (self.path / name).parent.mkdir(parents=True, exist_ok=True)
            (self.path / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD")


def _migration(rev: str, down: str | None, *, breaking: bool = False) -> dict[str, str]:
    extra = "breaking = True" if breaking else ""
    return {f"core/migrations/versions/{rev}.py": MIGRATION.format(rev=rev, down=down, extra=extra)}


COMPAT = "core/src/fact/core/api_compat.py"


@pytest.mark.parametrize(
    ("change", "breaking"),
    [
        ({COMPAT: "API_COMPAT = 3\n"}, True),
        (_migration("m2", "m1", breaking=True), True),
        (_migration("m2", "m1"), False),  # additive: the old workers go on
        ({"README.md": "docs\n"}, False),
    ],
)
def test_an_upgrade_is_breaking_across_api_compat_or_a_breaking_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, str], *, breaking: bool
) -> None:
    (tmp_path / "repo é").mkdir()
    repository = Repository(tmp_path / "repo é")
    monkeypatch.chdir(repository.path)
    old = repository.commit({COMPAT: "API_COMPAT = 2\n", **_migration("m1", None)})
    new = repository.commit(change)

    assert bool(breaking_deploy.breaking_reasons(old, new)) is breaking


def test_a_commit_git_cannot_read_counts_as_breaking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repository = Repository(tmp_path)
    monkeypatch.chdir(repository.path)
    new = repository.commit({COMPAT: "API_COMPAT = 2\n"})

    assert breaking_deploy.breaking_reasons("c" * 40, new) != []


class FakeApi:
    """The API's breaking upgrade routes: preparing holds it, each read ends one open run, withdrawing ends it."""

    def __init__(self, open_runs: int = 2) -> None:
        self.calls: list[str] = []
        self.open_runs, self.open = open_runs, False
        self.down: str | None = None  # `unreachable` or `refused`: every call fails so
        self.stuck = False  # the runs never end
        self.serving = OLD  # the commit the API runs once the deploy step returns

    def __call__(self, method: str, url: str, body: dict | None = None) -> dict:
        assert url == ROUTE
        self.calls.append(method)
        if self.down == "unreachable":
            raise breaking_deploy.UnreachableError(self.down)
        if self.down == "refused":
            raise breaking_deploy.RefusedError(self.down)
        if method == "POST":
            assert body is not None
            assert body["factory_sha"] == NEW
            self.open = True
        elif method == "GET" and not self.stuck:
            self.open_runs = max(self.open_runs - 1, 0)
        elif method == "DELETE":
            self.open = False
        return {"open": self.open, "open_runs": self.open_runs}


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    fake = FakeApi()
    monkeypatch.setattr(breaking_deploy, "call", fake)
    monkeypatch.setattr(breaking_deploy.railway_config, "deployed_sha", lambda _url: fake.serving)
    monkeypatch.setattr(
        breaking_deploy, "breaking_reasons", lambda _old, new: ["API_COMPAT 2 -> 3"] if new == NEW else []
    )
    ticks = iter(range(0, 10**6, 60 * 10))  # ten minutes pass at each look at the clock
    monkeypatch.setattr(breaking_deploy, "now", lambda: float(next(ticks)))
    monkeypatch.setattr(breaking_deploy, "pause", lambda _seconds: None)
    return fake


def _deploy(api: FakeApi, code: int = 0) -> tuple[list[list[str]], object]:
    """Return a deploy step exiting `code` that records the API's calls made before it ran, and what it records."""
    seen: list[list[str]] = []

    def step() -> int:
        seen.append(list(api.calls))
        return code

    return seen, step


def test_a_breaking_deploy_stops_every_run_before_it_deploys(api: FakeApi) -> None:
    seen, step = _deploy(api)

    assert breaking_deploy.held(NEW, OLD, VERSION_URL, step) == 0

    assert seen == [["POST", "GET", "GET"]]  # prepared, then waited until no run is open
    assert api.open  # the control worker carries it out once it serves the new version
    assert api.calls == ["POST", "GET", "GET"]


def test_any_other_deploy_stops_none(api: FakeApi) -> None:
    seen, step = _deploy(api)

    assert breaking_deploy.held(OLD, NEW, VERSION_URL, step) == 0
    assert breaking_deploy.held(NEW, None, VERSION_URL, step) == 0  # the API does not say what it runs

    assert (seen, api.calls) == ([[], []], [])


@pytest.mark.parametrize(
    ("serving", "withdrawn"),
    [
        (OLD, True),  # the deploy failed: the tasks start again on the version still running
        (NEW, False),  # a step after it failed (the emails): the new version carries the upgrade out
    ],
)
def test_a_failed_deploy_withdraws_the_upgrade_unless_the_commit_is_in_place(
    api: FakeApi, serving: str, *, withdrawn: bool
) -> None:
    api.serving = serving
    _, step = _deploy(api, code=FAILED)

    assert breaking_deploy.held(NEW, OLD, VERSION_URL, step) == FAILED
    assert ("DELETE" in api.calls, api.open) == (withdrawn, not withdrawn)


def test_with_the_api_down_the_deploy_goes_on_without_preparing(api: FakeApi) -> None:
    api.down = "unreachable"
    seen, step = _deploy(api)

    assert breaking_deploy.held(NEW, OLD, VERSION_URL, step) == 0
    assert seen == [["POST"]]


def test_a_refused_credential_deploys_nothing(api: FakeApi) -> None:
    api.down = "refused"
    seen, step = _deploy(api)

    assert breaking_deploy.held(NEW, OLD, VERSION_URL, step) == 1
    assert seen == []


def test_runs_that_never_end_withdraw_the_upgrade_and_deploy_nothing(api: FakeApi) -> None:
    api.stuck = True
    seen, step = _deploy(api)

    assert breaking_deploy.held(NEW, OLD, VERSION_URL, step) == 1
    assert (seen, api.calls[-1], api.open) == ([], "DELETE", False)
