"""
scripts/railway_plans.py: a push asks for a new Railway plan only when it changes the PR's `.railway/` change.

Driven through `main`, as the `compare` job runs it, over a real repository; GitHub's API is a stateful fake.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from urllib.parse import parse_qs, urlsplit

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
BRANCH = "fact/gh-1"
OPENED = "2026-12-20T10:00:00Z"
CONFIG = ".railway/railway.py"
# two services whose lines read the same, far enough apart for each to be changed alone
BLOCK = ["service(", "    memory=1,", "    replicas=1,", "    region='eu',", ")"]
LINES = ["# top", *BLOCK, *["# between"] * 8, *BLOCK, "# end"]
FIRST, SECOND = 3, 16  # each service's `replicas`


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("railway_plans", SCRIPTS / "railway_plans.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


railway_plans = load_script()


def edited(lines: list[str], number: int, line: str) -> list[str]:
    return [*lines[:number], line, *lines[number + 1 :]]


PLANNED = edited(LINES, FIRST, "    replicas=2,")


class PullRequest:
    """A PR open on `BRANCH`, whose first commit makes `.railway/` `PLANNED`, and its `Railway plan` runs."""

    def __init__(self, path: Path, event: Path) -> None:
        self.path = path
        self.event = event
        self.runs: list[dict] = []  # newest first
        self.git("init", "-q", "-b", "main")
        self.write(CONFIG, LINES)
        self.write("app.py", ["one"])
        self.commit()
        self.git("checkout", "-q", "-b", BRANCH)
        self.write(CONFIG, PLANNED)
        self.write("app.py", ["two"])
        self.planned = self.commit()

    def git(self, *args: str, check: bool = True) -> str:
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
        return subprocess.run(command, cwd=self.path, capture_output=True, text=True, check=check).stdout.strip()  # noqa: S603

    def write(self, name: str, lines: list[str]) -> None:
        (self.path / name).parent.mkdir(exist_ok=True)
        (self.path / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def commit(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD")

    def push(self, config: list[str]) -> None:
        self.write(CONFIG, config)
        self.commit()

    def merge_main(self, main: list[str], resolved: list[str]) -> None:
        """Merge a `main` whose `.railway/` is now `main`, and whose `app.py` conflicts, leaving it `resolved`."""
        self.git("checkout", "-q", "main")
        self.write(CONFIG, main)
        self.write("app.py", ["three"])
        self.commit()
        self.git("checkout", "-q", BRANCH)
        self.git("merge", "-q", "main", check=False)  # it stops on the conflict
        self.write("app.py", ["two and three"])
        self.push(resolved)

    def ran(self, commit: str, *, artifact: str | None = "kept", created: str = OPENED) -> None:
        """Record a successful run at `commit`: its plan `kept` or `expired`, or skipped (None)."""
        run = {"id": len(self.runs) + 1, "head_sha": commit, "created_at": created, "artifact": artifact}
        self.runs.insert(0, run)

    def github(self, path: str) -> object:
        url = urlsplit(path)
        if url.path == "pulls/7/commits":
            page, size = (int(parse_qs(url.query)[name][0]) for name in ("page", "per_page"))
            commits = self.git("rev-list", "--reverse", f"main..{BRANCH}").split()
            return [{"sha": commit} for commit in commits[(page - 1) * size : page * size]]
        if url.path == "actions/workflows/railway-plan.yaml/runs":
            assert parse_qs(url.query)["branch"] == [BRANCH]
            return {"workflow_runs": self.runs}
        artifact = next(run["artifact"] for run in self.runs if str(run["id"]) == url.path.split("/")[2])
        found = {"id": 1, "name": "railway-plan", "expired": artifact == "expired"}
        return {"artifacts": [found] if artifact else []}

    def compare(self) -> int:
        """Run the job on the branch's last commit."""
        self.git("update-ref", "refs/remotes/origin/main", "main")
        head = {"sha": self.git("rev-parse", BRANCH), "ref": BRANCH}
        pull = {"number": 7, "created_at": OPENED, "head": head, "base": {"ref": "main"}}
        self.event.write_text(json.dumps({"pull_request": pull}), encoding="utf-8")
        return railway_plans.main()


@pytest.fixture
def pull(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PullRequest:
    folder = tmp_path / "clone"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    found = PullRequest(folder, tmp_path / "event.json")
    monkeypatch.setattr(railway_plans, "github", found.github)
    return found


def answer(pull: PullRequest, capsys: pytest.CaptureFixture[str]) -> str:
    assert pull.compare() == 0
    return capsys.readouterr().out


def test_pushes_that_keep_the_change_need_no_new_plan(pull: PullRequest, capsys: pytest.CaptureFixture[str]) -> None:
    pull.ran(pull.planned)
    pull.write("app.py", ["more"])
    pull.ran(pull.commit(), artifact=None)  # skipped its own: the plan is still the first push's
    # `main` moved the PR's lines down, and changed a line beside the PR's
    moved = ["# new", *LINES]
    pull.merge_main(edited(moved, FIRST + 3, "# closed"), edited(["# new", *PLANNED], FIRST + 3, "# closed"))
    assert answer(pull, capsys) == "unchanged=true\n"


@pytest.mark.parametrize(
    "config",
    [
        edited(LINES, FIRST, "    replicas=3,"),
        edited(LINES, FIRST, "        replicas=2,"),  # indentation alone
        edited(LINES, SECOND, "    replicas=2,"),  # the same lines, of the other service
        LINES,
    ],
)
def test_a_push_that_changes_the_change_needs_a_plan(
    pull: PullRequest, capsys: pytest.CaptureFixture[str], config: list[str]
) -> None:
    pull.ran(pull.planned)
    pull.push(config)
    assert answer(pull, capsys) == "unchanged=false\n"


def test_a_merge_of_main_that_changes_the_change_needs_a_plan(
    pull: PullRequest, capsys: pytest.CaptureFixture[str]
) -> None:
    pull.ran(pull.planned)
    main = ["# new", *LINES]
    pull.merge_main(main, edited(main, SECOND + 1, "    replicas=2,"))
    assert answer(pull, capsys) == "unchanged=false\n"


def test_only_the_last_approved_plan_counts(pull: PullRequest, capsys: pytest.CaptureFixture[str]) -> None:
    pull.ran(pull.planned)
    pull.push(LINES)
    pull.ran(pull.git("rev-parse", BRANCH))
    pull.push(PLANNED)
    assert answer(pull, capsys) == "unchanged=false\n"


def test_without_a_plan_of_its_own_a_pr_needs_one(pull: PullRequest, capsys: pytest.CaptureFixture[str]) -> None:
    assert answer(pull, capsys) == "unchanged=false\n"
    pull.ran(pull.planned, artifact="expired")
    # another PR of the same branch: at a commit this one does not have, and before this one opened at one it has
    pull.ran(pull.git("rev-parse", "main"))
    pull.ran(pull.planned, created="2026-12-19T10:00:00Z")
    assert answer(pull, capsys) == "unchanged=false\n"
