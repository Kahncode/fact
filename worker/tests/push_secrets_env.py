"""The pre-push secret check's test world: made-up tokens, the runner's GitHub, a workspace on a local bare remote."""

import random
import string
import subprocess
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import CheckpointInput, CheckpointResult
from fact.core.github.run_access import Access
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.push import PushActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment

REPO = "acme/one"
BRANCH = "fact/task-702"
_RANDOM = random.Random(702)  # noqa: S311 - made-up tokens, built here so no file holds one


def _token(prefix: str, length: int) -> str:
    return prefix + "".join(_RANDOM.choices(string.ascii_letters + string.digits, k=length))


WRITE_TOKEN = _token("ghs_", 36)  # the push's
READ_TOKEN = _token("ghs_", 36)  # the run's other commands'
OAUTH_TOKEN = _token("sk-ant-oat01-", 60)  # the harness credential
UNKNOWN_TOKEN = _token("ghp_", 36)  # a token shape betterleaks knows, held by no one here
HELD = {"Claude Code OAuth token": OAUTH_TOKEN}
HOUR = timedelta(hours=1)


class RunGitHub:
    """The runner's GitHub: the run's read token, which its commands held, and a write token for each push."""

    async def token(self, run_id: str, repositories: list[str], access: Access) -> str:  # noqa: ARG002
        return WRITE_TOKEN if access == "write" else READ_TOKEN

    def held_tokens(self, run_id: str) -> list[str]:  # noqa: ARG002
        return [READ_TOKEN]

    async def identity(self) -> tuple[str, str]:
        return "fact[bot]", "1+fact[bot]@users.noreply.github.com"

    async def revoke(self, token: str) -> None:
        pass


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _commit(clone: Path, files: dict[str, str], message: str = "add files") -> str:
    for name, text in files.items():
        (clone / name).write_text(text, encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", message, cwd=clone)
    return _git("rev-parse", "HEAD", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "one.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    _commit(seed, {"README.md": "hello\n"})
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


@pytest.fixture
def runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


@pytest.fixture
def reporter(client: httpx.AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


@pytest.fixture
def repos() -> list[RepoCheckout]:
    return [RepoCheckout(full_name=REPO, default_branch="main", branch=BRANCH)]


@pytest.fixture
async def handle(
    runner: LocalRunner, reporter: StepReporter, run_id: str, repos: list[RepoCheckout]
) -> WorkspaceHandle:
    spec = WorkspaceSpec(run_id=run_id, task_key="gh:acme/one#702", repos=repos)
    return await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)


@pytest.fixture
def push(runner: LocalRunner, reporter: StepReporter) -> PushActivities:
    return PushActivities(runner, RunGitHub(), reporter, held=lambda: HELD)


async def _checkpoint(push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout]) -> CheckpointResult:
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos)
    return await ActivityEnvironment().run(push.checkpoint, spec)


async def _step(client: httpx.AsyncClient, run_id: str, stage: str) -> tuple[dict, str]:
    """Return the stage's one step and its log."""
    (step,) = [s for s in (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"] if s["stage_id"] == stage]
    return step, (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text


def _remote_head(remote: Path) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{BRANCH}"],  # noqa: S607
        cwd=remote,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
