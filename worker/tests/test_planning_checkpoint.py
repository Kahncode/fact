"""
A planning run's `checkpoint` on `LocalRunner` against a local bare remote: its commits land on the default branch.

Only under the planning paths; a concurrent push is rebased over, a conflicting one leaves the rebase to the agent.
"""

import dataclasses
import shutil
import subprocess
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import CheckpointInput, CheckpointResult
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.push import PushActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from fact.worker.runners.base import ExecOutput
from fact.worker.runners.workspace_files import make_writable_and_retry
from temporalio.common import RetryPolicy
from temporalio.testing import ActivityEnvironment

REPO = "acme/one"
PATHS = ["docs/**", "tasks/backlog.md", "*.md"]


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def _commit(clone: Path, name: str, text: str = "") -> str:
    path = clone / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text or f"{name}\n", encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", f"add {name}", cwd=clone)
    return _git("rev-parse", "HEAD", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "one.git"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    return bare


@pytest.fixture
def other(tmp_path: Path, remote: Path) -> Path:
    """Another session's clone of the remote, which seeds `main` and pushes to it concurrently."""
    seed = tmp_path / "other"
    _git("clone", str(remote), str(seed), cwd=tmp_path)
    _commit(seed, "docs/spec/plan.md", "first\n")
    _git("push", "origin", "HEAD:main", cwd=seed)
    return seed


@pytest.fixture
def runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


@pytest.fixture
def reporter(client: httpx.AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


@pytest.fixture
def repos() -> list[RepoCheckout]:
    return [RepoCheckout(full_name=REPO, default_branch="main", branch="fact/draft-1")]


@pytest.fixture
async def handle(
    runner: LocalRunner, reporter: StepReporter, run_id: str, repos: list[RepoCheckout], other: Path
) -> WorkspaceHandle:
    del other  # it seeds `main` first
    spec = WorkspaceSpec(run_id=run_id, task_key="fact:acme/draft-1", repos=repos)
    return await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)


async def _checkpoint(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], attempt: int = 1
) -> CheckpointResult:
    spec = CheckpointInput(
        run_id=handle.run_id, handle=handle, repos=repos, attempt=attempt, planning=True, planning_paths=PATHS
    )
    return await ActivityEnvironment().run(push.checkpoint, spec)


async def _checkpoint_steps(client: httpx.AsyncClient, run_id: str) -> list[dict]:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    return [s for s in steps if s["stage_id"] == "checkpoint"]


def _main(remote: Path) -> str:
    return _git("rev-parse", "refs/heads/main", cwd=remote)


def _before_first_push(runner: LocalRunner, act: Callable[[], None]) -> None:
    """Run `act` just before the clone's first push to `main`: a push made between the fetch and the push."""
    exec_ = runner.exec
    done: list[bool] = []

    def exec_once(handle: WorkspaceHandle, argv: list[str], **kwargs: object) -> AsyncIterator[ExecOutput]:
        if argv[:2] == ["git", "push"] and "HEAD:refs/heads/main" in argv and not done:
            done.append(True)
            act()
        return exec_(handle, argv, **kwargs)  # type: ignore[arg-type]

    runner.exec = exec_once  # type: ignore[method-assign]


async def test_lands_the_sessions_docs_on_the_default_branch(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    _commit(clone, "docs/spec/plan.md", "first\nsecond\n")
    (clone / "tasks").mkdir()
    (clone / "tasks" / "backlog.md").write_text("an idea\n", encoding="utf-8")  # left uncommitted: committed too

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos)

    assert result == CheckpointResult(pushed={REPO: _main(remote)}, recorded=True)
    assert _git("show", "main:tasks/backlog.md", cwd=remote) == "an idea"
    assert _git("show", "main:docs/spec/plan.md", cwd=remote) == "first\nsecond"
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "passed"
    (landed,) = step["outputs"]["landed"]  # what the planning view's Spec tab shows
    assert (landed["repo"], landed["head"]) == (REPO, _main(remote))
    assert [c["subject"] for c in landed["commits"]] == ["add docs/spec/plan.md", "docs: planning checkpoint"]
    assert "+an idea" in landed["diff"]
    assert "+second" in landed["diff"]
    assert await _checkpoint(PushActivities(runner, None, reporter), handle, repos) == CheckpointResult()


async def test_a_commit_outside_the_planning_paths_is_refused_and_nothing_pushed(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    before = _main(remote)
    clone = Path(handle.repos[REPO])
    _commit(clone, "docs/spec/plan.md", "first\nsecond\n")
    _commit(clone, "core/src/app.py", "print()\n")

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos)

    assert (result.recorded, result.pushed, result.conflict) == (True, {}, None)
    assert result.refused is not None
    assert "core/src/app.py" in result.refused
    assert "docs/spec/plan.md" not in result.refused
    assert _main(remote) == before
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "failed_error"


async def test_a_concurrent_push_is_rebased_over_and_pushed_on_retry(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    other: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    _commit(clone, "docs/spec/plan.md", "first\nsecond\n")

    def push_meanwhile() -> None:
        _commit(other, "tasks/backlog.md")
        _git("push", "origin", "HEAD:main", cwd=other)

    _before_first_push(runner, push_meanwhile)

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos)

    assert result.pushed == {REPO: _main(remote)}
    assert _git("rev-parse", "HEAD~1", cwd=clone) == _git("rev-parse", "HEAD", cwd=other)  # rebased over it
    assert _git("show", "main:docs/spec/plan.md", cwd=remote) == "first\nsecond"


async def test_a_conflicting_push_reports_a_conflict_left_for_the_agent(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    other: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    _commit(clone, "docs/spec/plan.md", "first\nours\n")
    _commit(other, "docs/spec/plan.md", "first\ntheirs\n")
    _git("push", "origin", "HEAD:main", cwd=other)
    theirs = _main(remote)
    push = PushActivities(runner, None, reporter)

    result = await _checkpoint(push, handle, repos)

    assert (result.pushed, result.refused, result.dirty) == ({}, None, [REPO])
    assert result.conflict is not None
    assert "docs/spec/plan.md" in result.conflict
    assert _main(remote) == theirs
    assert "rebase in progress" in _git("status", cwd=clone)  # left for the agent
    assert (await _checkpoint(push, handle, repos, 2)).conflict == result.conflict  # until the agent resolves it

    (clone / "docs/spec/plan.md").write_text("first\ntheirs\nours\n", encoding="utf-8")  # the agent resolves it
    _git("add", ".", cwd=clone)
    _git("-c", "core.editor=true", "rebase", "--continue", cwd=clone)
    resolved = await _checkpoint(push, handle, repos, 3)

    assert resolved.pushed == {REPO: _main(remote)}
    assert _git("show", "main:docs/spec/plan.md", cwd=remote) == "first\ntheirs\nours"
    steps = await _checkpoint_steps(client, handle.run_id)
    assert [s["outcome"] for s in steps] == ["failed_error", "failed_error", "passed"]


async def test_a_later_repository_failing_keeps_the_heads_already_landed(  # noqa: PLR0913, PLR0917
    settings: Settings,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    run_id: str,
    tmp_path: Path,
    remote: Path,
    other: Path,
) -> None:
    del other  # it seeds the first remote's `main`
    second = tmp_path / "two.git"
    _git("init", "--bare", "-b", "main", str(second), cwd=tmp_path)
    seed = tmp_path / "seed-two"
    _git("clone", str(second), str(seed), cwd=tmp_path)
    _commit(seed, "README.md")
    _git("push", "origin", "HEAD:main", cwd=seed)
    remotes = {REPO: remote, "acme/two": second}
    runner = LocalRunner(settings, remote_url=lambda name: remotes[name].as_uri())
    repos = [RepoCheckout(full_name=n, default_branch="main", branch="fact/draft-1") for n in remotes]
    spec = WorkspaceSpec(run_id=run_id, task_key="fact:acme/draft-1", repos=repos)
    handle = await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)
    for name in remotes:
        _commit(Path(handle.repos[name]), "docs/plan.md")
    push = PushActivities(runner, None, reporter)
    # The second remote goes away after every fetch, just before the first repository's push.
    _before_first_push(runner, lambda: shutil.rmtree(second, onexc=make_writable_and_retry))

    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, attempt=1, retry_policy=RetryPolicy(maximum_attempts=1))
    checkpoint = CheckpointInput(run_id=run_id, handle=handle, repos=repos, planning=True, planning_paths=PATHS)
    result = await env.run(push.checkpoint, checkpoint)

    assert result.warning is not None
    assert "acme/two" in result.warning
    assert result.pushed == {REPO: _main(remote)}
    (step,) = await _checkpoint_steps(client, run_id)
    assert step["outputs"]["pushed"] == result.pushed
