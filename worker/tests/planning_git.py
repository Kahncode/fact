"""Git fixtures of a planning run's workspace tests: a local bare remote, another session's clone, the run's clone."""

import subprocess
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import pytest
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from fact.worker.runners.base import ExecOutput
from temporalio.testing import ActivityEnvironment

REPO = "acme/one"
PATHS = ["docs/**", "tasks/backlog.md", "*.md"]


def git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def commit(clone: Path, name: str, text: str = "") -> str:
    path = clone / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text or f"{name}\n", encoding="utf-8")
    git("add", ".", cwd=clone)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", f"add {name}", cwd=clone)
    return git("rev-parse", "HEAD", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "one.git"
    git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    return bare


@pytest.fixture
def other(tmp_path: Path, remote: Path) -> Path:
    """Another session's clone of the remote, which seeds `main` and pushes to it concurrently."""
    seed = tmp_path / "other"
    git("clone", str(remote), str(seed), cwd=tmp_path)
    commit(seed, "docs/spec/plan.md", "first\n")
    git("push", "origin", "HEAD:main", cwd=seed)
    return seed


@pytest.fixture
def runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


@pytest.fixture
def reporter(client: httpx.AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


BRANCH = "fact/draft-1"


@pytest.fixture
def repos() -> list[RepoCheckout]:
    return [RepoCheckout(full_name=REPO, default_branch="main", branch=BRANCH)]


@pytest.fixture
async def handle(
    runner: LocalRunner, reporter: StepReporter, run_id: str, repos: list[RepoCheckout], other: Path
) -> WorkspaceHandle:
    del other  # it seeds `main` first
    spec = WorkspaceSpec(run_id=run_id, task_key="fact:acme/draft-1", repos=repos)
    return await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)


def head_of(remote: Path, branch: str) -> str | None:
    """Return the commit `branch` is at on `remote`, None when it has no such branch."""
    result = subprocess.run(  # noqa: S603
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],  # noqa: S607
        cwd=remote,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or None


def before_first_push(runner: LocalRunner, act: Callable[[], None]) -> None:
    """Run `act` just before the clone's first push to `main`: a push made between the fetch and the push."""
    exec_ = runner.exec
    done: list[bool] = []

    def exec_once(handle: WorkspaceHandle, argv: list[str], **kwargs: object) -> AsyncIterator[ExecOutput]:
        if argv[:2] == ["git", "push"] and any(a.endswith(":refs/heads/main") for a in argv) and not done:
            done.append(True)
            act()
        return exec_(handle, argv, **kwargs)  # type: ignore[arg-type]

    runner.exec = exec_once  # type: ignore[method-assign]
